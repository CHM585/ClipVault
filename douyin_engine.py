import json
import queue
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

ID_RE = re.compile(r"^\s*(\d{15,20})\s*$")

JS_DETAIL = """
async (id) => {
  const u = '/aweme/v1/web/aweme/detail/?device_platform=webapp&aid=6383'
          + '&channel=channel_pc_web&aweme_id=' + id + '&request_source=600';
  try {
    const r = await fetch(u, {credentials: 'include'});
    return await r.text();
  } catch (e) { return ''; }
}
"""


def is_douyin_target(url: str) -> bool:
    u = (url or "").strip().lower()
    if not u:
        return False
    if ID_RE.match(u):
        return True
    return "douyin.com" in u or "iesdouyin.com" in u


def douyin_id_from(url: str) -> Optional[str]:
    text = (url or "").strip()
    m = ID_RE.match(text)
    if m:
        return m.group(1)
    m = re.search(r"(?:video|note|slides|share/video|share/note)/(\d{15,20})", text)
    if m:
        return m.group(1)
    m = re.search(r"[?&](?:modal_id|aweme_id|item_id|vid)=(\d{15,20})", text)
    if m:
        return m.group(1)
    return None


def _format_bytes(num: Optional[float]) -> str:
    if not num or num <= 0:
        return ""
    units = ["B", "KB", "MB", "GB"]
    val = float(num)
    for unit in units:
        if val < 1024.0 or unit == units[-1]:
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return ""


def _format_duration(seconds: Optional[float]) -> str:
    if not seconds or seconds <= 0:
        return "--:--"
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def _quality_badge(side: int) -> str:
    if side >= 2160:
        return "4K UHD"
    if side >= 1440:
        return "2K QHD"
    if side >= 1080:
        return "1080P 原画"
    if side >= 720:
        return "720P HD"
    if side >= 540:
        return "540P"
    return f"{side}P" if side else "原画"


def extract_video_streams(video: Dict[str, Any]) -> List[Dict[str, Any]]:
    cands: List[Dict[str, Any]] = []
    for br in video.get("bit_rate") or []:
        pa = br.get("play_addr") or {}
        urls = [u for u in (pa.get("url_list") or []) if u]
        if not urls:
            continue
        w = int(pa.get("width") or 0)
        h = int(pa.get("height") or 0)
        side = min(w, h) if (w and h) else (h or w)
        cands.append(
            {
                "url": urls[0],
                "urls": urls,
                "w": w,
                "h": h,
                "side": side,
                "size": int(pa.get("data_size") or 0),
                "bitrate": int(br.get("bit_rate") or 0),
                "fps": int(br.get("FPS") or 0),
                "gear_name": br.get("gear_name") or "",
            }
        )

    if not cands:
        for key in ("play_addr", "play_addr_h264", "play_addr_265"):
            pa = video.get(key) or {}
            urls = [u for u in (pa.get("url_list") or []) if u]
            if urls:
                w = int(pa.get("width") or video.get("width") or 0)
                h = int(pa.get("height") or video.get("height") or 0)
                side = min(w, h) if (w and h) else (h or w)
                cands.append(
                    {
                        "url": urls[0],
                        "urls": urls,
                        "w": w,
                        "h": h,
                        "side": side,
                        "size": int(pa.get("data_size") or 0),
                        "bitrate": 0,
                        "fps": 0,
                        "gear_name": key,
                    }
                )
    return cands


def pick_best_for_limit(cands: List[Dict[str, Any]], max_side: Optional[int]) -> Dict[str, Any]:
    pool = cands
    if max_side:
        filtered = [c for c in cands if c["side"] and c["side"] <= max_side + 20]
        if filtered:
            pool = filtered
    return max(pool, key=lambda c: (c["w"] * c["h"], c["bitrate"], c["size"]))


