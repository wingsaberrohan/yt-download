"""
yt-dlp download engine: audio (multiple formats) or MP4 video at selected quality.
Supports per-track progress, success/failure tracking, retry, parallel downloads,
and cancellation.
"""
import os
import threading
import time
from io import StringIO
from pathlib import Path
from urllib.parse import urlsplit
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from queue import Queue
from typing import List, Optional


MP4_QUALITIES = [
    ("Best available", "bestvideo+bestaudio/best"),
    ("4K (2160p)", "bestvideo[height<=2160]+bestaudio/best[height<=2160]"),
    ("1080p", "bestvideo[height<=1080]+bestaudio/best[height<=1080]"),
    ("720p", "bestvideo[height<=720]+bestaudio/best[height<=720]"),
    ("480p", "bestvideo[height<=480]+bestaudio/best[height<=480]"),
    ("360p", "bestvideo[height<=360]+bestaudio/best[height<=360]"),
]

AUDIO_FORMATS = [
    ("MP3 - 320 kbps", "mp3", "320"),
    ("MP3 - 192 kbps", "mp3", "192"),
    ("AAC - 256 kbps", "aac", "256"),
    ("FLAC (lossless)", "flac", "0"),
    ("WAV (lossless)", "wav", "0"),
    ("OGG - 256 kbps", "vorbis", "256"),
    ("Original audio", "original", ""),
]

FORMAT_AUDIO = "audio"
FORMAT_MP3 = "mp3"
FORMAT_MP4 = "mp4"


@dataclass
class TrackInfo:
    url: str
    title: str = ""
    index: int = 0
    status: str = "pending"
    error: str = ""
    needs_resolution: bool = False


@dataclass
class PlaylistResult:
    playlist_title: str = ""
    total: int = 0
    tracks: List[TrackInfo] = field(default_factory=list)
    scanning: bool = False

    @property
    def done_count(self):
        return sum(1 for t in self.tracks if t.status == "done")

    @property
    def failed_count(self):
        return sum(1 for t in self.tracks if t.status == "failed")

    @property
    def failed_tracks(self):
        return [t for t in self.tracks if t.status == "failed"]


MSG_PLAYLIST_INFO = "playlist_info"
MSG_TRACK_START = "track_start"
MSG_TRACK_PROGRESS = "track_progress"
MSG_TRACK_PERCENT = "track_percent"
MSG_TRACK_PHASE = "track_phase"
MSG_TRACK_DONE = "track_done"
MSG_TRACK_FAILED = "track_failed"
MSG_LOG = "log"
MSG_FINISHED = "finished"


class _DownloadCancelled(Exception):
    pass


# On 403, retry with different client/UA to work around YouTube blocking
MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 10; SM-G975F) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/91.0.4472.120 Mobile Safari/537.36"
)
FALLBACK_STRATEGIES = [
    {},
    {"extractor_args": {"youtube": {"player_client": ["web_embedded"]}}},
    {"extractor_args": {"youtube": {"player_client": ["ios"]}}},
    {"http_headers": {"User-Agent": MOBILE_UA}},
]


def _is_403_or_forbidden(exc: Exception) -> bool:
    s = str(exc).lower()
    if "403" in s or "forbidden" in s:
        return True
    if hasattr(exc, "code") and getattr(exc, "code") == 403:
        return True
    return False


def get_quality_format_string(quality_name: str) -> str:
    for name, fmt in MP4_QUALITIES:
        if name == quality_name:
            return fmt
    return MP4_QUALITIES[0][1]


def get_audio_format(audio_format_name: str) -> tuple:
    """Return (codec, quality) for the given audio format label."""
    for name, codec, quality in AUDIO_FORMATS:
        if name == audio_format_name:
            return codec, quality
    return AUDIO_FORMATS[0][1], AUDIO_FORMATS[0][2]


