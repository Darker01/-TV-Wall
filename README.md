# 📺 电视墙推送系统

> 局域网多屏投放系统：一个中控页面，控制多块电视屏；浏览器即播放端，无需安装任何客户端。

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-WebSocket-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Frontend](https://img.shields.io/badge/Frontend-原生%20JS-f7df1e?logo=javascript&logoColor=black)](#)
[![Database](https://img.shields.io/badge/Database-无%20(文件系统)-success)](#)

---

## 目录

- [项目简介](#项目简介)
- [功能特性](#功能特性)
- [系统架构](#系统架构)
- [目录结构](#目录结构)
- [环境准备与配置](#环境准备与配置)
- [启动与访问](#启动与访问)
- [使用指南](#使用指南)
- [通信协议](#通信协议)
- [HTTP 接口](#http-接口)
- [稳定性设计](#稳定性设计)
- [常见问题](#常见问题)
- [已知限制](#已知限制)
- [浏览器兼容性](#浏览器兼容性)
- [更新记录](#更新记录)

---

## 项目简介

**电视墙推送系统** 是一个面向局域网的多屏内容投放工具，适合展厅、会议室、门店、值班室等场景：一台服务器 + 若干块接在电视上的电脑/盒子，打开一个网页就是播放端。

中控人员只需在浏览器里上传素材、点「推送」或「开启轮播」，所有电视屏就会同步播放。支持图片与视频混播、视频播完自动切下一条、实时进度回看、当前画面预览。

- **零客户端**：电视端只需要 Chrome / Edge，打开一个 URL 即可，不需要安装播放软件
- **零安装**：服务端只有 `main.py` 一个文件，素材就是磁盘上的文件，没有数据库
- **零构建**：前端是原生 HTML/CSS/JS，不依赖 npm、不需要打包，离线局域网也能用
- **服务端驱动**：轮播由服务端调度，中控页面关掉、最小化、被浏览器节流都不会停
- **可自愈**：断线自动重连、播放卡死自动切条、僵尸连接自动回收

---

## 功能特性

| 模块 | 能力 |
|---|---|
| 内容投放 | 单条推送、图片轮播、视频轮播、多屏广播同步 |
| 轮播调度 | 图片按固定时长切换（默认 10 秒）、视频等播放结束信号、播放端卡死自动兜底切条 |
| 中控面板 | 素材列表、一键推送、轮播开关、实时进度条、**当前画面预览窗口**、上传进度 |
| 素材管理 | 浏览器上传（分块、原子写入）、删除、中文/空格文件名、按文件名排序 |
| 播放页 | 打开即自动播放、自动全屏（浏览器允许时）、断线重连、异常自恢复 |
| 稳定性 | 心跳保活、静默连接回收、单连接发送超时、事件循环不被大文件上传阻塞 |
| 可观测性 | 结构化日志、`/status` 实时状态（连接、轮播、进度源、运行时长） |

---

## 系统架构

```text
   中控浏览器 (admin.html)                播放页 × N (player.html)
            │                                      │
            └────────── WebSocket / HTTP ──────────┘
                               │
                               ▼
                     main.py（FastAPI，单进程）
                     ├─ Hub         连接管理 / 广播 / 心跳
                     ├─ CastState   轮播调度 / 进度汇总
                     └─ StaticFiles 页面与素材（/static）
                               │
                          static/media/
```

**三条核心链路**

1. **推送**：中控 → 服务端 → 广播给所有播放页（`CAST` 消息）
2. **轮播**：服务端持有轮播任务，图片靠定时器、视频靠播放页 `MEDIA_ENDED` 推进
3. **回传**：播放页上报 `PROGRESS_UPDATE`，服务端汇总后转发给中控（同时用于预览同步）

---

## 目录结构

```text
电视墙/
├── main.py                  # 服务端：HTTP + WebSocket + 轮播调度（单文件）
├── requirements.txt         # Python 依赖
├── static/
│   ├── admin.html           # 中控页：素材管理、轮播控制、预览、进度
│   ├── player.html          # 播放页：全屏播放、断线重连、卡死自愈
│   └── media/               # 素材目录（首次启动自动创建）
├── 启动电视墙.BAT            # 电视端启动模板（首次使用需填入服务器地址）
└── README.md
```

> `static/media/` 是数据目录，不建议提交到 Git；仓库里保留一个 `.gitkeep` 即可。
> 提交前建议先用 `.gitignore` 排除 `__pycache__/`、`static/media/*`、`*.part`、`*.log` 等。

---

## 环境准备与配置

### 1. 运行环境

| 项目 | 要求 |
|---|---|
| 操作系统 | Windows 10/11（Linux、macOS 同样可运行） |
| Python | **3.10 及以上**（开发验证于 3.13；3.9 因 asyncio 事件循环差异未验证） |
| 播放端浏览器 | Chrome / Edge（Chromium 90+） |
| 网络 | 服务器与各显示终端在同一局域网 |
| 端口 | 默认 `8000/TCP`，可自定义 |

### 2. 安装 Python（Windows）

1. 打开 <https://www.python.org/downloads/windows/>，下载 3.10+ 的 64 位安装包
2. 安装时**务必勾选 `Add python.exe to PATH`**
3. 重新打开一个命令提示符，验证：

```bat
python --version
pip --version
```

如果提示"不是内部或外部命令"，可以改用 `py -3 --version`，或重新安装并勾选 PATH。

### 3. 获取代码

```bat
git clone <仓库地址> 电视墙
cd 电视墙
```

也可以直接下载 ZIP 解压，效果一样。

### 4. 创建虚拟环境（推荐，可跳过）

```bat
cd /d <项目目录>
python -m venv .venv
.venv\Scripts\activate.bat
```

PowerShell 下激活命令不同：

```powershell
.\.venv\Scripts\Activate.ps1
```

> 若提示"禁止运行脚本"，先执行一次 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`。
> 激活成功后命令行前面会出现 `(.venv)` 前缀。

### 5. 安装依赖

```bat
python -m pip install --upgrade pip
pip install -r requirements.txt
```

网络较慢时换国内镜像：

```bat
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```

验证依赖是否完整：

```bat
python -c "import fastapi, uvicorn, multipart; print('依赖就绪')"
```

> `python-multipart` 是上传功能的必需依赖，漏装时 `/upload` 会直接报错。

### 6. 配置服务参数

全部通过环境变量配置，不设置则使用默认值：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `TVWALL_HOST` | `0.0.0.0` | 监听地址。`0.0.0.0` = 监听全部网卡；只想绑定某个网卡时填本机 IP |
| `TVWALL_PORT` | `8000` | 监听端口 |
| `TVWALL_IMAGE_SECONDS` | `10` | 图片轮播停留秒数 |
| `TVWALL_MAX_UPLOAD_MB` | `4096` | 单文件上传上限（MB） |

**PowerShell（仅当前窗口有效）**

```powershell
$env:TVWALL_HOST = "0.0.0.0"
$env:TVWALL_PORT = "8000"
$env:TVWALL_IMAGE_SECONDS = "10"
python main.py
```

**CMD（仅当前窗口有效）**

```bat
set TVWALL_HOST=0.0.0.0
set TVWALL_PORT=8000
set TVWALL_IMAGE_SECONDS=10
python main.py
```

**永久生效（当前用户，新开窗口后生效）**

```bat
setx TVWALL_PORT "8000"
```

**推荐做法**：在项目根目录建一个 `run.bat`，把参数和启动写在一起，双击即可：

```bat
@echo off
cd /d %~dp0
set TVWALL_HOST=0.0.0.0
set TVWALL_PORT=8000
set TVWALL_IMAGE_SECONDS=10
python main.py
pause
```

代码内还有几个稳定性常量（`main.py` 顶部，改完需重启）：

| 常量 | 默认值 | 说明 |
|---|---|---|
| `SEND_TIMEOUT` | `3.0` 秒 | 单个 WebSocket 发送超时，超时即判定连接失效 |
| `PING_INTERVAL` | `20` 秒 | 心跳间隔 |
| `CLIENT_TIMEOUT` | `90` 秒 | 声明过角色的客户端静默多久被回收 |
| `VIDEO_UNKNOWN_TIMEOUT` | `900` 秒 | 完全拿不到视频时长时的最长等待 |

### 7. 网络与防火墙

1. 查服务器地址：命令行执行 `ipconfig`，记下"IPv4 地址"
2. 放行端口（管理员身份打开命令行）：

```bat
netsh advfirewall firewall add rule name="TVWall-8000" dir=in action=allow protocol=TCP localport=8000
```

3. 在另一台电脑上访问 `http://<服务器IP>:8000/status` 应返回 JSON
4. 如果仍不通：检查两台机器是否同网段、是否有代理/VPN 干扰、是否被安全软件拦截

### 8. 启动与自检

```bat
python main.py
```

正常启动后终端会打印：

```text
2026-01-01 09:00:00 [INFO] 服务已启动，素材目录：...\static\media（0 个文件）
2026-01-01 09:00:00 [INFO] 中控页 http://<服务器IP>:8000/   播放页 http://<服务器IP>:8000/player
```

日志里的 `<服务器IP>` 是服务启动时自动探测到的本机局域网地址，实际以输出为准。

自检接口：

```powershell
Invoke-RestMethod http://<服务器IP>:8000/status | ConvertTo-Json -Depth 4
```

### 9. 常见启动错误

| 报错 | 原因 | 处理 |
|---|---|---|
| `No module named 'multipart'` | 缺少 `python-multipart` | `pip install python-multipart` |
| `No module named 'fastapi'` | 依赖未安装或用错解释器 | 确认虚拟环境已激活，重新安装依赖 |
| `[Errno 10048]` 地址已被使用 | 端口被占用 | 换端口，如 `set TVWALL_PORT=8080`；用 `netstat -ano` 查占用进程 |
| `[Errno 10049]` 无法分配请求的地址 | `TVWALL_HOST` 不是本机地址 | 改成 `0.0.0.0` 或 `ipconfig` 里的地址 |
| 浏览器一直显示"正在连接服务器" | 服务未启动或 WebSocket 被拦 | 看服务端控制台日志，检查防火墙与 `/status` |

---

## 启动与访问

启动服务后，按下表访问（把 `<服务器IP>` 换成服务器实际局域网地址，`ipconfig` 可查；**尖括号本身不要保留**）：

| 页面 | 地址 | 说明 |
|---|---|---|
| 中控页 | `http://<服务器IP>:8000/` | 上传素材、推送、轮播、预览与进度 |
| 播放页 | `http://<服务器IP>:8000/player` | 电视端全屏播放 |
| 状态接口 | `http://<服务器IP>:8000/status` | 连接数、当前节目、进度源、运行时长 |

上面两个短地址与静态文件地址等价，直接访问也可以：

- 中控页：`http://<服务器IP>:8000/static/admin.html`
- 播放页：`http://<服务器IP>:8000/static/player.html`

> 在本机调试时，把 `<服务器IP>` 换成 `127.0.0.1` 即可。

首次打开中控，`static/media/` 为空是正常的，上传素材后列表会自动刷新。

---

## 使用指南

### 中控页

1. **上传素材**：选择文件 → 「开始上传素材」，支持中文与空格文件名，上传过程有进度条
2. **推送单条**：素材列表点「推送」，立即全屏播放（视频会循环，直到下一次推送）
3. **开启轮播**：点列下方的橙色按钮，服务端接管调度；再次点击停止
4. **查看状态**：顶部显示当前节目、进度条、总时长；下方「当前播放预览」实时显示画面
5. **删除素材**：列表点「删除」；正在播放中的文件可能因 Windows 文件占用而删除失败，先切到其他素材再删

### 播放页（电视端部署）

直接用浏览器打开 `http://<服务器IP>:8000/player` 即可。为了让电视开机即进入播放界面，推荐用批处理启动 Chrome：

```bat
@echo off
set "SERVER_URL=http://<服务器IP>:8000"

taskkill /F /IM chrome.exe /T >nul 2>&1
start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" ^
  --autoplay-policy=no-user-gesture-required ^
  --start-fullscreen ^
  --user-data-dir="C:\ChromePlayerProfile" ^
  "%SERVER_URL%/player"
```

> 仓库里的 `启动电视墙.BAT` 就是这份模板：没把 `<服务器IP>` 改成实际地址时，它会提示并退出，不会误启动。

关键参数：

| 参数 | 作用 |
|---|---|
| `--kiosk` / `--start-fullscreen` | 全屏（`kiosk` 更彻底，无地址栏、不能退出） |
| `--autoplay-policy=no-user-gesture-required` | 允许带声音自动播放 |
| `--user-data-dir` | 独立配置目录，避免与日常浏览器互相干扰 |

> 浏览器规范要求「用户手势」才能由 JS 主动全屏。播放页会先尝试一次，失败则在第一次点击/按键时补上；**用上面的启动参数才是稳定的全屏方案**。

把批处理放进「启动」文件夹或计划任务，即可实现开机自动上墙。

### 远程投放 / 二次开发

服务端协议是纯 WebSocket + JSON 的，任何语言都能接入。例如脱离中控页，直接用脚本开始视频轮播：

```python
import asyncio, json
import websockets

async def main():
    async with websockets.connect("ws://<服务器IP>:8000/ws") as ws:
        await ws.send(json.dumps({"action": "HELLO", "role": "admin"}))
        await ws.send(json.dumps({"action": "START_ROTATION", "type": "video"}))
        await asyncio.sleep(3600)   # 保持连接

asyncio.run(main())
```

---

## 通信协议

WebSocket 端点：`ws://<服务器IP>:8000/ws`，消息为 JSON 文本帧。

### 服务端 → 客户端

| 消息 | 说明 |
|---|---|
| `{"type":"video","url":"/static/media/x.mp4","name":"x.mp4","is_rotation":true,"position":1,"total":2,"image_duration":0,"cast_id":7}` | **推送**。消息不带 `action` 字段，客户端以「是否存在 `url`」区分推送与状态消息 |
| `{"action":"ROTATION_STATE","mode","index","position","total","image_duration"}` | 轮播状态变化（开始/停止/结束）。`mode` 为 `null` 表示未轮播 |
| `{"action":"PING"}` | 心跳，每 20 秒一次 |
| `{"action":"CAST_FAILED","url"}` | 中控推送了不存在的素材时的回执 |

### 客户端 → 服务端

| 消息 | 说明 |
|---|---|
| `{"action":"HELLO","role":"admin"}` 或 `"player"` | 声明角色。未声明角色的连接按中控兼容处理 |
| `{"action":"REQUEST_STATE"}` | 请求当前状态，服务端回 `ROTATION_STATE` + 最近一次推送 |
| `{"action":"PROGRESS_UPDATE","url","cast_id","currentTime","duration","percent"}` | 播放进度，供中控显示与预览同步 |
| `{"action":"MEDIA_ENDED","cast_id","url"}` | 视频播放结束，驱动轮播切下一条 |
| `{"action":"MEDIA_ERROR","url","cast_id","reason"}` | 播放异常上报（加载失败、卡顿等） |
| `{"action":"START_ROTATION","type":"image"}` 或 `"video"` | 开始轮播（仅中控） |
| `{"action":"STOP_ROTATION"}` | 停止轮播（仅中控） |
| `{"action":"CAST","type","url"}` | 手动推送单条（仅中控） |
| `{"action":"PONG"}` | 心跳应答 |

### 轮播状态机

```text
                 START_ROTATION
   待机 ───────────────────────────► 轮播中
    ▲                                  │
    │  STOP_ROTATION                   │ 每一条：
    │  列表为空 / 全部素材删除          │   CAST → 等待推进
    └──────────────────────────────────┘
                     推进条件：
                       图片：服务端计时 IMAGE_DURATION 秒
                       视频：收到 MEDIA_ENDED（带正确 cast_id）
                             或等待超过 max(时长×1.25+30, 120) 秒强制切条
```

### 关键约定

- **`cast_id`**：每推一条自增。播放页回传 `MEDIA_ENDED` / `PROGRESS_UPDATE` 时带回，服务端据此丢弃上一轮残留信号，避免跳条与进度回跳
- **进度源**：多块屏同时上报时只转发一路；该路 3 秒无动静自动切换，避免被某块卡住的屏"钉死"
- **控制权限**：`START_ROTATION` / `STOP_ROTATION` / `CAST` 只接受中控角色，播放页只能上报状态

---

## HTTP 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/` | 中控页（`admin.html`） |
| `GET` | `/player` | 播放页（`player.html`） |
| `GET` | `/files` | 素材列表：`items[]`（含 `name/type/url/size/mtime`）、`counts`、`rotation` |
| `POST` | `/upload` | 上传素材，`multipart/form-data`，字段名 `file` |
| `DELETE` | `/delete?filename=<名字>` | 删除素材（做了目录穿越校验） |
| `GET` | `/status` | 运行状态：连接列表、轮播状态、当前节目、进度源、运行时长 |
| `GET` | `/static/media/<文件>` | 素材静态文件（支持 Range，视频可拖动） |

`/status` 示例：

```json
{
  "uptime_seconds": 3821,
  "clients": [
    {"addr": "<服务器IP>:51322", "role": "player", "idle": 0.8},
    {"addr": "<服务器IP>:51440", "role": "admin", "idle": 2.1}
  ],
  "rotation": {"action": "ROTATION_STATE", "mode": "video", "index": 0, "position": 1, "total": 2, "image_duration": 10},
  "current": {"name": "宣传片.mp4", "type": "video", "url": "/static/media/%E5%AE%A3%E4%BC%A0%E7%89%87.mp4"},
  "progress": {"source": "<服务器IP>:51322", "age_seconds": 0.6},
  "media": 5,
  "image_duration": 10
}
```

---

## 稳定性设计

这套系统运行在"常年不关"的电视墙上，稳定性是重点，代码里做了这些事：

| 问题 | 处理方式 |
|---|---|
| 单个电视网络半断，广播被永久挂起 | 每连接独立发送锁 + 3 秒发送超时；失败立即摘除该连接，其余客户端无感 |
| 死连接越积越多 | PING/PONG 心跳 + 90 秒静默回收（只回收声明过角色的连接，避免误杀不响应心跳的旧页面） |
| 大文件上传把整个服务卡死 | 分块读取 + 线程池写盘 + 临时文件原子替换；上传期间推送/心跳照常 |
| 中控页面被浏览器节流 / 关掉，轮播停摆 | 轮播任务跑在服务端 asyncio 中，中控只是遥控器 |
| 播放页卡住，`ended` 永不到来 | 播放页 15 秒重试、45 秒上报切条；服务端按上报时长 1.25 倍兜底强切 |
| 浏览器自动播放被拦 | 带声音播放失败 → 静音重试 → 等待一次点击解锁，并持续重试 |
| 断网 / 服务重启 | 播放页指数退避重连，连上后自动同步当前节目，不再整页刷新 |
| 长时间运行内存增长 | 每次切条后释放上一路视频解码器与缓冲 |
| 视频格式导致 `duration` 异常 | 服务端忽略 `NaN/Infinity`，不会因此永不切条 |
| 切条瞬间进度条乱跳 | `cast_id` + `url` 双重过滤，切换时瞬时归零不走动画 |
| 多屏进度值互相打架 | 单进度源转发 + 3 秒无动静自动接管 |

---

## 常见问题

**Q：电视墙运行几小时后整墙卡住不动？**
早期版本存在广播串行阻塞、大文件上传阻塞事件循环、轮播依赖中控页定时器等问题，已在当前版本修复。升级后需要**重启服务端并刷新中控页和播放页**。

**Q：中控进度条不动 / 时间是 `00:00 / 00:00`？**
按顺序排查：

1. 播放页是否刷新过（Ctrl+F5）——旧页面不会带 `cast_id`
2. 打开 `/status`，看 `progress.source` 是否有值、`age_seconds` 是否在增长
3. 中控进度条下方若出现红色提示，说明服务端确实没收到播放页上报，通常是播放页没在播放
4. 中控的预览窗口本身也在播同一素材，若预览正常而进度条不动，基本就是播放页没上报

**Q：另一台电脑打开中控/播放页，已连接的屏会断？**
早期版本所有连接共用无保护的串行广播，新连接一多会互相拖垮。当前版本每个连接独立发送、独立超时，新连接只给自己补发当前节目，不会影响已有连接。

**Q：上传同名素材报 409？**
文件正在被播放器读取（Windows 文件锁）。先把电视墙切到别的素材，再上传覆盖。

**Q：某个视频播不了 / 黑屏？**
播放页就是浏览器，只支持浏览器能解码的格式（推荐 `H.264 + AAC` 的 `.mp4`，或 `.webm`）。`.mkv`、`.avi`、部分 HEVC 无法播放，建议转码后再上传。

**Q：视频没有声音？**
Chrome 需要 `--autoplay-policy=no-user-gesture-required` 才允许带声音自动播放；页面在无法带声音自动播放时会退化为静音播放，并在左下角提示。

**Q：为什么打开播放页没有全屏？**
浏览器禁止无用户手势的 JS 全屏。请用带 `--kiosk` 或 `--start-fullscreen` 的快捷方式启动。

**Q：中文文件名/带空格的文件名有问题吗？**
已支持。服务端会做 URL 编码，前端按编码后的地址访问与匹配。

**Q：端口被占用 / 电视端打不开？**
改 `TVWALL_PORT`；确认 Windows 防火墙放行该端口；确认电视端与服务器在同一网段，且 `TVWALL_HOST` 不是只监听某个网卡。

---

## 已知限制

- **无鉴权**：仅设计用于可信内网，请勿直接暴露到公网
- **单进程**：一个 uvicorn 进程，适合局域网几十块屏的规模；更大规模需引入消息队列/多实例
- **素材靠文件名排序**：轮播顺序 = 文件名升序，可用 `01_xxx.mp4`、`02_xxx.mp4` 命名控制顺序
- **图片时长全局统一**：由 `TVWALL_IMAGE_SECONDS` 控制，不支持单张单独设置
- **中控的预览会额外拉一路视频流**：跨机部署时相当于同一文件被读两次，属预期开销
- **播放进度以一块屏为准**：多屏轻微不同步时，进度条显示的是当前进度源那块屏

---

## 浏览器兼容性

| 客户端 | 支持情况 |
|---|---|
| Chrome / Edge（Chromium 90+） | ✅ 推荐 |
| Firefox | ⚠️ 基本可用，自动播放策略更严格 |
| Safari / iOS | ⚠️ 未专门适配，全屏与自动播放限制较多 |

---

## 更新记录

- **稳定性重构**：修复长时间运行后整墙卡死、上传阻塞、多连接互相拖垮；轮播改为服务端驱动
- **体验增强**：中控预览窗口、进度条抗抖动、进度源自动接管、播放页自动全屏与断线重连
- **接口补齐**：`/delete`、`/status`、`/`、`/player`；素材接口返回类型与编码 URL
- **工程整理**：默认监听 `0.0.0.0`、启动日志自动探测本机地址、补充 `requirements.txt`

---

## 许可

作者：Darker
本项目目前为开源性工具，作为企业内部宣传使用，如在外网发布使用风险自担。

---

<div align="center">

如果这个项目对你有帮助，欢迎 Star ⭐

</div>
