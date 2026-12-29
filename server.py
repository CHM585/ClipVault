import asyncio
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urlparse
import urllib.error
import urllib.request

import httpx
import yt_dlp
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from douyin_engine import douyin_service, is_douyin_target

def _resolve_dirs():
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass = Path(getattr(sys, "_MEIPASS", exe_dir))
        res_dir = meipass if (meipass / "static").exists() else exe_dir
        # Prefer portable folder next to ClipVault.exe when writable
        data_dir = exe_dir / "data"
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
            probe = data_dir / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
        except Exception:
            data_dir = Path.home() / ".clipvault"
            data_dir.mkdir(parents=True, exist_ok=True)
        default_dl = Path.home() / "Videos" / "ClipVault"
        return exe_dir, res_dir, data_dir, default_dl
    base = Path(__file__).resolve().parent
    return base, base, base, base / "downloads"


BASE_DIR, RESOURCE_DIR, DATA_DIR, DEFAULT_DOWNLOAD_DIR = _resolve_dirs()
STATIC_DIR = RESOURCE_DIR / "static"
HISTORY_FILE = DATA_DIR / "history.json"
CONFIG_FILE = DATA_DIR / "config.json"

DEFAULT_DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
STATIC_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="ClipVault API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------- Configuration & Persistence ----------

DEFAULT_CONFIG: Dict[str, Any] = {
    "download_dir": str(DEFAULT_DOWNLOAD_DIR),
    "proxy": "",
    "cookies_from_browser": "none",
}

state_lock = threading.Lock()
tasks: Dict[str, Dict[str, Any]] = {}
cancel_flags: Dict[str, threading.Event] = {}


def load_config() -> Dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        try:
            saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception:
            pass
    Path(cfg["download_dir"]).mkdir(parents=True, exist_ok=True)
    return cfg


def save_config(cfg: Dict[str, Any]) -> None:
    CONFIG_FILE.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def load_history() -> List[Dict[str, Any]]:
    if not HISTORY_FILE.exists():
        return []
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
    except Exception:
        pass
    return []


def save_history(items: List[Dict[str, Any]]) -> None:
    HISTORY_FILE.write_text(
        json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def get_ffmpeg_path() -> Optional[str]:
    candidates = [
        BASE_DIR / "bin" / "ffmpeg.exe",
        RESOURCE_DIR / "bin" / "ffmpeg.exe",
        BASE_DIR / "bin" / "ffmpeg",
        RESOURCE_DIR / "bin" / "ffmpeg",
    ]
    for c in candidates:
        if c.exists() and c.is_file():
            return str(c)
    return shutil.which("ffmpeg")


def sanitize_filename(name: str, max_len: int = 120) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip().strip(".")
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        cleaned = "video"
    return cleaned[:max_len]


URL_REGEX = re.compile(r"(https?://[^\s<>\"'\]）】」》，。；！？]+)", re.IGNORECASE)


def extract_url(raw_text: str) -> str:
    text = (raw_text or "").strip()
    if not text:
        return ""
    match = URL_REGEX.search(text)
    if match:
        url = match.group(1).rstrip(".,;:!?)\"'`~")
        return url
    # Pure Douyin aweme ID (15-20 digits)
    if re.fullmatch(r"\d{15,20}", text):
        return f"https://www.douyin.com/video/{text}"
    # Fallback: bare domain like bilibili.com/video/... or youtu.be/...
    bare = text.split()[0]
    if "." in bare and not bare.startswith("http"):
        return "https://" + bare
    return text


def format_bytes(num: Optional[float]) -> str:
    if not num or num <= 0:
        return ""
    units = ["B", "KB", "MB", "GB", "TB"]
    val = float(num)
    for unit in units:
        if val < 1024.0 or unit == units[-1]:
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return ""


def format_duration(seconds: Optional[float]) -> str:
    if not seconds or seconds <= 0:
        return "--:--"
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def build_common_ydl_opts(cfg: Dict[str, Any]) -> Dict[str, Any]:
    opts: Dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 25,
        "retries": 3,
        "fragment_retries": 3,
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            )
        },
    }
    ffmpeg_path = get_ffmpeg_path()
    if ffmpeg_path:
        opts["ffmpeg_location"] = str(Path(ffmpeg_path).parent)
    proxy = (cfg.get("proxy") or "").strip()
    if proxy:
        opts["proxy"] = proxy
    browser = (cfg.get("cookies_from_browser") or "none").strip().lower()
    if browser in {"chrome", "edge", "firefox", "brave", "opera", "chromium"}:
        opts["cookiesfrombrowser"] = (browser,)
    return opts