def _build_ydl_opts(
    format_type: str,
    quality_name: str,
    output_dir: str,
    audio_format_name: str = "",
    logger=None,
    progress_hooks=None,
    write_subs: bool = False,
    sub_langs: Optional[List[str]] = None,
    remove_sponsors: bool = False,
    cookiefile: Optional[str] = None,
    workers: int = 1,
    batch: bool = False,
) -> dict:
    # Distinct videos can share a title. Never let parallel jobs share a .part file.
    name = "%(title)s [%(id)s].%(ext)s" if batch else "%(title)s.%(ext)s"
    out_tmpl = os.path.join(output_dir.replace("%", "%%"), name)

    if format_type == FORMAT_AUDIO and get_audio_format(audio_format_name)[0] == "original":
        opts = {"format": "bestaudio", "outtmpl": out_tmpl}
    elif format_type == FORMAT_AUDIO:
        codec, quality = get_audio_format(audio_format_name)
        opts = {
            "format": "bestaudio/best",
            "outtmpl": out_tmpl,
            "extract_audio": True,
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": codec,
                "preferredquality": quality,
            }],
            "merge_output_format": None,
        }
    elif format_type == FORMAT_MP3:
        opts = {
            "format": "bestaudio/best",
            "outtmpl": out_tmpl,
            "extract_audio": True,
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "320",
            }],
            "merge_output_format": None,
        }
    else:
        fmt = get_quality_format_string(quality_name)
        opts = {
            "format": fmt,
            "outtmpl": out_tmpl,
            "merge_output_format": "mp4",
        }

    if logger:
        opts["logger"] = logger
    if progress_hooks:
        opts["progress_hooks"] = progress_hooks
    if write_subs and sub_langs:
        opts["writesubtitles"] = True
        opts["writeautomaticsub"] = True
        opts["subtitleslangs"] = list(sub_langs)
        opts["subtitlesformat"] = "srt"
    if remove_sponsors:
        cats = ["sponsor", "selfpromo", "interaction"]
        existing_pp = opts.get("postprocessors") or []
        opts["postprocessors"] = existing_pp + [
            {"key": "SponsorBlock", "categories": cats, "when": "after_filter"},
            {"key": "ModifyChapters", "remove_sponsor_segments": cats},
        ]
    opts.update(_network_options(cookiefile))
    opts.update(
        noplaylist=True, quiet=True, noprogress=True, progress_delta=0.125,
        buffersize=64 * 1024, http_chunk_size=10 * 1024 * 1024,
        # Share a budget of 32 native DASH/HLS fragment requests across files.
        concurrent_fragment_downloads=min(8, 32 // workers),
    )
    return opts


def _network_options(cookiefile):
    options = {"js_runtimes": {"deno": {}, "node": {}}}
    if cookiefile:
        # yt-dlp writes its jar on close. Keep separate in-memory copies per job.
        options["cookiefile"] = StringIO(Path(cookiefile).read_text(encoding="utf-8-sig"))
    return options


def _merge_opts(base: dict, strategy: dict) -> dict:
    """Return a new dict: base updated with strategy (shallow merge for top-level keys)."""
    out = dict(base)
    for k, v in strategy.items():
        if k == "extractor_args" and k in out:
            out[k] = {**out[k], **v} if isinstance(out[k], dict) else dict(v)
        elif k == "http_headers" and k in out:
            out[k] = {**out[k], **v} if isinstance(out[k], dict) else dict(v)
        else:
            out[k] = v
    return out


def _domain(url, *domains):
    host = (urlsplit(url).hostname or "").rstrip(".")
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def _check_source(url):
    if _domain(url, "spotify.com", "spotify.link", "spoti.fi"):
        raise ValueError("Spotify does not offer direct playlist downloads here. Use a YouTube Music link.")
    if _domain(url, "gaana.com"):
        raise ValueError("Gaana playlists are unsupported. Use a YouTube Music or JioSaavn link.")


def _entries(ydl, info, visited, cancel):
    """Flatten lazy channel tabs and playlist redirects into individual media links."""
    if not info or cancel.is_set():
        return
    if info.get("entries") is not None:
        for entry in info["entries"]:
            if cancel.is_set():
                return
            yield from _entries(ydl, entry, visited, cancel)
        return

    if info.get("ie_key") in ("YoutubeTab", "YoutubePlaylist"):
        url = info["url"]
        if url not in visited:
            visited.add(url)
            nested = ydl.extract_info(url, download=False, process=False)
            yield from _entries(ydl, nested, visited, cancel)
        return

    # For transparent entries (e.g. JioSaavn), keep the shareable song URL in history.
    link = info.get("webpage_url") or info.get("url")
    if info.get("ie_key") == "Youtube" and info.get("url"):
        link = info["url"]
    if link:
        yield TrackInfo(link, info.get("title") or link)


def _scan_source(url, cookiefile, cancel, emit):
    """Send entries to the workers while yt-dlp is still paging through the source."""
    import yt_dlp

    _check_source(url)
    opts = dict(_network_options(cookiefile), extract_flat="in_playlist",
                quiet=True, no_warnings=True, skip_download=True)
    # process=False exposes lazy entry generators instead of materializing every page.
    # Other extractors may need yt-dlp to resolve redirects before we see a playlist.
    raw = _domain(url, "youtube.com", "youtu.be", "jiosaavn.com", "saavn.com")
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False, process=not raw)
        if not info:
            return ""
        for track in _entries(ydl, info, {url}, cancel):
            emit(track)
        return info.get("title") or url


