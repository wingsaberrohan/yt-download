"""Desktop download queue and controls."""
import io
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox
from urllib.parse import urlsplit
import urllib.request

import customtkinter as ctk
from PIL import Image, ImageOps

from downloader import (
    AUDIO_FORMATS, DEFAULT_WORKERS, FORMAT_AUDIO, FORMAT_MP4, MAX_WORKERS, MP4_QUALITIES,
    MSG_FINISHED, MSG_LOG, MSG_PLAYLIST_INFO, MSG_TRACK_DONE, MSG_TRACK_FAILED,
    MSG_TRACK_PERCENT, MSG_TRACK_PHASE, MSG_TRACK_START,
    get_current_version, get_ffmpeg_status, get_latest_version, get_video_preview,
    maybe_refresh_ffmpeg, retry_failed, start_download, update_ytdlp,
)
from downloader import history
from .art import (
    ACCENT, BG, BLUSH, DETAIL, EDGE, GREEN, INK, LINE, MUTED, PAPER, RED, SOFT, WHITE,
    icon, tray_image,
)
from .list_view import TransferList

try:
    from upload_to_telegram import upload_folder_to_telegram
except ImportError:
    upload_folder_to_telegram = None


def is_supported_url(text):
    try:
        url = urlsplit(text)
        return url.scheme in {"http", "https"} and bool(url.hostname)
    except ValueError:
        return False


def _size(value):
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if value else "0 MB"
        value /= 1024


def _font(size=14, bold=False):
    return ctk.CTkFont(family="Segoe UI", size=size, weight="bold" if bold else "normal")


def _label(master, text, size=14, color=INK, bold=False, **kwargs):
    return ctk.CTkLabel(master, text=text, text_color=color, font=_font(size, bold),
                        height=22, **kwargs)


def _button(master, text, command, glyph=None, *, width=0, height=36, style="flat", color=None):
    primary = style == "primary"
    color = color or (WHITE if primary else DETAIL)
    return ctk.CTkButton(
        master, text=text, command=command, width=width, height=height,
        image=icon(glyph, 18, color) if glyph else None,
        font=_font(14 if primary else 13, True), corner_radius=8,
        fg_color=ACCENT if primary else PAPER if style == "outline" else "transparent",
        hover_color="#C61D32" if primary else SOFT,
        border_width=1 if style == "outline" else 0, border_color=EDGE,
        text_color=color, text_color_disabled=MUTED, border_spacing=5,
    )


def _choice(parent, variable, values, width=158):
    return ctk.CTkComboBox(
        parent, variable=variable, values=values, width=width, height=36,
        state="readonly", corner_radius=8, border_width=1, border_color=EDGE,
        fg_color=PAPER, button_color=SOFT, button_hover_color=LINE, text_color=INK,
        font=_font(13), dropdown_font=_font(13), dropdown_fg_color=PAPER,
        dropdown_text_color=INK, dropdown_hover_color=SOFT,
    )


def _frame(parent, color="transparent"):
    return ctk.CTkFrame(parent, fg_color=color, bg_color=color, corner_radius=0, width=1, height=1)


def _card(parent):
    return ctk.CTkFrame(parent, fg_color=PAPER, border_color=LINE, border_width=1, corner_radius=15)