def estimate_format_size(fmt: Dict[str, Any], duration: Optional[float]) -> Optional[int]:
    size = fmt.get("filesize") or fmt.get("filesize_approx")
    if size:
        return int(size)
    tbr = fmt.get("tbr") or fmt.get("vbr") or fmt.get("abr")
    if tbr and duration and duration > 0:
        return int((float(tbr) * 1000.0 / 8.0) * float(duration))
    return None


def quality_badge(height: int) -> str:
    if height >= 2160:
        return "4K UHD"
    if height >= 1440:
        return "2K QHD"
    if height >= 1080:
        return "1080P FHD"
    if height >= 720:
        return "720P HD"
    if height >= 480:
        return "480P SD"
    return f"{height}P"


def build_quality_options(info: Dict[str, Any], has_ffmpeg: bool) -> Dict[str, List[Dict[str, Any]]]:
    formats = info.get("formats") or []
    duration = info.get("duration")

    best_audio_size = 0
    for f in formats:
        if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none"):
            sz = estimate_format_size(f, duration) or 0
            if sz > best_audio_size:
                best_audio_size = sz

    # Collect best representative stream per height
    by_height: Dict[int, Dict[str, Any]] = {}
    for f in formats:
        height = f.get("height")
        vcodec = f.get("vcodec")
        if not height or vcodec == "none":
            continue
        height = int(height)
        if height < 144:
            continue

        # Without ffmpeg, only muxed formats (with both audio & video) can be cleanly downloaded
        has_audio = f.get("acodec") not in (None, "none")
        if not has_ffmpeg and not has_audio:
            continue

        tbr = float(f.get("tbr") or f.get("vbr") or 0)
        fps = f.get("fps") or 0
        ext = f.get("ext") or "mp4"
        is_mp4_pref = 1 if ext == "mp4" else 0
        score = (is_mp4_pref, float(fps), tbr)

        prev = by_height.get(height)
        if prev is None or score > prev["_score"]:
            vsize = estimate_format_size(f, duration)
            total_est = None
            if vsize:
                total_est = vsize if has_audio else (vsize + best_audio_size)
            by_height[height] = {
                "height": height,
                "fps": int(round(fps)) if fps else None,
                "ext": "mp4" if has_ffmpeg else ext,
                "vcodec": (vcodec or "").split(".")[0],
                "filesize": total_est,
                "filesize_text": format_bytes(total_est) or "自动适配",
                "has_audio": has_audio,
                "_score": score,
            }

    sorted_heights = sorted(by_height.keys(), reverse=True)
    video_options: List[Dict[str, Any]] = []

    # Top "Best Quality" option
    top_height = sorted_heights[0] if sorted_heights else None
    top_item = by_height.get(top_height) if top_height else None
    best_size = top_item["filesize"] if top_item else estimate_format_size(info, duration)
    best_fps = top_item["fps"] if top_item else info.get("fps")
    best_res_label = f"{top_height}p" if top_height else "原画"

    video_options.append(
        {
            "id": "video_best",
            "mode": "video",
            "label": "最佳原画",
            "sublabel": f"{best_res_label}" + (f" · {int(round(best_fps))}fps" if best_fps else ""),
            "badge": quality_badge(top_height) if top_height else "BEST",
            "height": top_height,
            "fps": int(round(best_fps)) if best_fps else None,
            "ext": "mp4",
            "filesize": best_size,
            "filesize_text": format_bytes(best_size) or "最佳码率",
            "format_selector": (
                "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best"
                if has_ffmpeg
                else "best[ext=mp4]/best"
            ),
            "recommended": True,
        }
    )

    # Specific resolution presets
    seen_buckets = set()
    for h in sorted_heights:
        # Group near-identical heights (e.g. 1080 and 1078)
        bucket = next((std for std in (2160, 1440, 1080, 720, 480, 360) if abs(h - std) <= 20), h)
        if bucket in seen_buckets:
            continue
        seen_buckets.add(bucket)
        item = by_height[h]
        fps_str = f" · {item['fps']}fps" if item["fps"] and item["fps"] > 30 else ""
        selector = (
            f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/"
            f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"
            if has_ffmpeg
            else f"best[height<={h}][ext=mp4]/best[height<={h}]/best"
        )
        video_options.append(
            {
                "id": f"video_{h}",
                "mode": "video",
                "label": f"{bucket}p 视频",
                "sublabel": f"MP4{fps_str}",
                "badge": quality_badge(bucket),
                "height": h,
                "fps": item["fps"],
                "ext": "mp4",
                "filesize": item["filesize"],
                "filesize_text": item["filesize_text"],
                "format_selector": selector,
                "recommended": False,
            }
        )
        if len(video_options) >= 6:
            break

    audio_options: List[Dict[str, Any]] = []
    if has_ffmpeg:
        audio_options.append(
            {
                "id": "audio_mp3_320",
                "mode": "audio",
                "label": "高音质 MP3",
                "sublabel": "320 kbps · 通用音频",
                "badge": "MP3 HQ",
                "ext": "mp3",
                "filesize": best_audio_size or None,
                "filesize_text": format_bytes(best_audio_size) or "自动转码",
                "format_selector": "bestaudio/best",
                "audio_codec": "mp3",
                "audio_quality": "320",
                "recommended": True,
            }
        )
        audio_options.append(
            {
                "id": "audio_mp3_192",
                "mode": "audio",
                "label": "标准 MP3",
                "sublabel": "192 kbps · 体积小巧",
                "badge": "MP3",
                "ext": "mp3",
                "filesize": int(best_audio_size * 0.7) if best_audio_size else None,
                "filesize_text": format_bytes(best_audio_size * 0.7) if best_audio_size else "轻量化",
                "format_selector": "bestaudio/best",
                "audio_codec": "mp3",
                "audio_quality": "192",
                "recommended": False,
            }
        )
    audio_options.append(
        {
            "id": "audio_m4a",
            "mode": "audio",
            "label": "原始音轨 M4A",
            "sublabel": "AAC 原生流 · 极速提取",
            "badge": "M4A",
            "ext": "m4a",
            "filesize": best_audio_size or None,
            "filesize_text": format_bytes(best_audio_size) or "原音轨",
            "format_selector": "bestaudio[ext=m4a]/bestaudio/best",
            "audio_codec": "m4a" if has_ffmpeg else None,
            "audio_quality": "0",
            "recommended": not has_ffmpeg,
        }
    )

    return {"video": video_options, "audio": audio_options}