def extract_playlist_info(url: str, cookiefile=None) -> PlaylistResult:
    """Collect metadata for callers that need the entire playlist at once."""
    tracks = []

    def collect(track):
        track.index = len(tracks) + 1
        tracks.append(track)

    title = _scan_source(url, cookiefile, threading.Event(), collect)
    return PlaylistResult(title, len(tracks), tracks)


def get_video_preview(url: str, cookiefile=None) -> Optional[dict]:
    """Limit playlist previews to a single video, even on long playlists."""
    import yt_dlp

    _check_source(url)
    opts = dict(_network_options(cookiefile), playlistend=1, quiet=True,
                no_warnings=True, skip_download=True, socket_timeout=10)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        while info and info.get("entries") is not None:
            info = next((item for item in info["entries"] if item), None)
        if info:
            return {"title": info.get("title") or url, "thumbnail": info.get("thumbnail")}
    return None


DEFAULT_WORKERS = 8
MAX_WORKERS = 16
FFMPEG_CHECK_INTERVAL_SECONDS = 7 * 24 * 60 * 60


def _download_single_track(track, output_dir, format_type, quality_name, message_queue,
                           cancel_event, workers, batch, **options):
    import yt_dlp

    class QuietLogger:
        def debug(self, msg): pass
        def info(self, msg): pass
        def warning(self, msg): pass
        def error(self, msg): pass

    track.status = "downloading"
    message_queue.put((MSG_TRACK_START, track))
    next_update = 0.0

    def check_cancel():
        if cancel_event.is_set():
            raise _DownloadCancelled("Cancelled")

    def progress_hook(data):
        nonlocal next_update
        check_cancel()
        status = data.get("status")
        if status == "downloading":
            now = time.monotonic()
            if now < next_update:
                return
            next_update = now + 0.125
            track.title = data.get("info_dict", {}).get("title") or track.title
            downloaded = data.get("downloaded_bytes") or 0
            total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
            pct = min(downloaded / total, 1.0) if total else 0
            message_queue.put((MSG_TRACK_PERCENT, (
                track.index, pct, data.get("speed") or 0, downloaded, total,
            )))
        elif status == "finished":
            next_update = 0.0
            message_queue.put((MSG_TRACK_PHASE, (track.index, "Processing")))

    def postprocessor_hook(data):
        if data.get("status") == "started":
            check_cancel()
            action = {"ExtractAudio": "Converting", "Merger": "Merging",
                      "ModifyChapters": "Editing"}.get(data.get("postprocessor"))
            if action:
                message_queue.put((MSG_TRACK_PHASE, (track.index, action)))

    for strategy in FALLBACK_STRATEGIES:
        try:
            check_cancel()
            if format_type == FORMAT_MP4 and _domain(track.url, "jiosaavn.com", "saavn.com"):
                raise ValueError("Select Audio for JioSaavn songs.")
            opts = _build_ydl_opts(
                format_type, quality_name, output_dir,
                logger=QuietLogger(), progress_hooks=[progress_hook],
                workers=workers, batch=batch, **options,
            )
            opts["postprocessor_hooks"] = [postprocessor_hook]
            with yt_dlp.YoutubeDL(_merge_opts(opts, strategy)) as ydl:
                info = ydl.extract_info(track.url, download=True)
                if not info:
                    raise RuntimeError("No media found")
                track.title = info.get("title") or track.title
            track.status = "done"
            message_queue.put((MSG_TRACK_DONE, track))
            return
        except Exception as exc:
            if not cancel_event.is_set() and _is_403_or_forbidden(exc) and strategy != FALLBACK_STRATEGIES[-1]:
                continue
            track.status = "failed"
            track.error = "Cancelled" if cancel_event.is_set() else str(exc)
            message_queue.put((MSG_TRACK_FAILED, track))
            return


