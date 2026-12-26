"""Offline checks for model transfers and gallery file I/O."""
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import server


def response(status, data=b"", length=None, span=None):
    stream = io.BytesIO(data)
    stream.status = status
    stream.headers = {}
    if length is not None:
        stream.headers["Content-Length"] = str(length)
    if span is not None:
        stream.headers["Content-Range"] = span
    return stream


class ModelDownloadTests(unittest.TestCase):
    def run_download(self, *responses, partial=b""):
        with tempfile.TemporaryDirectory() as root, patch.object(server, "models_root", return_value=root), \
                patch("urllib.request.urlopen", side_effect=responses) as request:
            dest = Path(root, "models", "demo.bin")
            part = Path(str(dest) + ".part")
            if partial:
                dest.parent.mkdir()
                part.write_bytes(partial)
            job = {"url": "https://example.invalid/demo", "dir": "models", "name": dest.name}
            server.ModelDownloads()._run(job)
            if job["status"] == "error" and partial:
                self.assertTrue(part.exists())
            self.assertEqual(request.call_count, len(responses))
            self.assertEqual(request.call_args_list[0].args[0].get_method(), "HEAD")
            ranges = [call.args[0].get_header("Range") for call in request.call_args_list[1:]]
            return job, dest.read_bytes() if dest.exists() else None, ranges

    def test_resume_multiple_ranges(self):
        job, data, ranges = self.run_download(
            response(200), response(206, b"cd", 2, "bytes 2-3/6"),
            response(206, b"ef", 2, "bytes 4-5/6"), partial=b"ab")
        self.assertEqual(ranges, ["bytes=2-", "bytes=4-"])
        self.assertEqual((job["status"], data, job["done"], job["total"]), ("done", b"abcdef", 6, 6))

    def test_full_response_replaces_partial_when_range_ignored(self):
        job, data, ranges = self.run_download(response(200, length=6), response(200, b"abcdef", 6), partial=b"ab")
        self.assertEqual(ranges, ["bytes=2-"])
        self.assertEqual((job["status"], data, job["done"]), ("done", b"abcdef", 6))

    def test_unknown_size_stops_at_eof(self):
        job, data, _ = self.run_download(response(200), response(200, b"abc"))
        self.assertEqual((job["status"], data, job["done"], job["total"]), ("done", b"abc", 3, 3))

    def test_complete_partial_needs_no_get(self):
        job, data, _ = self.run_download(response(200, length=3), partial=b"abc")
        self.assertEqual((job["status"], data, job["done"]), ("done", b"abc", 3))

    def test_invalid_transfers_never_publish_or_retry(self):
        for reason, replies in [
            ("oversized partial", [response(200, length=1)]),
            ("invalid length", [response(200, length=-1)]),
            ("empty body", [response(200), response(200)]),
            ("truncated", [response(200, length=6), response(200, b"abc")]),
            ("overlong", [response(200, length=6), response(200, b"abcdefg")]),
            ("length changed", [response(200, length=6), response(200, b"abc", 3)]),
            ("missing range", [response(200), response(206, b"cd")]),
            ("wrong offset", [response(200, length=6), response(206, b"abcd", 4, "bytes 0-3/6")]),
            ("wrong total", [response(200, length=6), response(206, b"cd", 2, "bytes 2-3/4")]),
            ("wrong size", [response(200), response(206, b"cd", 2, "bytes 2-4/6")]),
            ("no progress", [response(200, length=6), response(206, b"", 2, "bytes 2-3/6")]),
        ]:
            with self.subTest(reason=reason):
                job, data, _ = self.run_download(*replies, partial=b"ab")
                self.assertEqual((job["status"], data), ("error", None))
                self.assertTrue(job["error"])


class GalleryTests(unittest.TestCase):
    def test_only_retained_pngs_read_dimensions(self):
        with tempfile.TemporaryDirectory() as root:
            for ts, name in enumerate(("old.png", "video.mp4", "new.PNG"), start=10000):
                path = Path(root, name)
                path.touch()
                os.utime(path, (ts, ts))
            with patch.object(server, "SETTINGS", {"output_dir": root, "gallery_cap": 2}), \
                    patch.object(server, "_gallery_cache", {"ts": 0, "items": []}), \
                    patch.object(server, "png_size", return_value=(640, 480)) as size:
                items = server.scan_gallery(force=True)
                self.assertEqual([it["name"] for it in items], ["new.PNG", "video.mp4"])
                self.assertEqual((items[0]["w"], items[0]["h"]), (640, 480))
                self.assertIs(server.scan_gallery(), items)
                size.assert_called_once_with(os.path.join(root, "new.PNG"))