# ---------- Pydantic Schemas ----------


class ParseRequest(BaseModel):
    url: str


class DownloadRequest(BaseModel):
    url: str
    title: Optional[str] = None
    thumbnail: Optional[str] = None
    platform: Optional[str] = None
    duration_text: Optional[str] = None
    mode: str = "video"
    quality_id: str = "video_best"
    quality_label: str = "最佳原画"
    format_selector: Optional[str] = None
    audio_codec: Optional[str] = None
    audio_quality: Optional[str] = None


class SettingsUpdate(BaseModel):
    download_dir: Optional[str] = None
    proxy: Optional[str] = None
    cookies_from_browser: Optional[str] = None


class DownloadCancelled(Exception):
    pass


# ---------- Download Worker ----------


def _run_douyin_download(
    task_id: str,
    req: DownloadRequest,
    download_dir: Path,
    has_ffmpeg: bool,
    cancel_event: threading.Event,
    update_task: Any,
) -> Path:
    unique_suffix = task_id[:6]
    safe_title = sanitize_filename(req.title or "douyin_video")
    update_task(status="downloading", stage_text="正在获取抖音无水印高速流...", progress=2.0)

    def stream_to_file(urls: List[str], headers: Dict[str, str], dest: Path) -> None:
        last_err: Optional[Exception] = None
        for candidate_url in urls:
            try:
                http_req = urllib.request.Request(candidate_url, headers=headers)
                with urllib.request.urlopen(http_req, timeout=40) as resp, open(dest, "wb") as fp:
                    total = int(resp.headers.get("Content-Length") or 0)
                    done = 0
                    start_t = time.time()
                    last_ui = 0.0
                    while True:
                        if cancel_event.is_set():
                            raise DownloadCancelled("用户已取消下载")
                        chunk = resp.read(262144)
                        if not chunk:
                            break
                        fp.write(chunk)
                        done += len(chunk)
                        now = time.time()
                        if now - last_ui >= 0.15 or (total and done >= total):
                            last_ui = now
                            elapsed = max(now - start_t, 0.05)
                            speed = done / elapsed
                            pct = (done / total * 100.0) if total > 0 else 50.0
                            eta = int((total - done) / speed) if (total > done and speed > 0) else None
                            update_task(
                                status="downloading",
                                progress=round(min(pct, 99.0), 1),
                                downloaded_bytes=done,
                                total_bytes=total,
                                downloaded_text=format_bytes(done) or "0 B",
                                total_text=format_bytes(total) or "计算中...",
                                speed=speed,
                                speed_text=f"{format_bytes(speed)}/s" if speed else "连接中...",
                                eta=eta,
                                eta_text=f"{eta}s" if eta is not None else "--",
                                stage_text="正在高速保存抖音无水印原画流...",
                            )
                if dest.exists() and dest.stat().st_size > 0:
                    return
                last_err = RuntimeError("下载到的文件为空")
            except DownloadCancelled:
                dest.unlink(missing_ok=True)
                raise
            except Exception as exc:
                dest.unlink(missing_ok=True)
                last_err = exc
        raise last_err or RuntimeError("抖音视频流下载失败")

    is_audio = req.mode == "audio" and has_ffmpeg and req.audio_codec
    temp_video = download_dir / f"{safe_title} [{unique_suffix}].mp4"

    urls, headers = douyin_service.get_stream_and_headers(
        req.url, req.format_selector, force_refresh=False
    )
    try:
        stream_to_file(urls, headers, temp_video)
    except DownloadCancelled:
        raise
    except Exception:
        # Refresh stream once on expired CDN URL / 403
        update_task(stage_text="正在刷新抖音播放地址并重试...", progress=5.0)
        urls, headers = douyin_service.get_stream_and_headers(
            req.url, req.format_selector, force_refresh=True
        )
        stream_to_file(urls, headers, temp_video)

    if not is_audio:
        return temp_video

    # Extract audio via FFmpeg
    ffmpeg_bin = get_ffmpeg_path()
    ext = (req.audio_codec or "mp3").lower()
    final_audio = download_dir / f"{safe_title} [{unique_suffix}].{ext}"
    update_task(
        status="processing",
        progress=99.4,
        speed_text="",
        eta_text="即将完成",
        stage_text=f"正在使用 FFmpeg 提取 {ext.upper()} 音频...",
    )
    cmd = [ffmpeg_bin, "-y", "-i", str(temp_video), "-vn"]
    if ext == "mp3":
        cmd += ["-c:a", "libmp3lame", "-b:a", f"{req.audio_quality or '320'}k", str(final_audio)]
    else:
        cmd += ["-c:a", "copy", str(final_audio)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    temp_video.unlink(missing_ok=True)
    if proc.returncode != 0 or not final_audio.exists():
        raise RuntimeError("FFmpeg 提取音频失败")
    return final_audio


def run_download_task(task_id: str, req: DownloadRequest, cfg: Dict[str, Any]) -> None:
    cancel_event = cancel_flags[task_id]
    download_dir = Path(cfg["download_dir"])
    download_dir.mkdir(parents=True, exist_ok=True)
    has_ffmpeg = bool(get_ffmpeg_path())

    final_filepath_holder: Dict[str, Optional[str]] = {"path": None}
    unique_suffix = task_id[:6]

    def update_task(**kwargs: Any) -> None:
        with state_lock:
            if task_id in tasks:
                tasks[task_id].update(kwargs)

    # Dedicated watermark-free Douyin download pipeline
    if is_douyin_target(req.url) or (req.format_selector or "").startswith("douyin:"):
        try:
            resolved_file = _run_douyin_download(
                task_id, req, download_dir, has_ffmpeg, cancel_event, update_task
            )
            file_size = resolved_file.stat().st_size
            now_iso = datetime.now().isoformat(timespec="seconds")
            update_task(
                status="completed",
                progress=100.0,
                stage_text="已保存到本地",
                speed_text="",
                eta_text="完成",
                title=req.title or resolved_file.stem,
                filename=resolved_file.name,
                filepath=str(resolved_file),
                filesize=file_size,
                filesize_text=format_bytes(file_size),
                ext=resolved_file.suffix.lstrip(".").lower(),
                completed_at=now_iso,
            )
            with state_lock:
                snapshot = dict(tasks[task_id])
                history = load_history()
                history = [item for item in history if item.get("id") != task_id]
                history.insert(0, snapshot)
                save_history(history[:200])
        except DownloadCancelled as exc:
            update_task(status="cancelled", stage_text=str(exc), speed_text="", eta_text="", error=str(exc))
        except Exception as exc:
            update_task(status="error", stage_text="下载失败", speed_text="", eta_text="", error=str(exc)[:400])
        return

    def progress_hook(d: Dict[str, Any]) -> None:
        if cancel_event.is_set():
            raise DownloadCancelled("用户已取消下载")
        status = d.get("status")
        if status == "downloading":
            downloaded = d.get("downloaded_bytes") or 0
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            pct = (downloaded / total * 100.0) if total > 0 else 0.0
            speed = d.get("speed") or 0
            eta = d.get("eta")
            update_task(
                status="downloading",
                progress=round(min(pct, 99.5), 1),
                downloaded_bytes=downloaded,
                total_bytes=total,
                downloaded_text=format_bytes(downloaded) or "0 B",
                total_text=format_bytes(total) or "计算中...",
                speed=speed,
                speed_text=f"{format_bytes(speed)}/s" if speed else "连接中...",
                eta=eta,
                eta_text=f"{int(eta)}s" if eta is not None else "--",
                stage_text="正在高速下载媒体流...",
            )
        elif status == "finished":
            if d.get("filename"):
                final_filepath_holder["path"] = d["filename"]
            update_task(
                status="processing",
                progress=99.6,
                speed_text="",
                eta_text="即将完成",
                stage_text="正在使用 FFmpeg 封装与优化媒体文件..."
                if has_ffmpeg
                else "正在完成文件保存...",
            )

    def postprocessor_hook(d: Dict[str, Any]) -> None:
        if cancel_event.is_set():
            raise DownloadCancelled("用户已取消下载")
        if d.get("status") == "finished":
            info_dict = d.get("info_dict") or {}
            fp = info_dict.get("filepath") or info_dict.get("_filename")
            if fp:
                final_filepath_holder["path"] = fp

    try:
        update_task(status="downloading", stage_text="正在解析下载地址...", progress=1.0)
        ydl_opts = build_common_ydl_opts(cfg)

        safe_title = sanitize_filename(req.title) if req.title else "%(title).100s"
        outtmpl = str(download_dir / f"{safe_title} [{unique_suffix}].%(ext)s")

        fmt_selector = req.format_selector
        if not fmt_selector:
            if req.mode == "audio":
                fmt_selector = "bestaudio/best"
            else:
                fmt_selector = (
                    "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best"
                    if has_ffmpeg
                    else "best[ext=mp4]/best"
                )

        ydl_opts.update(
            {
                "format": fmt_selector,
                "outtmpl": outtmpl,
                "progress_hooks": [progress_hook],
                "postprocessor_hooks": [postprocessor_hook],
                "restrictfilenames": False,
                "windowsfilenames": True,
                "overwrites": True,
            }
        )

        if req.mode == "audio" and has_ffmpeg and req.audio_codec:
            ydl_opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": req.audio_codec,
                    "preferredquality": req.audio_quality or "320",
                }
            ]
        elif req.mode == "video" and has_ffmpeg:
            ydl_opts["merge_output_format"] = "mp4"

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(req.url, download=True)
            if isinstance(info, dict) and info.get("entries"):
                entries = [e for e in info["entries"] if e]
                info = entries[0] if entries else info

            # Locate resulting file reliably
            candidate_paths: List[Path] = []
            if final_filepath_holder["path"]:
                candidate_paths.append(Path(final_filepath_holder["path"]))
            if isinstance(info, dict):
                for rd in info.get("requested_downloads") or []:
                    if rd.get("filepath"):
                        candidate_paths.append(Path(rd["filepath"]))
                try:
                    prepared = Path(ydl.prepare_filename(info))
                    candidate_paths.append(prepared)
                    if req.mode == "video" and has_ffmpeg:
                        candidate_paths.append(prepared.with_suffix(".mp4"))
                    elif req.mode == "audio" and req.audio_codec:
                        candidate_paths.append(prepared.with_suffix(f".{req.audio_codec}"))
                except Exception:
                    pass

            resolved_file: Optional[Path] = None
            for p in candidate_paths:
                if p.exists() and p.is_file():
                    resolved_file = p
                    break

            # Fallback scan by unique suffix in download_dir
            if resolved_file is None:
                matches = sorted(
                    download_dir.glob(f"*[{unique_suffix}]*"),
                    key=lambda x: x.stat().st_mtime,
                    reverse=True,
                )
                for m in matches:
                    if m.is_file() and not m.name.endswith((".part", ".ytdl", ".temp")):
                        resolved_file = m
                        break

            if resolved_file is None or not resolved_file.exists():
                raise RuntimeError("媒体已下载但未找到输出文件，请检查下载目录权限")

            file_size = resolved_file.stat().st_size
            final_title = req.title or (info.get("title") if isinstance(info, dict) else resolved_file.stem)
            now_iso = datetime.now().isoformat(timespec="seconds")

            completed_payload = {
                "status": "completed",
                "progress": 100.0,
                "stage_text": "已保存到本地",
                "speed_text": "",
                "eta_text": "完成",
                "title": final_title,
                "filename": resolved_file.name,
                "filepath": str(resolved_file),
                "filesize": file_size,
                "filesize_text": format_bytes(file_size),
                "ext": resolved_file.suffix.lstrip(".").lower(),
                "completed_at": now_iso,
            }
            update_task(**completed_payload)

            # Save to persistent history
            with state_lock:
                snapshot = dict(tasks[task_id])
                history = load_history()
                history = [item for item in history if item.get("id") != task_id]
                history.insert(0, snapshot)
                save_history(history[:200])

    except DownloadCancelled as exc:
        update_task(
            status="cancelled",
            stage_text=str(exc),
            speed_text="",
            eta_text="",
            error=str(exc),
        )
    except Exception as exc:
        msg = str(exc)
        # Clean ANSI color codes from yt-dlp error strings
        msg = re.sub(r"\x1b\[[0-9;]*m", "", msg)
        if "ERROR:" in msg:
            msg = msg.split("ERROR:", 1)[-1].strip()
        update_task(
            status="error",
            stage_text="下载失败",
            speed_text="",
            eta_text="",
            error=msg[:400],
        )


