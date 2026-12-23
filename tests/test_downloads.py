"""Exercise the queue without requesting external media."""
from collections import Counter
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

from yt_dlp import YoutubeDL

from downloader import engine


CHANNEL = "https://www.youtube.com/@example"
VIDEOS = [f"https://www.youtube.com/watch?v={i:011d}" for i in range(6)]


def finish(queue):
    while True:
        kind, item = queue.get(timeout=10)
        if kind == engine.MSG_FINISHED:
            return item


def entry(link):
    return {"_type": "url", "ie_key": "Youtube", "url": link, "title": "Same title"}


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.options = dict(output_dir=str(Path.cwd()), format_type="mp4",
                            quality_name="720p", max_workers=2)
        self.extract = self.enterContext(patch.object(YoutubeDL, "extract_info", autospec=True))

    def test_channel_starts_before_last_page_and_shares_limit_with_queue(self):
        active = peak = 0
        calls = []
        lock = threading.Lock()
        two_busy = threading.Event()
        page_two = threading.Event()

        def pages():
            yield entry(VIDEOS[0])
            yield entry(VIDEOS[1])
            if not two_busy.wait(5):
                raise RuntimeError("Channel scan blocked all transfers")
            page_two.set()
            yield entry(VIDEOS[2])

        def extract(ydl, url, download, **kwargs):
            nonlocal active, peak
            if url == CHANNEL:
                return {"_type": "playlist", "entries": [
                    {"_type": "playlist", "entries": pages()},
                    {"_type": "playlist", "entries": [entry(link) for link in VIDEOS[3:]]},
                ]}
            with lock:
                calls.append(url)
                active += 1
                peak = max(peak, active)
                if active == 2:
                    two_busy.set()
            if not page_two.wait(5):
                raise RuntimeError("No second page")
            with lock:
                active -= 1
            return {"title": "Same title"}

        self.extract.side_effect = extract
        queue, _ = engine.start_download([CHANNEL, "https://youtu.be/00000000004"],
                                         **self.options)
        result = finish(queue)
        self.assertEqual(result.done_count, 6)
        self.assertEqual(peak, 2)
        self.assertCountEqual([link[-11:] for link in calls], [link[-11:] for link in VIDEOS])
        self.assertEqual([t.index for t in result.tracks], list(range(1, 7)))

    def test_cancel_during_scan_and_resume_without_repeating_completed_files(self):
        done = threading.Event()
        cancel = threading.Event()
        calls = Counter()

        def pages():
            yield entry(VIDEOS[0])
            if not done.wait(5):
                raise RuntimeError("First download did not start")
            if calls[CHANNEL] == 1:
                cancel.set()
            yield entry(VIDEOS[1])

        def extract(ydl, url, download, **kwargs):
            calls[url] += 1
            if url == CHANNEL:
                return {"_type": "playlist", "entries": pages()}
            done.set()
            return {"title": "Song"}

        self.extract.side_effect = extract
        queue, _ = engine.start_download(CHANNEL, cancel_event=cancel, **self.options)
        result = finish(queue)
        self.assertEqual(result.done_count, 1)
        self.assertEqual(result.failed_count, 1)
        self.assertEqual(calls[VIDEOS[1]], 0)
        queue, _ = engine.retry_failed(result, **self.options)
        self.assertEqual(finish(queue).done_count, 2)
        self.assertEqual(calls[VIDEOS[0]], 1)
        self.assertEqual(calls[VIDEOS[1]], 1)

    def test_one_bad_source_does_not_abort_batch_or_repeat_successes(self):
        self.extract.side_effect = [RuntimeError("Network down"), {"title": "Song"}]
        queue, _ = engine.start_download(VIDEOS[:2], **self.options)
        result = finish(queue)
        self.assertEqual(result.done_count, 1)
        self.assertEqual(result.failed_count, 1)
        failed = result.failed_tracks[0].url
        self.extract.side_effect = None
        self.extract.return_value = {"title": "Recovered"}
        queue, _ = engine.retry_failed(result, **self.options)
        self.assertEqual(finish(queue).done_count, 2)
        self.assertEqual(self.extract.call_args.args[1], failed)
        self.assertEqual(self.extract.call_count, 3)
