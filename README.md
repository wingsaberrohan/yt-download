# YouTube Downloader

A modern desktop app to download YouTube videos or playlists as audio (MP3, AAC, FLAC, WAV, OGG) or MP4 video (up to 4K) using [yt-dlp](https://github.com/yt-dlp/yt-dlp) and FFmpeg. Built with [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) for a clean dark/light mode UI.

## Download (no install needed)

Pre-built binaries are available on the [Releases](https://github.com/wingsaberrohan/yt-download/releases) page:

| Platform | File | How to use |
|----------|------|------------|
| Windows  | `YT-Downloader-Windows.zip` | Extract and run `YT-Downloader.exe` |
| macOS    | `YT-Downloader.dmg` | Open the DMG, drag the app to Applications |

FFmpeg is bundled automatically. For full YouTube support, see the JavaScript runtime requirement below.

---

## How to use

1. Paste a link or drop it onto the window. **Preview** checks the first item. You can paste several links separated by spaces or newlines.
2. Choose **Audio** or **Video** and the format or resolution. Select **Change** to pick a destination folder.
3. Click **Download** or press Enter. To collect links before starting, choose **Add to queue** or press Shift+Enter, then select **Queue → Start queue**.
4. **Downloads** shows per-file progress and combined speed. **Cancel** stops new work and interrupts active transfers when they next report progress. A conversion already running may finish. Retry unfinished items from the same tab.
5. Select **Open folder** to see the files. **History** lets you reuse a link, and **Activity** shows detailed errors.

### Supported sources

| Source | What to paste |
| --- | --- |
| YouTube | Video, playlist, or channel URL such as `https://www.youtube.com/@BlenderStudio`. Use a tab ending in `/videos`, `/shorts` or `/streams` to limit the batch. |
| YouTube Music | A public `music.youtube.com/playlist?list=…` link. yt-dlp resolves available tracks through YouTube. |
| JioSaavn | A public song, album or playlist link. Choose Audio. Playlist links include `/featured/…` and `/s/playlist/…`. |
| Spotify and Gaana | Direct playlist downloads are unavailable. Use the corresponding YouTube Music or JioSaavn playlist if available. |

Availability can vary by track, region and account. For more sites, see [yt-dlp's supported extractors](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md).

### Download speed and formats

- **Parallel downloads** sets a shared limit of 1–16 active files. The default is 8. Try 12 or 16 if the combined rate is still below your connection speed. Reduce the value if requests fail or throughput falls. A single video uses one file slot.
- Channel and playlist transfers start as soon as entries arrive. The count grows while the app reads more pages. Repeated YouTube video IDs are skipped within a batch. Batch filenames include the media ID to keep identically titled videos separate.
- **Original audio** saves an available audio-only stream without converting it. Other formats include MP3, AAC, FLAC, WAV and OGG. **Video** supports MP4 up to 4K or the best available quality.
- **Settings** contains subtitles, SponsorBlock, cookies, optional Telegram uploads and the yt-dlp updater. The moon or sun button switches between light and dark mode.

## Run from source (developers)

### Requirements

- **Python 3.11+**
- FFmpeg is included via `imageio-ffmpeg`.
- For full YouTube support, put [Deno or Node.js 22+](https://github.com/yt-dlp/yt-dlp/wiki/EJS) on PATH. The app enables both runtimes and installs the matching JavaScript solver via `yt-dlp[default]`.

### Setup and run

1. Open a terminal in the project folder.
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Run the app:
   ```bash
   python main.py
   ```

### Optional: use your own FFmpeg

If you prefer a different FFmpeg build (e.g. full codecs), you can:

- **Option A** -- Add FFmpeg's `bin` folder to your system **PATH**, or
- **Option B** -- Place FFmpeg in the project so you have:
  `ffmpeg/bin/ffmpeg.exe`

The app will use your FFmpeg if it finds it (local folder or PATH) before falling back to the bundled one.

---

## Build from source

To create a standalone .exe / .app yourself:

```bash
pip install pyinstaller
pyinstaller build.spec
```

The output will be in `dist/YT-Downloader/`. The `build.spec` file handles bundling CustomTkinter data files, the imageio-ffmpeg binary, and the app icon automatically.

### CI/CD

Push a tag like `v1.0.0` to trigger the GitHub Actions workflow that builds Windows and macOS binaries and creates a GitHub Release automatically.