# ---------- API Endpoints ----------


@app.get("/api/health")
async def health():
    cfg = load_config()
    ffmpeg_path = get_ffmpeg_path()
    return {
        "status": "ok",
        "yt_dlp_version": yt_dlp.version.__version__,
        "ffmpeg_available": bool(ffmpeg_path),
        "ffmpeg_path": ffmpeg_path,
        "download_dir": cfg["download_dir"],
    }


@app.get("/api/settings")
async def get_settings():
    return load_config()


@app.post("/api/settings")
async def update_settings(body: SettingsUpdate):
    cfg = load_config()
    if body.download_dir is not None and body.download_dir.strip():
        target = Path(body.download_dir.strip())
        try:
            target.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"无法创建或访问目录：{exc}")
        cfg["download_dir"] = str(target)
    if body.proxy is not None:
        cfg["proxy"] = body.proxy.strip()
    if body.cookies_from_browser is not None:
        val = body.cookies_from_browser.strip().lower()
        if val not in {"none", "chrome", "edge", "firefox", "brave", "opera", "chromium"}:
            raise HTTPException(status_code=400, detail="不支持的浏览器选项")
        cfg["cookies_from_browser"] = val
    save_config(cfg)
    return cfg


@app.post("/api/parse")
async def parse_video(body: ParseRequest):
    url = extract_url(body.url)
    if not url:
        raise HTTPException(status_code=400, detail="请输入或粘贴有效的视频链接")

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=400, detail="链接格式不正确，请粘贴包含 http:// 或 https:// 的视频地址")

    cfg = load_config()
    has_ffmpeg = bool(get_ffmpeg_path())

    # Route Douyin links to built-in headless browser watermark-free engine
    if is_douyin_target(url):
        try:
            return await asyncio.to_thread(douyin_service.parse, url, has_ffmpeg)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"抖音解析失败：{str(exc)[:280]}")

    def _extract() -> Dict[str, Any]:
        opts = build_common_ydl_opts(cfg)
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if not isinstance(info, dict):
                raise RuntimeError("未能解析出有效的视频信息")
            if info.get("entries"):
                entries = [e for e in info["entries"] if e]
                if not entries:
                    raise RuntimeError("该链接未包含可下载的视频内容")
                info = entries[0]
            return info

    try:
        info = await asyncio.to_thread(_extract)
    except Exception as exc:
        msg = re.sub(r"\x1b\[[0-9;]*m", "", str(exc))
        if "ERROR:" in msg:
            msg = msg.split("ERROR:", 1)[-1].strip()
        hint = ""
        low = msg.lower()
        if "could not copy" in low and "cookie" in low:
            hint = "（提示：Windows 下正在运行的 Chrome/Edge 会锁定 Cookie 数据库。抖音已内置免 Cookie 无水印引擎，请在右上角「设置」中将读取浏览器 Cookies 改回「不读取」或切换为 Firefox）"
        elif "sign in" in low or "login" in low or "cookies" in low or "403" in low:
            hint = "（提示：该平台可能需要登录态，可点击右上角「设置」开启读取 Firefox Cookies 或配置网络代理后重试）"
        elif "timed out" in low or "unable to download webpage" in low or "connection" in low:
            hint = "（提示：网络连接受阻，如需访问海外平台请在右上角「设置」中填写代理地址）"
        raise HTTPException(status_code=422, detail=f"解析失败：{msg[:260]}{hint}")

    thumbnail = info.get("thumbnail") or ""
    if not thumbnail and info.get("thumbnails"):
        thumbs = [t for t in info["thumbnails"] if t.get("url")]
        if thumbs:
            thumbnail = thumbs[-1]["url"]

    proxied_thumb = f"/api/thumbnail?url={quote(thumbnail, safe='')}" if thumbnail else ""
    duration = info.get("duration")
    qualities = build_quality_options(info, has_ffmpeg)

    extractor = info.get("extractor_key") or info.get("extractor") or parsed.netloc
    platform_map = {
        "Youtube": "YouTube",
        "BiliBili": "Bilibili",
        "BilibiliSpaceVideo": "Bilibili",
        "TikTok": "TikTok",
        "Douyin": "抖音",
        "Twitter": "X / Twitter",
        "Instagram": "Instagram",
        "Vimeo": "Vimeo",
        "Generic": "直链 / 通用网页",
    }
    platform_label = platform_map.get(extractor, extractor)

    return {
        "url": info.get("webpage_url") or url,
        "original_url": url,
        "title": info.get("title") or "未命名视频",
        "uploader": info.get("uploader") or info.get("channel") or info.get("creator") or parsed.netloc,
        "platform": platform_label,
        "duration": duration,
        "duration_text": format_duration(duration),
        "view_count": info.get("view_count"),
        "upload_date": info.get("upload_date"),
        "thumbnail": proxied_thumb,
        "raw_thumbnail": thumbnail,
        "description": (info.get("description") or "")[:240],
        "ffmpeg_available": has_ffmpeg,
        "qualities": qualities,
    }


