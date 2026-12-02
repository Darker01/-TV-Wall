"""电视墙推送服务（FastAPI + WebSocket）

本次修复针对“运行一段时间后整墙卡住不动”的问题：

1. 上传不再阻塞事件循环：原来是同步 shutil.copyfileobj 写在 async 函数里，
   上传大视频期间整个服务（包括 WebSocket 心跳和轮播）全部停摆。现在分块读、
   线程池写盘，并先写临时文件再原子替换，播放端不会读到半截文件。
2. 广播不再被单个“半死”连接拖住：原来是串行 await send_text，且异常被
   `except: pass` 吞掉、死连接永不剔除。只要有一个电视端网络半断，一次
   broadcast 就会永久挂起，后面所有推送、进度、轮播信号全部排队堵死。
   现在并发发送、单连接超时、失败立即摘除。
3. WebSocket 处理补上 finally 与异常兜底：原来只有 WebSocketDisconnect 才会
   清理连接，一次 JSON 解析错误就会留下僵尸连接和僵尸任务。
4. 轮播改为服务端驱动：图片按 10 秒计时、视频等播放端 ended 信号，都跑在
   asyncio 里。中控页面被浏览器后台节流、最小化或直接关掉，电视墙依然继续
   轮播（原来靠 admin.html 里的 setTimeout，后台标签页会被节流到 1 分钟一次）。
5. 增加 PING/PONG 心跳与静默客户端回收：播放端 JS 卡死/浏览器假死时 90 秒内
   被断开，播放端会自动重连并重新同步当前节目。
6. 补上中控页一直在调用、但服务端根本没实现的 /delete 接口；补 /status 便于排查。

启动：python main.py
"""
import asyncio
import json
import logging
import math
import os
import re
import socket
import time
import uuid
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote, unquote

import uvicorn
from fastapi import FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

# --------------------------------------------------------------------------- #
# 配置
# --------------------------------------------------------------------------- #
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
MEDIA_DIR = STATIC_DIR / "media"
MEDIA_DIR.mkdir(parents=True, exist_ok=True)

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif", ".svg"}
VIDEO_EXTS = {".mp4", ".m4v", ".webm", ".ogv", ".ogg", ".mov", ".mkv", ".avi", ".flv", ".ts", ".m3u8"}

# 监听地址：默认全部网卡，部署时可用 TVWALL_HOST 指定单个网卡地址
HOST = os.getenv("TVWALL_HOST", "0.0.0.0")
PORT = int(os.getenv("TVWALL_PORT", "8000"))

# 图片停留秒数（测试时可改环境变量）
IMAGE_DURATION = float(os.getenv("TVWALL_IMAGE_SECONDS", "10"))
# 单次 ws 发送超时：超过就认为该客户端已死（局域网 3 秒足够）
SEND_TIMEOUT = 3.0
# 心跳间隔 / 判定静默失联
PING_INTERVAL = 20.0
CLIENT_TIMEOUT = 90.0
# 视频兜底：完全没收到 duration 时最多等 15 分钟；有 duration 时按 duration*1.25+30 秒
VIDEO_UNKNOWN_TIMEOUT = 900.0
# 上传上限，默认 4GB
MAX_UPLOAD_BYTES = int(float(os.getenv("TVWALL_MAX_UPLOAD_MB", "4096")) * 1024 * 1024)
CHUNK_SIZE = 1024 * 1024

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("tvwall")

START_TIME = time.time()
_UNSAFE_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')