class DouyinService:
    """
    Dedicated single-thread Playwright worker managing a headless Edge/Chrome
    browser instance to fetch watermark-free Douyin streams without reading
    the user's locked Chrome cookie database.
    """

    IDLE_TIMEOUT = 300.0  # Auto-close browser after 5 minutes of inactivity

    def __init__(self) -> None:
        self._q: "queue.Queue[Tuple[Callable[[], Any], queue.Queue]]" = queue.Queue()
        self._worker_started = False
        self._start_lock = threading.Lock()

        # Owned exclusively by worker thread
        self._pw = None
        self._browser = None
        self._ctx = None
        self._page = None
        self._last_used = 0.0

        # Cache recent stream info so download can reuse without re-querying
        self._cache_lock = threading.Lock()
        self._stream_cache: Dict[str, Dict[str, Any]] = {}

    def _ensure_worker(self) -> None:
        with self._start_lock:
            if not self._worker_started:
                t = threading.Thread(target=self._loop, name="DouyinPlaywrightWorker", daemon=True)
                t.start()
                self._worker_started = True

    def _loop(self) -> None:
        while True:
            try:
                fn, res_q = self._q.get(timeout=15.0)
            except queue.Empty:
                if self._browser and (time.time() - self._last_used > self.IDLE_TIMEOUT):
                    self._close_browser()
                continue

            try:
                val = fn()
                self._last_used = time.time()
                res_q.put((True, val))
            except Exception as exc:
                res_q.put((False, exc))

    def _call(self, fn: Callable[[], Any], timeout: float = 95.0) -> Any:
        self._ensure_worker()
        res_q: "queue.Queue[Tuple[bool, Any]]" = queue.Queue(maxsize=1)
        self._q.put((fn, res_q))
        try:
            ok, payload = res_q.get(timeout=timeout)
        except queue.Empty:
            raise RuntimeError("抖音解析超时，请稍后重试")
        if ok:
            return payload
        raise payload

    def _start_browser(self) -> None:
        if self._page:
            try:
                if not self._page.is_closed():
                    return
            except Exception:
                pass
            self._close_browser()

        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:
            raise RuntimeError(f"缺少 Playwright 依赖：{exc}")

        self._pw = sync_playwright().start()
        last_err = None
        for channel in ("msedge", "chrome", None):
            try:
                kwargs: Dict[str, Any] = {
                    "headless": True,
                    "args": [
                        "--disable-blink-features=AutomationControlled",
                        "--mute-audio",
                        "--no-first-run",
                        "--no-default-browser-check",
                    ],
                }
                if channel:
                    kwargs["channel"] = channel
                self._browser = self._pw.chromium.launch(**kwargs)
                break
            except Exception as exc:
                last_err = exc

        if not self._browser:
            self._close_browser()
            raise RuntimeError(f"无法启动无头 Edge/Chrome 浏览器：{last_err}")

        self._ctx = self._browser.new_context(
            locale="zh-CN",
            user_agent=UA,
            viewport={"width": 1400, "height": 900},
            timezone_id="Asia/Shanghai",
        )
        self._page = self._ctx.new_page()
        self._open_home()

    def _open_home(self) -> None:
        self._page.goto("https://www.douyin.com/", wait_until="load", timeout=60000)
        self._page.wait_for_timeout(3200)

    def _close_browser(self) -> None:
        for attr in ("_browser", "_pw"):
            obj = getattr(self, attr, None)
            if not obj:
                continue
            try:
                if attr == "_browser":
                    obj.close()
                else:
                    obj.stop()
            except Exception:
                pass
        self._browser = None
        self._pw = None
        self._ctx = None
        self._page = None

    def _get_cookies_internal(self) -> Dict[str, str]:
        if not self._ctx:
            return {}
        try:
            return {
                c["name"]: c["value"]
                for c in self._ctx.cookies()
                if "douyin" in (c.get("domain") or "")
            }
        except Exception:
            return {}

    def _resolve_id_internal(self, url: str) -> Tuple[str, str]:
        aid = douyin_id_from(url)
        if aid:
            return aid, f"https://www.douyin.com/video/{aid}"

        self._start_browser()
        self._page.goto(url, wait_until="load", timeout=45000)
        self._page.wait_for_timeout(2400)
        final_url = self._page.url
        aid = douyin_id_from(final_url)
        if aid:
            return aid, final_url

        try:
            html = self._page.content()
        except Exception:
            html = ""
        m = re.search(r"(?:video|note|slides)/(\d{15,20})", html)
        if m:
            return m.group(1), final_url
        raise RuntimeError("未能从该抖音短链中解析出作品 ID，请检查链接是否有效")

    def _fetch_detail_internal(self, aweme_id: str) -> Dict[str, Any]:
        self._start_browser()
        # Ensure we are on www.douyin.com origin for relative fetch
        try:
            if "www.douyin.com" not in (self._page.url or ""):
                self._open_home()
        except Exception:
            self._open_home()

        last_msg = ""
        for _ in range(3):
            raw = ""
            try:
                raw = self._page.evaluate(JS_DETAIL, aweme_id) or ""
            except Exception as exc:
                last_msg = str(exc)

            if raw.strip():
                try:
                    data = json.loads(raw)
                except Exception:
                    last_msg = "接口返回格式异常"
                    data = {}
                ad = data.get("aweme_detail")
                if ad:
                    return ad
                fd = data.get("filter_detail") or {}
                if fd.get("detail_msg"):
                    raise RuntimeError(f"抖音作品不可访问：{fd['detail_msg']}")
                sc = data.get("status_code")
                if sc not in (None, 0):
                    last_msg = f"接口状态码 {sc}"

            time.sleep(2.0)
            try:
                self._open_home()
            except Exception:
                self._close_browser()
                self._start_browser()

        raise RuntimeError(f"抖音作品详情获取失败（可能触发临时风控），请稍后再试。{last_msg}")

    def parse(self, url: str, has_ffmpeg: bool) -> Dict[str, Any]:
        def _job() -> Tuple[str, str, Dict[str, Any], Dict[str, str]]:
            aid, final_url = self._resolve_id_internal(url)
            detail = self._fetch_detail_internal(aid)
            cookies = self._get_cookies_internal()
            return aid, final_url, detail, cookies

        aid, final_url, detail, cookies = self._call(_job)

        desc = (detail.get("desc") or "").strip()
        author = ((detail.get("author") or {}).get("nickname") or "抖音作者").strip()
        title = desc if desc else f"{author} 的抖音作品 ({aid})"
        stats = detail.get("statistics") or {}
        view_count = stats.get("play_count") or stats.get("digg_count")

        images = detail.get("images") or []
        if images and not (detail.get("video") or {}).get("bit_rate"):
            raise RuntimeError("该链接为抖音图文作品，目前网页版主要支持视频保存（暂不支持纯图集）")

        video = detail.get("video") or {}
        duration_ms = video.get("duration") or detail.get("duration") or 0
        duration = float(duration_ms) / 1000.0 if duration_ms else None

        cover_urls = (video.get("cover") or {}).get("url_list") or (video.get("origin_cover") or {}).get("url_list") or []
        raw_thumb = cover_urls[-1] if cover_urls else ""
        proxied_thumb = f"/api/thumbnail?url={quote(raw_thumb, safe='')}" if raw_thumb else ""

        cands = extract_video_streams(video)
        if not cands:
            raise RuntimeError("未找到可用的抖音无水印播放流（作品可能为私密或已删除）")

        # Group best candidate per resolution bucket
        best_cand = pick_best_for_limit(cands, None)
        by_side: Dict[int, Dict[str, Any]] = {}
        for c in cands:
            side = c["side"] or 0
            bucket = next((std for std in (2160, 1440, 1080, 720, 540, 480, 360) if abs(side - std) <= 24), side)
            prev = by_side.get(bucket)
            if prev is None or (c["bitrate"], c["size"]) > (prev["bitrate"], prev["size"]):
                by_side[bucket] = c

        sorted_buckets = sorted([b for b in by_side.keys() if b > 0], reverse=True)

        # Store cached streams for fast download
        cache_entry = {
            "aweme_id": aid,
            "cookies": cookies,
            "best": best_cand,
            "by_side": by_side,
            "updated_at": time.time(),
        }
        with self._cache_lock:
            self._stream_cache[aid] = cache_entry

        video_options: List[Dict[str, Any]] = [
            {
                "id": "douyin_best",
                "mode": "video",
                "label": "无水印原画",
                "sublabel": f"{best_cand['side']}p · 抖音原始流" if best_cand["side"] else "抖音无水印原始流",
                "badge": _quality_badge(best_cand["side"]),
                "height": best_cand["side"],
                "fps": best_cand["fps"] or None,
                "ext": "mp4",
                "filesize": best_cand["size"] or None,
                "filesize_text": _format_bytes(best_cand["size"]) or "原画无水印",
                "format_selector": f"douyin:{aid}:best",
                "recommended": True,
            }
        ]

        for b in sorted_buckets:
            c = by_side[b]
            fps_txt = f" · {c['fps']}fps" if c["fps"] and c["fps"] > 30 else ""
            video_options.append(
                {
                    "id": f"douyin_{b}",
                    "mode": "video",
                    "label": f"{b}p 无水印",
                    "sublabel": f"MP4{fps_txt}",
                    "badge": _quality_badge(b),
                    "height": b,
                    "fps": c["fps"] or None,
                    "ext": "mp4",
                    "filesize": c["size"] or None,
                    "filesize_text": _format_bytes(c["size"]) or "无水印流",
                    "format_selector": f"douyin:{aid}:{b}",
                    "recommended": False,
                }
            )
            if len(video_options) >= 5:
                break

        audio_options: List[Dict[str, Any]] = []
        if has_ffmpeg:
            audio_options.append(
                {
                    "id": "audio_mp3_320",
                    "mode": "audio",
                    "label": "高音质 MP3",
                    "sublabel": "320 kbps · FFmpeg 提取",
                    "badge": "MP3 HQ",
                    "ext": "mp3",
                    "filesize": None,
                    "filesize_text": "自动转码",
                    "format_selector": f"douyin:{aid}:best",
                    "audio_codec": "mp3",
                    "audio_quality": "320",
                    "recommended": True,
                }
            )
            audio_options.append(
                {
                    "id": "audio_m4a",
                    "mode": "audio",
                    "label": "原声 M4A",
                    "sublabel": "AAC 音轨 · 极速提取",
                    "badge": "M4A",
                    "ext": "m4a",
                    "filesize": None,
                    "filesize_text": "原音轨",
                    "format_selector": f"douyin:{aid}:best",
                    "audio_codec": "m4a",
                    "audio_quality": "0",
                    "recommended": False,
                }
            )

        return {
            "url": f"https://www.douyin.com/video/{aid}",
            "original_url": final_url,
            "title": title,
            "uploader": author,
            "platform": "抖音（无水印）",
            "duration": duration,
            "duration_text": _format_duration(duration),
            "view_count": view_count,
            "upload_date": None,
            "thumbnail": proxied_thumb,
            "raw_thumbnail": raw_thumb,
            "description": desc[:240],
            "ffmpeg_available": has_ffmpeg,
            "qualities": {"video": video_options, "audio": audio_options},
        }

    def get_stream_and_headers(
        self, url: str, format_selector: Optional[str] = None, force_refresh: bool = False
    ) -> Tuple[List[str], Dict[str, str]]:
        aid = None
        target_side: Optional[int] = None

        if format_selector and format_selector.startswith("douyin:"):
            parts = format_selector.split(":")
            if len(parts) >= 3:
                aid = parts[1]
                if parts[2].isdigit():
                    target_side = int(parts[2])

        if not aid:
            aid = douyin_id_from(url)

        cached = None
        if aid and not force_refresh:
            with self._cache_lock:
                entry = self._stream_cache.get(aid)
                if entry and (time.time() - entry["updated_at"] < 600):
                    cached = entry

        if cached is None:
            def _refresh_job() -> Tuple[str, Dict[str, Any], Dict[str, str]]:
                resolved_aid = aid
                if not resolved_aid:
                    resolved_aid, _ = self._resolve_id_internal(url)
                detail = self._fetch_detail_internal(resolved_aid)
                cookies = self._get_cookies_internal()
                return resolved_aid, detail, cookies

            aid, detail, cookies = self._call(_refresh_job)
            video = detail.get("video") or {}
            cands = extract_video_streams(video)
            if not cands:
                raise RuntimeError("未能获取到可用的抖音视频下载地址")
            best_cand = pick_best_for_limit(cands, None)
            by_side: Dict[int, Dict[str, Any]] = {}
            for c in cands:
                side = c["side"] or 0
                bucket = next((std for std in (2160, 1440, 1080, 720, 540, 480, 360) if abs(side - std) <= 24), side)
                prev = by_side.get(bucket)
                if prev is None or (c["bitrate"], c["size"]) > (prev["bitrate"], prev["size"]):
                    by_side[bucket] = c
            cached = {
                "aweme_id": aid,
                "cookies": cookies,
                "best": best_cand,
                "by_side": by_side,
                "updated_at": time.time(),
            }
            with self._cache_lock:
                self._stream_cache[aid] = cached

        chosen = cached["by_side"].get(target_side) if target_side else cached["best"]
        if not chosen:
            chosen = cached["best"]

        headers = {
            "User-Agent": UA,
            "Referer": "https://www.douyin.com/",
            "Accept": "*/*",
        }
        cookies = cached.get("cookies") or {}
        if cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())

        return chosen.get("urls") or [chosen["url"]], headers


douyin_service = DouyinService()