@app.get("/api/thumbnail")
async def proxy_thumbnail(url: str = Query(...)):
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Invalid thumbnail URL")

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }
    host_low = parsed.netloc.lower()
    if any(k in host_low for k in ("douyin", "byteimg", "pstatp", "snssdk")):
        headers["Referer"] = "https://www.douyin.com/"
    cfg = load_config()
    proxy = (cfg.get("proxy") or "").strip() or None

    try:
        async with httpx.AsyncClient(
            timeout=12.0, follow_redirects=True, proxy=proxy
        ) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code >= 400:
                raise HTTPException(status_code=404, detail="Thumbnail unavailable")
            ctype = resp.headers.get("content-type", "image/jpeg").split(";")[0]
            if not ctype.startswith("image/"):
                ctype = "image/jpeg"
            return Response(
                content=resp.content,
                media_type=ctype,
                headers={"Cache-Control": "public, max-age=3600"},
            )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=404, detail="Thumbnail fetch failed")


@app.post("/api/download")
async def start_download(req: DownloadRequest):
    clean_url = extract_url(req.url)
    if not clean_url:
        raise HTTPException(status_code=400, detail="无效的视频链接")
    req.url = clean_url

    cfg = load_config()
    task_id = uuid.uuid4().hex
    now_iso = datetime.now().isoformat(timespec="seconds")

    task_obj: Dict[str, Any] = {
        "id": task_id,
        "url": req.url,
        "title": req.title or "正在获取标题...",
        "thumbnail": req.thumbnail or "",
        "platform": req.platform or "视频",
        "duration_text": req.duration_text or "--:--",
        "mode": req.mode,
        "quality_id": req.quality_id,
        "quality_label": req.quality_label,
        "status": "queued",
        "progress": 0.0,
        "downloaded_bytes": 0,
        "total_bytes": 0,
        "downloaded_text": "0 B",
        "total_text": "准备中...",
        "speed": 0,
        "speed_text": "",
        "eta": None,
        "eta_text": "--",
        "stage_text": "任务已加入队列...",
        "filename": None,
        "filepath": None,
        "filesize": None,
        "filesize_text": "",
        "ext": "mp3" if req.mode == "audio" else "mp4",
        "error": None,
        "created_at": now_iso,
        "completed_at": None,
    }

    with state_lock:
        tasks[task_id] = task_obj
        cancel_flags[task_id] = threading.Event()

    worker = threading.Thread(
        target=run_download_task, args=(task_id, req, cfg), daemon=True
    )
    worker.start()
    return task_obj


