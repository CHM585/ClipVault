# ClipVault — 全网视频极速保存工坊

一款极简暗黑玻璃拟态风格的本地/自托管全栈视频保存网页应用。复制任意视频链接（或带中文文案的平台分享文本）粘贴到网页中，即可智能解析清晰度、实时监控进度，并一键保存高清 MP4 视频或高品质 MP3 音频。

## 核心特性

- **抖音免 Cookie 无水印原画**：内置单线程 Playwright 无头 Edge/Chrome 引擎，无需读取被锁定的日常浏览器 Cookie 数据库，直接提取抖音无水印原画流。
- **支持 1000+ 主流平台与直链**：基于 `yt-dlp` + `FFmpeg`，支持 Bilibili、YouTube、TikTok、X/Twitter、Instagram 以及 MP4/M3U8 直链。
- **智能提取分享文案**：直接粘贴带标题与表情符号的完整分享文本，自动识别其中的视频链接或抖音作品 ID。
- **视频 / 仅音频双模式**：自动探测可用清晰度（4K / 2K / 1080P / 720P 等）并无损封装为 `MP4`，也支持一键提取 `320kbps MP3` 或原生 `M4A` 音轨。
- **实时任务队列与内置媒体库**：支持多任务进度/网速/剩余时间显示、持久化历史记录、搜索筛选、内置暗黑灯箱在线播放以及浏览器另存为。

---

## 下载与使用

### 方式一：直接下载 Windows 桌面软件（零门槛，推荐）

无需安装 Python，无需安装 FFmpeg，开箱即用：

1. 前往本仓库右侧的 **[Releases 发布页](https://github.com/CHM585/ClipVault/releases/latest)**，下载 **`ClipVault-v1.0.0-Windows-x64.zip`**；
2. 将压缩包**完整解压**到任意文件夹；
3. 双击 **`ClipVault.exe`**，即可自动打开独立的暗黑桌面窗口（程序同时驻留右下角系统托盘，右键可随时重新打开主窗口、打开视频保存目录或彻底退出）。

---

### 方式二：从源码运行（开发者）

1. 确保已安装 Python 3.10+（可选安装 [FFmpeg](https://ffmpeg.org/) 加入系统 PATH 以支持 1080P+ 合并与 MP3 提取）。
2. 克隆本项目后，Windows 用户直接双击运行 **`install_and_start.bat`** 即可自动创建虚拟环境并启动；或手动执行：

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
# 启动 Web 版
uvicorn server:app --host 127.0.0.1 --port 8765
# 或启动桌面客户端（带独立窗口与系统托盘）
python desktop_app.py
```

### 自行打包 Windows EXE

```bash
pip install pyinstaller pillow pystray
python build_exe.py
```

### 方式三：Docker 一键部署（云服务器 / NAS / Zeabur / Railway / Render）

```bash
docker compose up -d --build
```

访问 `http://localhost:8765` 即可使用（若要局域网共享，使用 `http://<你的IP>:8765`）。

> **提示**：由于本项目依赖后端实时运行 `yt-dlp`、`FFmpeg` 和无头浏览器，无法直接运行在 GitHub Pages 等纯静态托管服务上；推荐部署在本地、NAS，或任意支持 Docker 的云平台（如 Railway / Render / Fly.io / 轻量应用服务器）。

---

## 致谢

ClipVault 基于以下优秀的开源项目与字体构建而成，特此致谢：

| 项目 | 作者 / 组织 | 许可 | ClipVault 采用了什么 |
| :--- | :--- | :--- | :--- |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | yt-dlp contributors | Unlicense | 全网主流视频平台与直链元数据解析及媒体下载引擎 |
| [FastAPI](https://github.com/fastapi/fastapi) | Sebastián Ramírez | MIT | 后端异步 REST API、文件流式预览与静态页面托管 |
| [Uvicorn](https://github.com/encode/uvicorn) | Encode | BSD-3-Clause | 轻量高性能 ASGI Web 服务运行时 |
| [Playwright](https://github.com/microsoft/playwright-python) | Microsoft | Apache-2.0 | 驱动无头浏览器实现抖音免 Cookie 无水印原画解析 |
| [HTTPX](https://github.com/encode/httpx) | Encode | BSD-3-Clause | 异步视频封面防盗链代理 |
| [FFmpeg](https://ffmpeg.org/) | FFmpeg team | LGPL / GPL | 高清音视频流无损合并封装（MP4）及 MP3 / M4A 音频提取 |
| [Inter](https://github.com/rsms/inter) / [Noto Sans SC](https://fonts.google.com/noto/specimen/Noto+Sans+SC) / [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono) | Rasmus Andersson / Google / JetBrains | SIL OFL 1.1 | 网页界面英文、中文与等宽参数信息字体 |

ClipVault 是一款独立的第三方开源工具。它与抖音（字节跳动）、Bilibili、YouTube（Google）、TikTok、X、Instagram 或任何其他提及的公司及平台均无关联，亦未获得其认可或赞助。上述公司和平台的名称与标志均归其各自所有者所有。

本项目仅供个人学习、研究与合理备份公开媒体资料使用，请遵守各视频平台服务条款及相关法律法规。

## 许可

MIT — 请参阅 [LICENSE](./LICENSE)。