def _schedule(result, inputs, messages, cancel, limit, output_dir, format_type, quality_name, options):
    from yt_dlp.extractor.youtube import YoutubeIE

    def key(track):
        if YoutubeIE.suitable(track.url):
            return YoutubeIE.get_temp_id(track.url) or track.url
        return track.url

    jobs = Queue()
    lock = threading.Lock()
    seen = set()
    single = len(inputs) == 1 and YoutubeIE.suitable(inputs[0].url)
    workers = 1 if single else limit

    def enqueue(track, batch):
        if cancel.is_set() and track.status == "pending":
            track.status, track.error = "failed", "Cancelled"
        identity = key(track)
        with lock:
            if identity in seen:
                return
            seen.add(identity)
            result.tracks.append(track)
            result.total += 1
            track.index = result.total
            if result.total == 1:
                messages.put((MSG_PLAYLIST_INFO, result))
            if track.status == "failed":
                messages.put((MSG_TRACK_FAILED, track))
            elif track.status == "pending":
                jobs.put((track, batch))

    def resolve(source):
        found = False

        def emit(track):
            nonlocal found
            found = True
            enqueue(track, True)

        try:
            if cancel.is_set():
                raise _DownloadCancelled("Cancelled")
            title = _scan_source(source.url, options["cookiefile"], cancel, emit)
            if cancel.is_set():
                raise _DownloadCancelled("Cancelled")
            if not found:
                raise ValueError("No downloadable items found")
            if len(inputs) == 1:
                result.playlist_title = title
            messages.put((MSG_LOG, f"Read {title}"))
        except Exception as exc:
            # Retain a failed source for retry, including a partially scanned channel.
            source.status = "failed"
            source.error = "Cancelled" if cancel.is_set() else str(exc)
            enqueue(source, True)

    def worker():
        while True:
            job = jobs.get()
            if job is None:
                return
            track, batch = job
            if cancel.is_set():
                track.status, track.error = "failed", "Cancelled"
                continue
            _download_single_track(track, output_dir, format_type, quality_name,
                                   messages, cancel, workers, batch, **options)

    sources = []
    for track in inputs:
        if track.needs_resolution and not YoutubeIE.suitable(track.url):
            sources.append(track)
        else:
            track.needs_resolution = False
            enqueue(track, len(inputs) > 1)

    # Scans never take download slots. Queued jobs are lightweight references, not
    # futures, and we never create a pool per channel, playlist or queued link.
    messages.put((MSG_LOG, f"Downloading up to {workers} files at once"))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(worker) for _ in range(workers)]
        try:
            if sources:
                with ThreadPoolExecutor(max_workers=min(3, limit, len(sources))) as scans:
                    for _ in scans.map(resolve, sources):
                        pass
        finally:
            result.scanning = False
            for _ in range(workers):
                jobs.put(None)
        for future in futures:
            future.result()


def _run_batch(result, output_dir, format_type, quality_name, max_workers,
               cancel_event, **options):
    messages = Queue()
    cancel = cancel_event or threading.Event()
    limit = max(1, min(max_workers, MAX_WORKERS))
    inputs = result.tracks
    result.tracks = []
    result.total = 0
    result.scanning = True

    def run():
        try:
            os.makedirs(output_dir, exist_ok=True)
            _schedule(result, inputs, messages, cancel, limit, output_dir,
                      format_type, quality_name, options)
        except Exception as exc:
            messages.put((MSG_LOG, f"Download failed: {exc}"))
            if not result.tracks:
                result.tracks = inputs
                result.total = len(inputs)
            for track in result.tracks:
                if track.status in ("pending", "downloading"):
                    track.status, track.error = "failed", str(exc)
        finally:
            result.scanning = False
            messages.put((MSG_FINISHED, result))

    threading.Thread(target=run, daemon=True).start()
    return messages, cancel


def start_download(
    url: str | List[str],
    output_dir: str,
    format_type: str,
    quality_name: str,
    max_workers: int = DEFAULT_WORKERS,
    cancel_event: threading.Event = None,
    audio_format_name: str = "",
    write_subs: bool = False,
    sub_langs: Optional[List[str]] = None,
    remove_sponsors: bool = False,
    cookiefile: Optional[str] = None,
) -> tuple:
    """Run one URL or a mixed queue of links and playlists under a single limit."""
    urls = [url] if isinstance(url, str) else url
    tracks = [TrackInfo(link, link, i, needs_resolution=True)
              for i, link in enumerate(dict.fromkeys(urls), 1)]
    result = PlaylistResult("Queue", len(tracks), tracks)
    return _run_batch(result, output_dir, format_type, quality_name, max_workers, cancel_event,
                      audio_format_name=audio_format_name, write_subs=write_subs, sub_langs=sub_langs,
                      remove_sponsors=remove_sponsors, cookiefile=cookiefile)