@app.get("/api/tasks")
async def list_tasks():
    with state_lock:
        active = list(tasks.values())
    active.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    return {"tasks": active}


@app.get("/api/tasks/{task_id}")
async def get_task(task_id: str):
    with state_lock:
        t = tasks.get(task_id)
    if t:
        return t
    for item in load_history():
        if item.get("id") == task_id:
            return item
    raise HTTPException(status_code=404, detail="任务不存在")


@app.post("/api/tasks/{task_id}/cancel")
async def cancel_task(task_id: str):
    with state_lock:
        ev = cancel_flags.get(task_id)
        if not ev:
            raise HTTPException(status_code=404, detail="任务不存在")
        ev.set()
        if task_id in tasks and tasks[task_id]["status"] in ("queued", "downloading", "processing"):
            tasks[task_id]["stage_text"] = "正在取消..."
    return {"ok": True}


@app.get("/api/history")
async def get_history():
    items = load_history()
    enriched = []
    for item in items:
        fp = item.get("filepath")
        exists = bool(fp and Path(fp).exists())
        enriched.append({**item, "file_exists": exists})
    return {"items": enriched}


@app.delete("/api/history/{task_id}")
async def delete_history_item(task_id: str, delete_file: bool = Query(default=False)):
    with state_lock:
        history = load_history()
        target = next((h for h in history if h.get("id") == task_id), None)
        history = [h for h in history if h.get("id") != task_id]
        save_history(history)
        if task_id in tasks and tasks[task_id].get("status") in ("completed", "error", "cancelled"):
            tasks.pop(task_id, None)

    if delete_file and target and target.get("filepath"):
        p = Path(target["filepath"])
        try:
            if p.exists() and p.is_file():
                p.unlink()
        except Exception:
            pass
    return {"ok": True}


