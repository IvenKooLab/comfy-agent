import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen

import server


class Cloud(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        data = {"/gpu/system_stats": b'{"devices":[{"name":"Mock GPU"}]}',
                "/gpu/view?filename=test.mp4": b"video"}[self.path]
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        self.server.upload = (self.path, self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"name":"frame.png","subfolder":"refs"}')


class RemoteTest(unittest.TestCase):
    def serve(self, handler):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.addCleanup(httpd.server_close)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        return httpd

    def test_tunnel(self):
        cloud = self.serve(Cloud)
        url = f"http://127.0.0.1:{cloud.server_port}/gpu"
        agent = self.serve(server.Handler)
        base = f"http://127.0.0.1:{agent.server_port}/api/"
        settings = dict(server.DEFAULT_SETTINGS)
        old = server.ComfyClient(settings["comfy_url"])
        with tempfile.TemporaryDirectory() as d, patch.multiple(server, SETTINGS=settings, COMFY=old,
                                                               SETTINGS_FILE=str(Path(d, "settings.json"))):
            settings["output_dir"] = d
            body = json.dumps(dict(comfy_url=url, remote_gpu=True)).encode()
            with urlopen(base + "comfy/test", body) as r:
                self.assertTrue(json.load(r)["comfy_online"])
            self.assertIs(server.COMFY, old)
            with urlopen(base + "settings", body) as r:
                self.assertTrue(json.load(r)["ok"])
            self.assertEqual(settings["local_comfy_url"], old.base)
            self.assertFalse(server.comfy_stop()["ok"])
            self.assertFalse(server.comfy_launch()["ok"])
            Path(d, "input.png").write_bytes(b"sample-frame")
            self.assertEqual(server.copy_to_input("input.png"), "refs/frame.png")
            self.assertEqual(cloud.upload[0], "/gpu/upload/image")
            self.assertIn(b"sample-frame", cloud.upload[1])
            with urlopen(base + "comfyview?filename=test.mp4&download=1") as r:
                self.assertIn("attachment", r.headers["Content-Disposition"])
                self.assertEqual(r.read(), b"video")