def retry_failed(
    playlist_result: PlaylistResult,
    output_dir: str,
    format_type: str,
    quality_name: str,
    max_workers: int = DEFAULT_WORKERS,
    cancel_event: threading.Event = None,
    audio_format_name: str = "",
    write_subs: bool = False,
    sub_langs: Optional[List[str]] = None,
    remove_sponsors: bool = False,
    cookiefile: Optional[str] = None,
) -> tuple:
    """Retry failed files, including links whose playlist lookup failed."""
    for track in playlist_result.failed_tracks:
        track.status, track.error = "pending", ""
    return _run_batch(playlist_result, output_dir, format_type, quality_name, max_workers,
                      cancel_event, audio_format_name=audio_format_name, write_subs=write_subs,
                      sub_langs=sub_langs, remove_sponsors=remove_sponsors, cookiefile=cookiefile)


def check_ffmpeg() -> bool:
    import shutil
    return shutil.which("ffmpeg") is not None


def get_ffmpeg_status() -> dict:
    import shutil
    import subprocess

    path = shutil.which("ffmpeg")
    status = {
        "ready": bool(path),
        "path": path or "",
        "version": "",
        "error": "",
    }
    if not path:
        status["error"] = "FFmpeg was not found on PATH"
        return status

    try:
        proc = subprocess.run(
            [path, "-version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        first_line = (proc.stdout or proc.stderr or "").splitlines()
        if first_line:
            status["version"] = first_line[0].strip()
        status["ready"] = proc.returncode == 0
        if proc.returncode != 0:
            status["error"] = (proc.stderr or "FFmpeg version check failed").strip()
    except Exception as exc:
        status["ready"] = False
        status["error"] = str(exc)
    return status


def setup_local_ffmpeg(project_root: str) -> bool:
    import sys
    import glob
    import shutil as _shutil

    ffmpeg_name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"

    search_dirs = [
        os.path.join(project_root, "ffmpeg", "bin"),
        os.path.join(project_root, "ffmpeg"),
        os.path.join(project_root, "imageio_ffmpeg_bin"),
    ]

    for d in search_dirs:
        if not os.path.isdir(d):
            continue
        candidate = os.path.join(d, ffmpeg_name)
        if os.path.isfile(candidate):
            path = os.environ.get("PATH", "")
            os.environ["PATH"] = d + os.pathsep + path
            return True
        hits = glob.glob(os.path.join(d, "ffmpeg*"))
        for h in hits:
            if os.path.isfile(h) and os.access(h, os.X_OK):
                target = os.path.join(d, ffmpeg_name)
                if not os.path.isfile(target):
                    try:
                        _shutil.copy2(h, target)
                    except Exception:
                        pass
                path = os.environ.get("PATH", "")
                os.environ["PATH"] = d + os.pathsep + path
                return True

    return False


def setup_imageio_ffmpeg(writable_root: str | None = None) -> bool:
    try:
        import shutil
        import sys

        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            ffmpeg_name = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
            bin_dir = os.path.dirname(exe)
            target = os.path.join(bin_dir, ffmpeg_name)

            if writable_root:
                local_bin = os.path.join(writable_root, "imageio_ffmpeg_bin")
                os.makedirs(local_bin, exist_ok=True)
                target = os.path.join(local_bin, ffmpeg_name)
                if (
                    not os.path.isfile(target)
                    or os.path.getsize(exe) != os.path.getsize(target)
                    or os.path.getmtime(exe) > os.path.getmtime(target) + 1
                ):
                    shutil.copy2(exe, target)
                bin_dir = local_bin
            elif not os.path.isfile(target):
                shutil.copy2(exe, target)

            if os.path.isfile(target):
                path = os.environ.get("PATH", "")
                os.environ["PATH"] = bin_dir + os.pathsep + path
                return True
    except Exception:
        pass
    return False


def maybe_refresh_ffmpeg(writable_root: str, interval_seconds: int = FFMPEG_CHECK_INTERVAL_SECONDS) -> bool:
    """Periodically refresh the local ffmpeg.exe copy from imageio-ffmpeg."""
    import json
    import time

    state_dir = os.path.join(writable_root, "app_state")
    state_path = os.path.join(state_dir, "ffmpeg_health.json")
    now = time.time()
    due = True

    try:
        with open(state_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        due = now - float(data.get("last_checked", 0)) >= interval_seconds
    except Exception:
        due = True

    if not due:
        return False

    refreshed = setup_imageio_ffmpeg(writable_root)
    status = get_ffmpeg_status()
    try:
        os.makedirs(state_dir, exist_ok=True)
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "last_checked": now,
                    "refreshed": refreshed,
                    "ready": status.get("ready", False),
                    "path": status.get("path", ""),
                    "version": status.get("version", ""),
                    "error": status.get("error", ""),
                },
                f,
                indent=2,
            )
    except Exception:
        pass
    return refreshed