def find_task_file(task_id: str) -> Path:
    record = None
    with state_lock:
        record = tasks.get(task_id)
    if not record:
        for item in load_history():
            if item.get("id") == task_id:
                record = item
                break
    if not record or not record.get("filepath"):
        raise HTTPException(status_code=404, detail="找不到对应的媒体文件记录")
    path = Path(record["filepath"])
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="本地文件已被移动或删除")
    return path


@app.get("/api/files/{task_id}/download")
async def download_file(task_id: str):
    path = find_task_file(task_id)
    media_type, _ = mimetypes.guess_type(str(path))
    encoded_name = quote(path.name)
    return FileResponse(
        path=path,
        media_type=media_type or "application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename=\"video{path.suffix}\"; filename*=UTF-8''{encoded_name}"
        },
    )


@app.get("/api/files/{task_id}/stream")
async def stream_file(task_id: str):
    path = find_task_file(task_id)
    media_type, _ = mimetypes.guess_type(str(path))
    if not media_type:
        ext = path.suffix.lower()
        media_type = {
            ".mp4": "video/mp4",
            ".webm": "video/webm",
            ".mkv": "video/x-matroska",
            ".mov": "video/quicktime",
            ".mp3": "audio/mpeg",
            ".m4a": "audio/mp4",
        }.get(ext, "application/octet-stream")
    return FileResponse(path=path, media_type=media_type)


@app.post("/api/files/{task_id}/reveal")
async def reveal_file(task_id: str):
    path = find_task_file(task_id)
    if os.name == "nt":
        subprocess.Popen(["explorer", "/select,", str(path)])
    return {"ok": True, "path": str(path)}


@app.post("/api/open-downloads")
async def open_downloads_dir():
    cfg = load_config()
    folder = Path(cfg["download_dir"])
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        subprocess.Popen(["explorer", str(folder)])
    return {"ok": True, "path": str(folder)}


# Static files & SPA entry
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server:app", host="127.0.0.1", port=8765, reload=False)