class MainWindow(ctk.CTkFrame):
    def __init__(self, parent, writable_root=None):
        super().__init__(parent, fg_color=BG, corner_radius=0)
        self._writable_root = writable_root or str(Path(__file__).resolve().parents[1])
        self._running = self._telegram_uploading = False
        self._cancel_event = self._playlist_result = None
        self._download_queue = []
        self._recent = []
        self._active = {}
        self._tab = "Downloads"
        self._settings = None
        self._preview_job = 0
        self._callbacks = Queue()
        self._job_options = {}
        self._init_vars()
        self._build_ui()
        self._select_tab("Downloads")
        self.after(100, self._dispatch)
        self.after(300, self._check_ffmpeg_health)
        self.after(800, self._check_ytdlp_update_available)
        modifier = "Command" if sys.platform == "darwin" else "Control"
        parent.bind(f"<{modifier}-l>", self._focus_url)

    def _init_vars(self):
        self.format_var = tk.StringVar(value=FORMAT_AUDIO)
        self.audio_fmt_var = tk.StringVar(value=AUDIO_FORMATS[0][0])
        self.quality_var = tk.StringVar(value=MP4_QUALITIES[0][0])
        self.workers_var = tk.StringVar(value=str(DEFAULT_WORKERS))
        self.out_var = tk.StringVar(value=os.path.abspath("downloads"))
        self.cookie_var = tk.StringVar()
        self.subs_var = tk.BooleanVar()
        self.sub_lang_var = tk.StringVar(value="en")
        self.sponsorblock_var = tk.BooleanVar()
        self.telegram_var = tk.BooleanVar()
        self.telegram_token_var = tk.StringVar(value=os.environ.get("TELEGRAM_BOT_TOKEN", ""))
        self.telegram_channel_var = tk.StringVar(value="@wing_karaoke")
        self.telegram_topic_var = tk.StringVar()
        self.telegram_album_var = tk.StringVar(value="No")
        self.telegram_workers_var = tk.StringVar(value="5")
        self.version_var = tk.StringVar(value="yt-dlp  " + get_current_version())
        self.ffmpeg_status_var = tk.StringVar(value="Checking FFmpeg…")

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        header = _frame(self, PAPER)
        header.grid(row=0, column=0, sticky="ew")
        line = _frame(header, LINE)
        line.pack(side="bottom", fill="x")
        nav = self.nav = _frame(header)
        nav.pack(fill="x", padx=32, pady=14)
        _label(nav, "", image=icon("brand", 39)).pack(side="left", padx=(0, 11))
        _label(nav, "YouTube Downloader", 21, INK, True).pack(side="left")
        _button(nav, "Settings", self._open_settings, "settings", width=105).pack(side="right")
        self.theme_btn = _button(nav, "", self._toggle_theme, "moon", width=38)
        self.theme_btn.pack(side="right", padx=6)
        ctk.CTkFrame(nav, width=1, height=23, fg_color=LINE, bg_color=LINE).pack(side="right", padx=10)
        _button(nav, "Open folder", self._open_folder, "folder", width=120).pack(side="right")

        self.body = _frame(self)
        self.body.grid(row=1, column=0, sticky="nsew", padx=32, pady=(24, 26))
        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_rowconfigure(1, weight=1)
        self._build_composer()
        self._build_workspace()
        self._layout = None
        self.bind("<Configure>", self._resize)

    def _resize(self, event):
        scale = ctk.ScalingTracker.get_widget_scaling(self)
        width = event.width / scale
        compact = event.height / scale < 640
        inset = max(18 if width < 980 else 32, round((width - 1160) / 2))
        if self._layout == (inset, compact):
            return
        self._layout = inset, compact
        self.nav.pack_configure(padx=inset, pady=7 if compact else 14)
        self.body.grid_configure(padx=inset, pady=12 if compact else (24, 26))
        self.composer.grid_configure(pady=(0, 12 if compact else 20))
        self.form.pack_configure(pady=12 if compact else 21)
        self.output.pack_configure(pady=4 if compact else 9)
        self.mode_row.pack_configure(pady=(10 if compact else 17, 0))

    def _build_composer(self):
        card = self.composer = _card(self.body)
        card.grid(row=0, column=0, sticky="ew", pady=(0, 20))
        form = self.form = _frame(card)
        form.pack(fill="x", padx=22, pady=21)
        top = _frame(form)
        top.pack(fill="x")
        self.download_btn = _button(top, "Download", self._start_download, "download",
                                    width=146, height=48, style="primary")
        self.download_btn.pack(side="right", padx=(12, 0))
        _button(top, "Add to queue", self._add_to_queue, "plus", width=144, height=48,
                style="outline").pack(side="right", padx=(12, 0))

        field = ctk.CTkFrame(top, height=48, fg_color=PAPER, corner_radius=10,
                             border_color=EDGE, border_width=1)
        field.pack(side="left", fill="x", expand=True)
        field.pack_propagate(False)
        _label(field, "", image=icon("link", 21, MUTED)).pack(side="left", padx=(14, 6))
        paste = _button(field, "Paste", self._paste_url, "paste", width=85, height=32)
        paste.configure(fg_color=SOFT, hover_color=LINE, corner_radius=6)
        paste.pack(side="right", padx=8)
        self.url_entry = ctk.CTkEntry(
            field, border_width=0, height=38, font=_font(15), fg_color=PAPER, text_color=INK,
            placeholder_text="Paste a video, playlist or channel link", placeholder_text_color=MUTED,
        )
        self.url_entry.pack(fill="x", expand=True, padx=(0, 4))
        self.url_entry.bind("<FocusIn>", lambda e: field.configure(border_color=RED))
        self.url_entry.bind("<FocusOut>", lambda e: field.configure(border_color=EDGE))
        self.url_entry.bind("<Return>", lambda e: self._start_download())
        self.url_entry.bind("<Shift-Return>", lambda e: self._add_to_queue())
        self.url_entry.bind("<KeyRelease>", self._preview_changed)

        row = self.mode_row = _frame(form)
        row.pack(fill="x", pady=(17, 0))
        segment = ctk.CTkFrame(row, fg_color=SOFT, corner_radius=9)
        segment.pack(side="left")
        self.modes = {}
        for value, text, glyph in [(FORMAT_AUDIO, "Audio", "audio"), (FORMAT_MP4, "Video", "video")]:
            btn = _button(segment, text, lambda v=value: self._on_format_change(v), glyph,
                          width=92, height=32)
            btn.pack(side="left", padx=3, pady=3)
            self.modes[value] = btn
        self.picker = _frame(row)
        self.picker.pack(side="left", padx=(12, 0))
        self.audio_options = _choice(self.picker, self.audio_fmt_var, [a[0] for a in AUDIO_FORMATS], 175)
        self.video_options = _choice(self.picker, self.quality_var, [q[0] for q in MP4_QUALITIES], 175)
        self._on_format_change(FORMAT_AUDIO)
        ctk.CTkFrame(row, width=1, height=24, fg_color=LINE, bg_color=LINE).pack(side="left", padx=18)
        _label(row, "Parallel downloads", 13, DETAIL, image=icon("parallel", 17), compound="left",
               padx=5).pack(side="left")
        _choice(row, self.workers_var, [str(i) for i in range(1, MAX_WORKERS+1)], 66).pack(
            side="left", padx=(8, 0))
        self.preview_btn = _button(row, "Preview", self._fetch_preview, "preview", width=98)
        self.preview_btn.pack(side="right")
        self.preview = ctk.CTkFrame(form, fg_color=SOFT, corner_radius=9)
        _button(self.preview, "", self._hide_preview, "close", width=34).pack(side="right", padx=10)
        self.thumb = _label(self.preview, "")
        self.preview_title = _label(self.preview, "", 14, INK, True, anchor="w")
        self.preview_title.pack(side="left", fill="x", expand=True, padx=12, pady=10)

        _frame(card, LINE).pack(fill="x", padx=1)
        output = self.output = _frame(card)
        output.pack(fill="x", padx=22, pady=9)
        _label(output, "", image=icon("folder", 18, MUTED)).pack(side="left", padx=(0, 9))
        _label(output, "Save to", 13, MUTED).pack(side="left", padx=(0, 8))
        _button(output, "Change", self._browse_output, width=75, height=30,
                color=RED).pack(side="right")
        self.path = _label(output, "", 13, DETAIL, anchor="w", width=1)
        self.path.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self._show_path()

    def _build_workspace(self):
        panel = _card(self.body)
        panel.grid(row=1, column=0, sticky="nsew")
        panel.grid_columnconfigure(0, weight=1)
        panel.grid_rowconfigure(2, weight=1)
        tabs = _frame(panel)
        tabs.grid(row=0, column=0, sticky="ew", padx=20, pady=(7, 0))
        self.tabs = {}
        for name, glyph in [("Downloads", "download"), ("Queue", "queue"),
                            ("History", "history"), ("Activity", "activity")]:
            cell = _frame(tabs)
            cell.pack(side="left", padx=(0, 15))
            btn = _button(cell, name, lambda n=name: self._select_tab(n), glyph, height=42)
            btn.pack(padx=2, pady=(0, 5))
            bar = ctk.CTkFrame(cell, height=3, width=1, corner_radius=1)
            bar.pack(fill="x")
            self.tabs[name] = btn, bar, glyph
        self.speed = _label(tabs, "0 MB/s", 13, MUTED, image=icon("gauge", 19, MUTED),
                            compound="left", padx=6)
        self.speed.pack(side="right", pady=(0, 6))
        _frame(panel, LINE).grid(row=1, column=0, sticky="ew", padx=1)
        self.page = _frame(panel)
        self.page.grid(row=2, column=0, sticky="nsew", padx=2, pady=(0, 12))
        self.page.grid_columnconfigure(0, weight=1)
        self.page.grid_rowconfigure(1, weight=1)

        self.toolbar = _frame(self.page)
        self.toolbar.grid(row=0, column=0, sticky="ew", padx=20, pady=(14, 4))
        self.cancel_btn = _button(self.toolbar, "Cancel", self._cancel_download, "close",
                                  width=100, style="outline", color=RED)
        self.retry_btn = _button(self.toolbar, "Retry failed", self._retry_failed, width=116,
                                 style="outline", color=RED)
        self.queue_btn = _button(self.toolbar, "Start queue", self._start_queue, "download",
                                 width=136, style="primary")
        self.clear_btn = _button(self.toolbar, "Clear", self._clear_tab, width=74)
        self.summary = _frame(self.toolbar)
        self.stats = _label(self.summary, "", 13, DETAIL, True, anchor="w", width=1)
        self.stats.pack(fill="x")
        self.overall_progress = ctk.CTkProgressBar(self.summary, height=5, fg_color=LINE,
                                                   progress_color=ACCENT)
        self.overall_progress.set(0)
        self.overall_progress.pack(fill="x", pady=(7, 2))

        self.list_view = TransferList(self.page)
        self.empty = _frame(self.page)
        self.art = _label(self.empty, "", image=tray_image())
        self.art.pack(pady=(0, 10))
        self.empty_title = _label(self.empty, "", 19, INK, True)
        self.empty_title.pack()
        self.empty_hint = _label(self.empty, "", 14, MUTED)
        self.empty_hint.pack(pady=(6, 0))
        self.page.bind("<Configure>", self._size_empty)
        self.log_text = ctk.CTkTextbox(self.page, state="disabled", fg_color=PAPER, text_color=DETAIL,
                                       font=ctk.CTkFont(family="Consolas", size=13), wrap="word")

    def _select_tab(self, name):
        self._tab = name
        if name == "History":
            try:
                self._recent = history.get_all(self._writable_root)
            except Exception as exc:
                self._log(f"History unavailable: {exc}")
        for tab, (button, bar, glyph) in self.tabs.items():
            color = RED if name == tab else MUTED
            button.configure(text_color=color, image=icon(glyph, 17, color))
            bar.configure(fg_color=ACCENT if name == tab else PAPER)
        self._refresh_page()

    def _refresh_page(self):
        name = self._tab
        result = self._playlist_result
        count = len(self._download_queue)
        self.tabs["Queue"][0].configure(text=f"Queue  ({count})" if count else "Queue")
        for widget in (self.empty, self.list_view, self.log_text, self.toolbar):
            widget.grid_remove()
        for widget in self.toolbar.winfo_children():
            widget.pack_forget()
        if name == "Activity":
            self.toolbar.grid()
            self.clear_btn.configure(text="Clear log")
            self.clear_btn.pack(side="right")
            self.log_text.grid(row=1, column=0, sticky="nsew", padx=16, pady=6)
            return
        if name == "Queue":
            if count:
                self.toolbar.grid()
                self.queue_btn.pack(side="right")
                self.clear_btn.configure(text="Clear queue")
                self.clear_btn.pack(side="right", padx=10)
                self.list_view.show(self._download_queue, lambda link: (
                    link, "Waiting to start", "Remove", RED, None), self._remove_queued)
            else:
                return self._empty("Your queue is empty", "Use Add to queue to collect links for a batch.")
        elif name == "History":
            if self._recent:
                self.toolbar.grid()
                self.clear_btn.configure(text="Clear history")
                self.clear_btn.pack(side="right")
                self.list_view.show(self._recent, lambda row: (
                    row[1], f"{row[6][:10]}   ·   {row[4]}   ·   {row[2]}", "Use link", RED, None),
                    self._reuse_link)
            else:
                return self._empty("No downloads in history", "Finished downloads will appear here.")
        else:
            if self._running or result:
                self.toolbar.grid()
                if self._running:
                    self.cancel_btn.pack(side="right")
                elif result.failed_count:
                    self.retry_btn.configure(text="Retry unfinished" if self._cancelled else "Retry failed")
                    self.retry_btn.pack(side="right")
                self.summary.pack(side="left", expand=True, fill="x", padx=(0, 16))
            if not result or not result.tracks:
                if self._running:
                    return self._empty("Reading links…", "Looking for videos and audio tracks.")
                return self._empty("No downloads yet", "Paste a link above or drop a playlist or channel here.")
            self.list_view.show(result.tracks, self._describe_track)
        self.list_view.grid(row=1, column=0, sticky="nsew", pady=(2, 0))

    def _size_empty(self, event):
        available = event.height / ctk.ScalingTracker.get_widget_scaling(self)
        if available < 215 or self._running:
            self.art.pack_forget()
        elif not self.art.winfo_manager():
            self.art.pack(before=self.empty_title, pady=(0, 10))

    def _empty(self, title, hint):
        self.empty_title.configure(text=title)
        self.empty_hint.configure(text=hint)
        self.empty.grid(row=1, column=0, pady=6)

    def _describe_track(self, track):
        label = self._format_label
        if track.status == "done":
            return track.title, label, "Completed", GREEN, None
        if track.status == "failed":
            if track.error == "Cancelled":
                return track.title, label, "Cancelled", MUTED, None
            return track.title, track.error, "Failed", RED, None
        if track.index not in self._active:
            return track.title, label, "Queued", MUTED, None
        phase, pct, speed, down, total, stamp = self._active[track.index]
        if phase:
            return track.title, label, phase, RED, None
        amount = _size(down) + (" / " + _size(total) if total else "")
        status = _size(speed) + "/s" if speed and time.monotonic() - stamp < 3 else "Downloading"
        if total:
            status += f"    {pct:.0%}"
        return track.title, f"{label}   ·   {amount}", status, RED, pct if total else None

    def _clear_tab(self):
        if self._tab == "History":
            if messagebox.askyesno("Clear history", "Remove all entries from download history?"):
                history.clear(self._writable_root)
                self._select_tab("History")
        elif self._tab == "Queue":
            self._download_queue.clear()
            self._refresh_page()
        else:
            self.log_text.configure(state="normal")
            self.log_text.delete("1.0", "end")
            self.log_text.configure(state="disabled")

    def _log(self, msg):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", msg + "\n")
        if int(self.log_text.index("end-1c").split(".")[0]) > 2000:
            self.log_text.delete("1.0", "201.0")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _toggle_theme(self):
        dark = ctk.get_appearance_mode() != "Dark"
        ctk.set_appearance_mode("dark" if dark else "light")
        self.theme_btn.configure(image=icon("sun" if dark else "moon"))
        self.list_view.paint()

    def _on_format_change(self, mode):
        self.format_var.set(mode)
        for value, btn in self.modes.items():
            selected = value == mode
            color = RED if selected else DETAIL
            btn.configure(fg_color=PAPER if selected else "transparent",
                          hover_color=PAPER if selected else LINE, text_color=color,
                          image=icon("audio" if value == FORMAT_AUDIO else "video", 17, color))
        self.audio_options.pack_forget()
        self.video_options.pack_forget()
        (self.audio_options if mode == FORMAT_AUDIO else self.video_options).pack()

    def _focus_url(self, event=None):
        self.url_entry.focus_set()
        self.url_entry.select_range(0, "end")
        return "break"

    def _set_url(self, text):
        self._hide_preview()
        self.url_entry.delete(0, "end")
        if text:
            self.url_entry.insert(0, text)
        else:
            self.focus_set()

    def _paste_url(self):
        try:
            self._set_url(" ".join(self.clipboard_get().split()))
        except tk.TclError:
            messagebox.showinfo("Paste", "Copy a video or playlist link first.")

    def _on_drop(self, event):
        links = [part for part in event.data.replace("{", " ").replace("}", " ").split()
                 if is_supported_url(part)]
        if links:
            self._set_url(" ".join(links))
            return "copy"
        return "refuse_drop"

    def _links(self):
        urls = list(dict.fromkeys(self.url_entry.get().split()))
        if not urls or not all(is_supported_url(link) for link in urls):
            messagebox.showwarning("Check link", "Enter a valid http or https link for each item.")
            self._focus_url()
            return []
        return urls

    def _hide_preview(self):
        self._preview_job += 1
        self.preview.pack_forget()
        self.preview_btn.configure(state="normal")

    def _preview_changed(self, event):
        if self.preview.winfo_manager() and self.url_entry.get() != self._preview_source:
            self._hide_preview()

    def _fetch_preview(self):
        links = self._links()
        if not links:
            return
        self._hide_preview()
        self._preview_source = self.url_entry.get()
        job = self._preview_job
        cookie = self.cookie_var.get().strip() or None
        self.preview_btn.configure(state="disabled")
        self.thumb.pack_forget()
        self.preview_title.configure(text="Loading preview…")
        self.preview.pack(fill="x", pady=(12, 0))

        def fetch():
            try:
                data = get_video_preview(links[0], cookie) or {}
                title = data.get("title") or "Preview unavailable"
            except Exception as exc:
                self._callbacks.put((self._log, (f"Preview failed: {exc}",)))
                title, data = "Preview unavailable", {}
            photo = None
            url = data.get("thumbnail")
            if url and is_supported_url(url):
                try:
                    with urllib.request.urlopen(url, timeout=8) as response:
                        raw = response.read(5 * 1024 * 1024)
                    with Image.open(io.BytesIO(raw)) as image:
                        photo = ImageOps.fit(image.convert("RGB"), (208, 116))
                except (OSError, ValueError, Image.DecompressionBombError):
                    pass
            self._callbacks.put((self._show_preview, (job, title, photo)))

        threading.Thread(target=fetch, daemon=True).start()

    def _show_preview(self, job, title, photo):
        if job != self._preview_job:
            return
        self.preview_btn.configure(state="normal")
        self.preview_title.configure(text=title)
        if photo:
            self.thumb.configure(image=ctk.CTkImage(photo, photo, size=(104, 58)))
            self.thumb.pack(side="left", before=self.preview_title, padx=(8, 0), pady=8)

    def _show_path(self):
        path = self.out_var.get()
        self.path.configure(text=path if len(path) < 80 else "…" + path[-76:])

    def _browse_output(self):
        path = filedialog.askdirectory(title="Save downloads to", initialdir=self.out_var.get())
        if path:
            self.out_var.set(os.path.normpath(path))
            self._show_path()

    def _open_folder(self):
        folder = self._job_options["output_dir"] if self._running else self.out_var.get()
        try:
            os.makedirs(folder, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(folder)
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", folder])
        except OSError as exc:
            messagebox.showerror("Cannot open folder", str(exc))

    def _add_to_queue(self):
        links = self._links()
        if links:
            self._download_queue = list(dict.fromkeys(self._download_queue + links))
            self._set_url("")
            self._select_tab("Queue")

    def _remove_queued(self, index):
        self._download_queue.pop(index)
        self._refresh_page()

    def _reuse_link(self, index):
        self._set_url(self._recent[index][2])
        self._focus_url()

    def _start_queue(self):
        if self._download_queue and self._begin(self._download_queue.copy()):
            self._download_queue.clear()
            self._refresh_page()

    def _start_download(self):
        if not self._running and not self._telegram_uploading:
            links = self._links()
            if links:
                self._begin(links)

    def _retry_failed(self):
        if self._playlist_result and self._playlist_result.failed_count:
            self._begin(None)

    def _cancel_download(self):
        if self._cancel_event:
            self._cancel_event.set()
            self.cancel_btn.configure(state="disabled", text="Cancelling…")
            self._log("Cancelling unfinished downloads…")

    def _begin(self, links):
        if self._running or self._telegram_uploading:
            return False
        cookie = self.cookie_var.get().strip()
        if cookie and not os.path.isfile(cookie):
            messagebox.showwarning("Cookie file missing", "Choose a valid cookies.txt file in Settings.")
            return False
        try:
            os.makedirs(self.out_var.get(), exist_ok=True)
        except OSError as exc:
            messagebox.showerror("Cannot create folder", str(exc))
            return False
        self._job_options = dict(
            output_dir=self.out_var.get(), format_type=self.format_var.get(),
            quality_name=self.quality_var.get(), max_workers=int(self.workers_var.get()),
            audio_format_name=self.audio_fmt_var.get(), write_subs=self.subs_var.get(),
            sub_langs=[self.sub_lang_var.get()] if self.subs_var.get() else None,
            remove_sponsors=self.sponsorblock_var.get(), cookiefile=cookie or None,
        )
        self._format_label = (self.audio_fmt_var.get() if self.format_var.get() == FORMAT_AUDIO
                              else "MP4 · " + self.quality_var.get())
        self._hide_preview()
        self._active.clear()
        self._done = self._failed = 0
        self._cancelled = False
        self._last_paint = 0
        self._history_batch = []
        self.cancel_btn.configure(state="normal", text="Cancel")
        self._set_running(True)
        self.stats.configure(text="Preparing downloads…")
        self.overall_progress.configure(mode="indeterminate", progress_color=ACCENT)
        self.overall_progress.start()
        if links is None:
            self._done = self._playlist_result.done_count
            self._msg_queue, self._cancel_event = retry_failed(self._playlist_result, **self._job_options)
        else:
            self._playlist_result = None
            self._msg_queue, self._cancel_event = start_download(links, **self._job_options)
        self._select_tab("Downloads")
        self.after(40, self._poll_queue)
        return True

    def _set_running(self, running):
        self._running = running
        state = "disabled" if running or self._telegram_uploading else "normal"
        for button in (self.download_btn, self.queue_btn):
            button.configure(state=state, fg_color=SOFT if state == "disabled" else ACCENT,
                             image=icon("download", 18, MUTED if state == "disabled" else WHITE))
        self.retry_btn.configure(state=state)

    def _poll_queue(self):
        log = []
        finished = False
        # Bound work per frame so clicks and scrolling always get a turn.
        changed = False
        for _ in range(200):
            try:
                kind, item = self._msg_queue.get_nowait()
            except Empty:
                break
            changed = True
            if kind == MSG_LOG:
                log.append(item)
            elif kind == MSG_PLAYLIST_INFO:
                self._playlist_result = item
                self.overall_progress.stop()
                self.overall_progress.configure(mode="determinate")
                if self._tab == "Downloads":
                    self._refresh_page()
            elif kind == MSG_TRACK_START:
                self._active[item.index] = ("Starting", 0, 0, 0, 0, 0)
            elif kind == MSG_TRACK_PERCENT:
                index, pct, speed, down, total = item
                self._active[index] = ("", pct, speed, down, total, time.monotonic())
            elif kind == MSG_TRACK_PHASE:
                index, phase = item
                self._active[index] = (phase, 1, 0, 0, 0, 0)
            elif kind in (MSG_TRACK_DONE, MSG_TRACK_FAILED):
                self._active.pop(item.index, None)
                if kind == MSG_TRACK_DONE:
                    self._done += 1
                    log.append(f"Saved  ·  {item.title}")
                    self._history_batch.append((item.title, item.url, self._job_options["format_type"],
                                                self._format_label, self._job_options["output_dir"]))
                else:
                    self._failed += 1
                    log.append(f"Failed  ·  {item.title}  ·  {item.error}")
            elif kind == MSG_FINISHED:
                self._playlist_result = item
                finished = True
                break
        if log:
            self._log("\n".join(log))
        if self._history_batch:
            try:
                history.add_many(self._writable_root, self._history_batch)
            except Exception as exc:
                self._log(f"Could not save history: {exc}")
            self._history_batch.clear()
        if finished:
            self._on_download_finished()
        else:
            if changed or time.monotonic() - self._last_paint > 1:
                self._update_stats()
            self.after(100, self._poll_queue)

    def _update_stats(self):
        result = self._playlist_result
        if not result:
            return
        now = time.monotonic()
        self._last_paint = now
        speed = sum(row[2] for row in self._active.values() if now - row[5] < 3)
        self.speed.configure(text=_size(speed) + "/s", text_color=GREEN if speed else MUTED)
        parts = [f"{self._done} of {result.total} completed"]
        if result.scanning:
            parts.append("Reading more links…")
        if self._active:
            parts.append(f"{len(self._active)} active")
        if self._failed:
            parts.append(f"{self._failed} unfinished" if self._cancelled else f"{self._failed} failed")
        self.stats.configure(text="   ·   ".join(parts))
        completed = self._done + sum(row[1] for row in self._active.values())
        self.overall_progress.set(completed / max(1, result.total))
        if self._tab == "Downloads":
            self.list_view.paint()

    def _on_download_finished(self):
        self._cancelled = self._cancel_event.is_set()
        self._cancel_event = None
        self._active.clear()
        self.overall_progress.stop()
        self.overall_progress.configure(mode="determinate")
        self._done = self._playlist_result.done_count
        self._failed = self._playlist_result.failed_count
        self._set_running(False)
        self._update_stats()
        self._log(self.stats.cget("text"))
        if self._tab in ("Downloads", "History"):
            self._select_tab(self._tab)
        if self._done and not self._cancelled and self.telegram_var.get() and upload_folder_to_telegram:
            self._upload()

    def _dispatch(self):
        # Tk reads worker results on the main thread only.
        for _ in range(50):
            try:
                callback, args = self._callbacks.get_nowait()
            except Empty:
                break
            callback(*args)
        self.after(100, self._dispatch)

    def _open_settings(self):
        if self._settings and self._settings.winfo_exists():
            self._settings.lift()
            return
        win = self._settings = ctk.CTkToplevel(self)
        win.title("Settings")
        win.configure(fg_color=PAPER)
        win.geometry("490x530")
        win.minsize(450, 380)
        win.transient(self.winfo_toplevel())
        win.grab_set()
        footer = _frame(win)
        footer.pack(side="bottom", fill="x", padx=22, pady=16)
        _button(footer, "Done", win.destroy, style="primary", width=100).pack(side="right")
        _frame(win, LINE).pack(side="bottom", fill="x")
        body = ctk.CTkScrollableFrame(win, fg_color=PAPER, corner_radius=0,
                                      scrollbar_button_color=EDGE, scrollbar_button_hover_color=MUTED)
        body.pack(fill="both", expand=True, padx=(22, 8), pady=(10, 0))

        def heading(text):
            _label(body, text, 16, INK, True).pack(anchor="w", pady=(12, 8))

        def check(parent, text, var, command=None):
            return ctk.CTkCheckBox(parent, text=text, variable=var, text_color=INK, font=_font(14),
                                   fg_color=ACCENT, hover_color=RED, border_color=MUTED,
                                   checkbox_width=20, checkbox_height=20, border_width=2,
                                   corner_radius=5, command=command)

        def entry(parent, variable, secret=False):
            return ctk.CTkEntry(parent, textvariable=variable, font=_font(13), text_color=INK,
                                fg_color=PAPER, border_color=EDGE, border_width=1, height=34,
                                show="*" if secret else "")

        heading("Download options")
        row = _frame(body)
        row.pack(fill="x", pady=(0, 9))
        check(row, "Download subtitles (SRT)", self.subs_var).pack(side="left")
        _choice(row, self.sub_lang_var,
                ["en", "es", "fr", "de", "it", "pt", "ja", "ko", "zh", "ru", "ar", "hi"], 80).pack(side="right")
        check(body, "Remove sponsors with SponsorBlock", self.sponsorblock_var).pack(anchor="w")
        _label(body, "Cookies file (optional)", 13, DETAIL).pack(anchor="w", pady=(14, 4))
        row = _frame(body)
        row.pack(fill="x", pady=(0, 14))
        _button(row, "Browse", self._browse_cookies, width=85, style="outline").pack(side="right", padx=(8, 0))
        entry(row, self.cookie_var).pack(side="left", fill="x", expand=True)
        if upload_folder_to_telegram:
            opts = _frame(body)
            opts.grid_columnconfigure(1, weight=1)

            def toggle():
                if self.telegram_var.get():
                    opts.pack(fill="x", before=divider, pady=(10, 0))
                else:
                    opts.pack_forget()

            check(body, "Upload output folder to Telegram after download",
                  self.telegram_var, toggle).pack(anchor="w")
            for i, (name, var) in enumerate([
                ("Bot token", self.telegram_token_var), ("Channel", self.telegram_channel_var),
                ("Topic ID", self.telegram_topic_var), ("Albums", self.telegram_album_var),
                ("Upload workers", self.telegram_workers_var)
            ]):
                _label(opts, name, 13, DETAIL).grid(row=i, column=0, sticky="w", padx=(0, 12))
                if i < 3:
                    control = entry(opts, var, i == 0)
                else:
                    values = ["No", "5 per message", "10 per message"] if i == 3 else [
                        str(j) for j in range(1, 17)]
                    control = _choice(opts, var, values)
                control.grid(row=i, column=1, sticky="ew", pady=3)
        divider = _frame(body, LINE)
        divider.pack(fill="x", pady=(18, 0))
        if upload_folder_to_telegram:
            toggle()
        heading("Download engine")
        row = _frame(body)
        row.pack(fill="x")
        _label(row, "", 13, DETAIL, textvariable=self.version_var).pack(side="left")
        _button(row, "Update yt-dlp", self._update_ytdlp_clicked, width=120, style="outline").pack(side="right")
        _label(body, "", 13, MUTED, textvariable=self.ffmpeg_status_var).pack(anchor="w", pady=(2, 8))
        _frame(body, LINE).pack(fill="x", pady=(8, 0))
        heading("Playlist support")
        _label(body, "Use YouTube channels, YouTube Music playlists or JioSaavn audio links. "
               "Direct Spotify and Gaana playlist downloads are unavailable.",
               13, DETAIL, wraplength=390, justify="left").pack(anchor="w", pady=(0, 10))

    def _browse_cookies(self):
        path = filedialog.askopenfilename(parent=self._settings, title="Select cookies.txt (Netscape format)",
                                          filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if path:
            self.cookie_var.set(path)

    def _check_ffmpeg_health(self):
        def check():
            maybe_refresh_ffmpeg(self._writable_root)
            status = get_ffmpeg_status()
            label = "FFmpeg ready" if status["ready"] else "FFmpeg unavailable"
            self._callbacks.put((self.ffmpeg_status_var.set, (label,)))
        threading.Thread(target=check, daemon=True).start()

    def _check_ytdlp_update_available(self):
        def check():
            from packaging.version import Version, InvalidVersion
            current = get_current_version()
            latest = get_latest_version()
            try:
                if latest and Version(latest) > Version(current):
                    self._callbacks.put((self.version_var.set, (f"yt-dlp  {current}  ·  Update available",)))
            except InvalidVersion:
                pass
        threading.Thread(target=check, daemon=True).start()

    def _update_ytdlp_clicked(self):
        if self._running or getattr(self, "_updating", False):
            messagebox.showinfo("Update yt-dlp", "Wait for the current task to finish.", parent=self._settings)
            return
        self._updating = True
        self.version_var.set("Updating yt-dlp…")

        def update():
            ok, message = update_ytdlp(self._writable_root)
            self._callbacks.put((done, (ok, message)))

        def done(ok, message):
            self._updating = False
            self.version_var.set("Restart to use the update" if ok else "yt-dlp  " + get_current_version())
            parent = self._settings if self._settings.winfo_exists() else self.winfo_toplevel()
            if ok:
                messagebox.showinfo("yt-dlp updated", message, parent=parent)
            else:
                messagebox.showerror("Update failed", message, parent=parent)

        threading.Thread(target=update, daemon=True).start()

    def _upload(self):
        token = self.telegram_token_var.get().strip()
        channel = self.telegram_channel_var.get().strip()
        if not token or not channel:
            self._log("Telegram needs a bot token and a channel. Upload skipped.")
            return
        self._telegram_uploading = True
        self._set_running(False)
        topic = self.telegram_topic_var.get().strip()
        options = dict(token=token, channel=channel, folder_path=self._job_options["output_dir"],
                       topic_id=int(topic) if topic.isdigit() else None,
                       album_size={"5 per message": 5, "10 per message": 10}.get(self.telegram_album_var.get(), 0),
                       workers=int(self.telegram_workers_var.get()))

        def upload():
            def progress(current, total, message):
                self._callbacks.put((self._log, (f"Telegram  ·  {message}",)))
            try:
                ok, failed = upload_folder_to_telegram(**options, progress_callback=progress)
                message = f"Telegram  ·  {ok} uploaded, {failed} failed"
            except Exception as exc:
                message = f"Telegram upload failed: {exc}"
            self._callbacks.put((self._upload_finished, (message,)))

        threading.Thread(target=upload, daemon=True).start()

    def _upload_finished(self, message):
        self._log(message)
        self._telegram_uploading = False
        self._set_running(False)


def _enable_drop(root, app):
    try:
        from tkinterdnd2 import TkinterDnD, DND_TEXT
        TkinterDnD.require(root)
        app.drop_target_register(DND_TEXT)
        app.dnd_bind("<<Drop>>", app._on_drop)
    except (ImportError, RuntimeError, tk.TclError) as exc:
        app._log(f"Drag and drop unavailable: {exc}")


def run(writable_root=None):
    ctk.set_appearance_mode("light")
    root = ctk.CTk(fg_color=BG)
    root.title("YouTube Downloader")
    scale = ctk.ScalingTracker.get_window_scaling(root)
    width = min(1120, int(root.winfo_screenwidth() / scale) - 56)
    height = min(724, int(root.winfo_screenheight() / scale) - 88)
    root.minsize(850, 520)
    root.geometry(f"{max(850, width)}x{max(520, height)}")
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    if sys.platform == "win32" and (base / "icon.ico").is_file():
        root.iconbitmap(str(base / "icon.ico"))
    app = MainWindow(root, writable_root)
    app.pack(fill="both", expand=True)
    _enable_drop(root, app)
    root.mainloop()