def lan_ip() -> str:
    """探测本机在局域网中的地址，仅用于启动时打印访问地址。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            # UDP connect 只查路由，不会真的发包；失败时退回本机回环地址
            sock.connect(("223.5.5.5", 80))
            return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"


# --------------------------------------------------------------------------- #
# 素材扫描
# --------------------------------------------------------------------------- #
def classify(name: str) -> str:
    return "image" if Path(name).suffix.lower() in IMAGE_EXTS else "video"


def media_url(name: str) -> str:
    return "/static/media/" + quote(name)


def scan_media() -> list[dict[str, Any]]:
    """按文件名排序列出 media 目录下的素材。"""
    items: list[dict[str, Any]] = []
    try:
        entries = sorted(MEDIA_DIR.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:
        log.warning("扫描素材目录失败: %s", exc)
        return items
    for path in entries:
        try:
            if not path.is_file() or path.name.startswith("."):
                continue
            stat = path.stat()
        except OSError:
            continue
        items.append(
            {
                "name": path.name,
                "type": classify(path.name),
                "url": media_url(path.name),
                "size": stat.st_size,
                "mtime": stat.st_mtime,
            }
        )
    return items


# --------------------------------------------------------------------------- #
# 连接管理
# --------------------------------------------------------------------------- #
class Client:
    __slots__ = ("ws", "send_lock", "last_seen", "role", "addr")

    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.send_lock = asyncio.Lock()
        self.last_seen = time.monotonic()
        self.role = "unknown"
        self.addr = f"{ws.client.host}:{ws.client.port}" if ws.client else "?"

    def can_control(self) -> bool:
        # 老版本中控页不会发 HELLO，按 admin 兼容处理；播放端会明确声明 player
        return self.role in ("admin", "unknown")


class Hub:
    def __init__(self) -> None:
        self.clients: set[Client] = set()
        self._broadcast_lock = asyncio.Lock()

    async def connect(self, ws: WebSocket) -> Client:
        await ws.accept()
        client = Client(ws)
        self.clients.add(client)
        log.info("客户端接入 %s，当前连接数 %d", client.addr, len(self.clients))
        return client

    async def send(self, client: Client, text: str) -> bool:
        """给单个客户端发送；有超时保护，失败返回 False（调用方负责摘除）。"""
        if client.ws.client_state.name != "CONNECTED":
            return False
        async with client.send_lock:
            try:
                await asyncio.wait_for(client.ws.send_text(text), timeout=SEND_TIMEOUT)
                return True
            except asyncio.TimeoutError:
                log.warning("发送超时 %s，判定连接已失效", client.addr)
                return False
            except Exception as exc:  # 连接关闭 / 底层错误
                log.warning("发送失败 %s: %s", client.addr, exc)
                return False

    async def drop(self, client: Client) -> None:
        if client in self.clients:
            self.clients.discard(client)
            log.info("客户端断开 %s，当前连接数 %d", client.addr, len(self.clients))
        try:
            await asyncio.wait_for(client.ws.close(), timeout=2.0)
        except Exception:
            pass

    async def broadcast(self, text: str, exclude: Optional[Client] = None) -> None:
        """并发发送，任何一个客户端慢/死都不会拖住其它人和事件循环。"""
        async with self._broadcast_lock:
            targets = [c for c in list(self.clients) if c is not exclude]
            if not targets:
                return
            results = await asyncio.gather(
                *(self.send(c, text) for c in targets), return_exceptions=True
            )
            for client, ok in zip(targets, results):
                if ok is not True:
                    await self.drop(client)

    async def heartbeat_loop(self) -> None:
        while True:
            await asyncio.sleep(PING_INTERVAL)
            now = time.monotonic()
            targets = list(self.clients)
            # 只回收声明过角色（会回 PONG）的客户端；老的 VLC/OpenCV 播放端
            # 不会回心跳，但也不该被误杀
            stale = [
                c for c in targets
                if c.role != "unknown" and now - c.last_seen > CLIENT_TIMEOUT
            ]
            for client in stale:
                log.warning("客户端 %s 静默 %.0f 秒，主动断开", client.addr, now - client.last_seen)
                await self.drop(client)
            targets = [c for c in self.clients if c not in stale]
            if not targets:
                continue
            results = await asyncio.gather(
                *(self.send(c, '{"action":"PING"}') for c in targets),
                return_exceptions=True,
            )
            for client, ok in zip(targets, results):
                if ok is not True:
                    await self.drop(client)


hub = Hub()


# --------------------------------------------------------------------------- #
# 播放状态 / 服务端轮播
# --------------------------------------------------------------------------- #
class CastState:
    def __init__(self) -> None:
        self.mode: Optional[str] = None      # None | "image" | "video"
        self.index = -1                      # 当前项在同类列表中的下标
        self.current: Optional[dict[str, Any]] = None
        self.duration = 0.0                  # 播放端上报的视频时长
        self.started_at = 0.0
        self.last_cast: Optional[str] = None
        self.last_cast_at = 0.0
        self.cast_id = 0                     # 每推一条自增，用来丢弃上一轮残留的结束信号
        self.progress_source: Optional[int] = None  # 当前这条进度只认第一块上报的屏
        self.progress_at = 0.0               # 进度源最后一次上报的时间
        self._task: Optional[asyncio.Task] = None
        self._advance = asyncio.Event()

    # -------------------------- 对外广播 -------------------------- #
    def state_payload(self) -> dict[str, Any]:
        total = 0
        if self.mode:
            total = sum(1 for i in scan_media() if i["type"] == self.mode)
        return {
            "action": "ROTATION_STATE",
            "mode": self.mode,
            "index": self.index,
            "position": self.index + 1 if self.mode and self.index >= 0 else 0,
            "total": total,
            "image_duration": IMAGE_DURATION,
        }

    async def broadcast_state(self) -> None:
        await hub.broadcast(json.dumps(self.state_payload(), ensure_ascii=False))

    async def send_state(self, client: Client) -> None:
        await hub.send(client, json.dumps(self.state_payload(), ensure_ascii=False))
        if self.last_cast:
            await hub.send(client, self.last_cast)

    # -------------------------- 推送单条 -------------------------- #
    async def _cast(self, item: dict[str, Any], rotation: bool, position: int = 0, total: int = 0) -> None:
        self.current = item
        self.duration = 0.0
        self.started_at = time.monotonic()
        self.last_cast_at = self.started_at
        self.cast_id += 1
        self.progress_source = None
        self.progress_at = 0.0
        self._advance.clear()
        payload = {
            # 注意：CAST 消息故意不带 action 字段，保持和老播放端
            # （client_player.py / seamless_render.py 见到 action 就丢弃）兼容
            "type": item["type"],
            "url": item["url"],
            "name": item.get("name", ""),
            "is_rotation": bool(rotation),
            "position": position,
            "total": total,
            "image_duration": IMAGE_DURATION if item["type"] == "image" else 0,
            "cast_id": self.cast_id,
        }
        text = json.dumps(payload, ensure_ascii=False)
        self.last_cast = text
        log.info("推送 %s：%s", "轮播" if rotation else "单条", item.get("name") or item["url"])
        await hub.broadcast(text)

    async def cast_now(self, raw_url: str) -> bool:
        """中控手动推一条：只允许推送 media 目录里真实存在的文件。"""
        name = unquote(raw_url.rsplit("/", 1)[-1])
        target = (MEDIA_DIR / name).resolve()
        try:
            target.relative_to(MEDIA_DIR.resolve())
        except ValueError:
            log.warning("拒绝非法路径: %s", raw_url)
            return False
        if not target.is_file():
            log.warning("素材不存在: %s", raw_url)
            return False
        await self.stop_rotation(reason="手动推送")
        await self._cast(
            {"name": target.name, "type": classify(target.name), "url": media_url(target.name)},
            rotation=False,
        )
        return True

    # -------------------------- 轮播控制 -------------------------- #
    async def _cancel_task(self) -> None:
        task, self._task = self._task, None
        if task and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    async def start_rotation(self, mode: str) -> None:
        await self._cancel_task()
        items = [i for i in scan_media() if i["type"] == mode]
        if not items:
            log.warning("没有可轮播的 %s 素材", mode)
            self.mode = None
            await self.broadcast_state()
            return
        self.mode = mode
        self.index = -1
        log.info("开始 %s 轮播，共 %d 条", mode, len(items))
        await self.broadcast_state()
        self._task = asyncio.create_task(self._rotation_loop(mode))

    async def stop_rotation(self, reason: str = "") -> None:
        was_rotating = self.mode is not None
        await self._cancel_task()
        self.mode = None
        if was_rotating:
            log.info("停止轮播%s", f"：{reason}" if reason else "")
            await self.broadcast_state()

    async def shutdown(self) -> None:
        """服务关闭时只取消任务，不再往即将断开的连接里广播。"""
        await self._cancel_task()
        self.mode = None

    async def on_media_ended(self, msg: dict[str, Any]) -> None:
        if not self.mode or not self.current:
            return
        if self.current["type"] == "image":
            return
        cast_id = msg.get("cast_id")
        if isinstance(cast_id, int):
            if cast_id != self.cast_id:
                return  # 上一轮视频残留的结束信号
        else:
            # 老版本播放端不带 cast_id，退化为时间 + url 判断
            if time.monotonic() - self.last_cast_at < 1.0:
                return
            url = msg.get("url")
            if url and url != self.current["url"]:
                return
        self._advance.set()

    async def _rotation_loop(self, mode: str) -> None:
        try:
            while self.mode == mode:
                playlist = [i for i in scan_media() if i["type"] == mode]
                if not playlist:
                    log.warning("轮播列表为空，停止")
                    break
                self.index = (self.index + 1) % len(playlist)
                item = playlist[self.index]
                await self._cast(item, True, position=self.index + 1, total=len(playlist))
                await self._wait_for_advance(item)
            self.mode = None
            await self.broadcast_state()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("轮播任务异常，已停止")
            self.mode = None
            await self.broadcast_state()

    async def _wait_for_advance(self, item: dict[str, Any]) -> None:
        if item["type"] == "image":
            try:
                await asyncio.wait_for(self._advance.wait(), timeout=IMAGE_DURATION)
            except asyncio.TimeoutError:
                pass
            return
        # 视频：等播放端 MEDIA_ENDED；同时按上报时长做兜底，播放端卡死也能切走
        while True:
            try:
                await asyncio.wait_for(self._advance.wait(), timeout=2.0)
                return
            except asyncio.TimeoutError:
                elapsed = time.monotonic() - self.started_at
                if self.duration > 0:
                    limit = max(self.duration * 1.25 + 30, 120.0)
                else:
                    limit = VIDEO_UNKNOWN_TIMEOUT
                if elapsed > limit:
                    log.warning("视频 %.0f 秒没有结束信号，强制切下一条", elapsed)
                    return


cast_state = CastState()


# --------------------------------------------------------------------------- #
# 消息处理
# --------------------------------------------------------------------------- #
async def handle_message(client: Client, text: str) -> None:
    try:
        msg = json.loads(text)
    except (ValueError, TypeError):
        log.warning("收到非法 JSON（%s），已忽略", client.addr)
        return
    if not isinstance(msg, dict):
        return

    action = msg.get("action")

    if action == "PONG":
        return
    if action == "HELLO":
        client.role = str(msg.get("role") or "unknown")[:16]
        log.info("客户端 %s 声明角色 %s", client.addr, client.role)
        return
    if action == "REQUEST_STATE":
        await cast_state.send_state(client)
        return

    if action == "PROGRESS_UPDATE":
        duration = msg.get("duration")
        if isinstance(duration, (int, float)) and math.isfinite(duration) and duration > 0:
            cast_state.duration = float(duration)
        cast_id = msg.get("cast_id")
        if isinstance(cast_id, int) and cast_id != cast_state.cast_id:
            return  # 上一条素材残留的进度，丢弃，否则中控进度条会来回跳
        now = time.monotonic()
        # 多块屏只转发一路，避免进度在几个值之间抖动；
        # 但这一路超过 3 秒没动静就允许别的屏接管，否则某块屏一停就永远没有进度了
        if (cast_state.progress_source is not None
                and cast_state.progress_source != id(client)
                and now - cast_state.progress_at < 3.0):
            return
        if cast_state.progress_source != id(client):
            cast_state.progress_source = id(client)
            log.info("进度源切换为 %s", client.addr)
        cast_state.progress_at = now
        await hub.broadcast(text, exclude=client)
        return

    if action == "MEDIA_ERROR":
        log.warning("播放端报错: %s", text[:300])
        await hub.broadcast(text, exclude=client)
        return

    if action == "MEDIA_ENDED":
        await cast_state.on_media_ended(msg)
        await hub.broadcast(text, exclude=client)
        return

    if action in ("START_ROTATION", "STOP_ROTATION", "CAST", None) and not client.can_control():
        log.info("忽略非中控端 %s 的控制消息", client.addr)
        return

    if action == "START_ROTATION":
        mode = msg.get("type")
        if mode not in ("image", "video"):
            log.warning("START_ROTATION 参数错误: %s", text[:200])
            return
        await cast_state.start_rotation(mode)
        return

    if action == "STOP_ROTATION":
        await cast_state.stop_rotation(reason="中控停止")
        return

    if msg.get("url"):
        if not await cast_state.cast_now(str(msg["url"])):
            await hub.send(client, json.dumps({"action": "CAST_FAILED", "url": msg["url"]}, ensure_ascii=False))
        return

    log.info("忽略未知消息: %s", text[:200])


# --------------------------------------------------------------------------- #
# FastAPI 应用
# --------------------------------------------------------------------------- #
app = FastAPI(title="电视墙推送服务")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.middleware("http")
async def no_cache_html(request, call_next):
    response = await call_next(request)
    path = request.url.path.lower()
    if path.endswith(".html") or path in ("/", "/player"):
        response.headers["Cache-Control"] = "no-store, must-revalidate"
    return response


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "admin.html")


@app.get("/player")
async def player_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "player.html")


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    client = await hub.connect(websocket)
    try:
        await cast_state.send_state(client)
        while True:
            text = await websocket.receive_text()
            client.last_seen = time.monotonic()
            await handle_message(client, text)
    except WebSocketDisconnect:
        pass
    except Exception:
        log.exception("WebSocket 会话异常 %s", client.addr)
    finally:
        if cast_state.progress_source == id(client):
            cast_state.progress_source = None
        await hub.drop(client)


# ------------------------------- 上传 -------------------------------------- #
def _safe_filename(raw: str) -> str:
    name = Path(raw.replace("\\", "/")).name.strip()
    name = _UNSAFE_NAME.sub("_", name).lstrip(".")
    if not name:
        name = f"upload_{int(time.time())}.bin"
    if len(name) > 180:
        stem, suffix = Path(name).stem[:150], Path(name).suffix[:20]
        name = stem + suffix
    return name


@app.post("/upload")
async def upload_file(file: UploadFile = File(...)) -> dict[str, Any]:
    name = _safe_filename(file.filename or "")
    target = MEDIA_DIR / name
    tmp = MEDIA_DIR / f".{name}.{uuid.uuid4().hex}.part"
    total = 0
    try:
        # 分块读 + 线程池写，避免大文件把事件循环（以及所有 WebSocket）卡死
        def _open():
            return open(tmp, "wb")

        handle = await run_in_threadpool(_open)
        try:
            while True:
                chunk = await file.read(CHUNK_SIZE)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="文件超过大小上限")
                await run_in_threadpool(handle.write, chunk)
            await run_in_threadpool(handle.flush)
            await run_in_threadpool(os.fsync, handle.fileno())
        finally:
            await run_in_threadpool(handle.close)
        # 原子替换：播放端不会读到写了一半的文件
        try:
            await run_in_threadpool(os.replace, str(tmp), str(target))
        except OSError:
            raise HTTPException(
                status_code=409,
                detail="同名素材正在被播放器占用，请先把电视墙切到别的素材再覆盖上传",
            )
    except HTTPException:
        tmp.unlink(missing_ok=True)
        raise
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        log.exception("上传失败")
        raise HTTPException(status_code=500, detail=f"上传失败: {exc}") from exc
    finally:
        await file.close()

    log.info("上传完成 %s（%.1f MB）", name, total / 1024 / 1024)
    return {"url": media_url(name), "name": name, "size": total}


@app.get("/files")
async def list_files() -> dict[str, Any]:
    items = scan_media()
    return {
        "items": items,
        "files": [i["name"] for i in items],
        "counts": {
            "image": sum(1 for i in items if i["type"] == "image"),
            "video": sum(1 for i in items if i["type"] == "video"),
        },
        "rotation": cast_state.state_payload(),
    }


@app.delete("/delete")
async def delete_file(filename: str) -> dict[str, Any]:
    target = (MEDIA_DIR / unquote(filename)).resolve()
    try:
        target.relative_to(MEDIA_DIR.resolve())
    except ValueError:
        raise HTTPException(status_code=400, detail="非法文件名")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    await run_in_threadpool(target.unlink)
    log.info("删除素材 %s", target.name)
    return {"ok": True, "name": target.name}


@app.get("/status")
async def status() -> dict[str, Any]:
    source = next((c.addr for c in hub.clients if id(c) == cast_state.progress_source), None)
    return {
        "uptime_seconds": int(time.time() - START_TIME),
        "clients": [
            {"addr": c.addr, "role": c.role, "idle": round(time.monotonic() - c.last_seen, 1)}
            for c in hub.clients
        ],
        "rotation": cast_state.state_payload(),
        "current": cast_state.current,
        "progress": {
            "source": source,
            "age_seconds": (
                round(time.monotonic() - cast_state.progress_at, 1) if cast_state.progress_at else None
            ),
        },
        "media": len(scan_media()),
        "image_duration": IMAGE_DURATION,
    }


_heartbeat_task: Optional[asyncio.Task] = None


def _cleanup_part_files() -> None:
    """清理上次异常退出留下的未完成上传临时文件。"""
    for p in MEDIA_DIR.glob(".*.part"):
        try:
            if time.time() - p.stat().st_mtime > 3600:
                p.unlink()
        except OSError:
            pass


@app.on_event("startup")
async def on_startup() -> None:
    global _heartbeat_task
    _heartbeat_task = asyncio.create_task(hub.heartbeat_loop())
    await run_in_threadpool(_cleanup_part_files)
    ip = lan_ip()
    log.info("服务已启动，素材目录：%s（%d 个文件）", MEDIA_DIR, len(scan_media()))
    log.info("中控页 http://%s:%d/   播放页 http://%s:%d/player", ip, PORT, ip, PORT)


@app.on_event("shutdown")
async def on_shutdown() -> None:
    if _heartbeat_task:
        _heartbeat_task.cancel()
    await cast_state.shutdown()


if __name__ == "__main__":
    uvicorn.run(
        app,
        host=HOST,
        port=PORT,
        log_level="info",
        ws_ping_interval=20,
        ws_ping_timeout=20,
        timeout_keep_alive=65,
    )
