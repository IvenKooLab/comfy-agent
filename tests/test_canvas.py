# -*- coding: utf-8 -*-
"""无限画布后端单元测试。运行：python -m unittest tests.test_canvas"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server
from server import sanitize_canvas, load_canvas, save_canvas

DEFAULT_CANVAS = {
    "version": 1,
    "nodes": [],
    "edges": [],
    "view": {"x": 0, "y": 0, "k": 1},
    "updated": "",
}


class TestSanitizeCanvas(unittest.TestCase):
    def test_default_structure(self):
        self.assertEqual(sanitize_canvas({}), DEFAULT_CANVAS)
        for bad in (None, [], "x", 42, float("nan")):
            self.assertEqual(sanitize_canvas(bad), DEFAULT_CANVAS)

    def test_invalid_node_type_dropped_valid_kept(self):
        data = {"nodes": [
            {"id": "bad", "type": "hack", "x": 999},
            {"id": "ok", "type": "image", "x": 10, "y": 20},
            {"id": "gen", "type": "gen"},
            {"id": "audio", "type": "audio"},
            123,
        ]}
        nodes = sanitize_canvas(data)["nodes"]
        self.assertEqual([n["id"] for n in nodes], ["ok", "gen", "audio"])
        self.assertEqual((nodes[0]["x"], nodes[0]["y"]), (10, 20))
        self.assertEqual(nodes[0]["mode"], "image")
        # 500 节点上限
        many = [{"id": f"n{i}", "type": "text"} for i in range(600)]
        self.assertEqual(len(sanitize_canvas({"nodes": many})["nodes"]), 500)
        # w 钳制与默认值
        widths = sanitize_canvas({"nodes": [
            {"type": "text", "w": 10}, {"type": "text", "w": 5000}, {"type": "text"},
        ]})["nodes"]
        self.assertEqual([n["w"] for n in widths], [120, 800, 300])

    def test_edges_reference_selfloop_and_dedup(self):
        data = {
            "nodes": [{"id": "a", "type": "text"}, {"id": "b", "type": "image"}],
            "edges": [
                {"id": "e1", "source": "a", "target": "b"},
                {"id": "e2", "source": "b", "target": "a"},
                {"id": "e3", "source": "a", "target": "zzz"},
                {"id": "e4", "source": "a", "target": "a"},
                {"id": "e5", "source": "", "target": "b"},
                {"id": "e6", "source": "a", "target": "b"},
            ],
        }
        edges = sanitize_canvas(data)["edges"]
        self.assertEqual([e["id"] for e in edges], ["e1", "e2"])
        self.assertEqual(edges[0], {"id": "e1", "source": "a", "target": "b"})
        # 1000 边上限
        nodes = [{"id": f"n{i}", "type": "text"} for i in range(40)]
        pairs = [{"id": f"e{i}_{j}", "source": f"n{i}", "target": f"n{j}"}
                 for i in range(40) for j in range(40) if i != j]
        self.assertEqual(len(sanitize_canvas({"nodes": nodes, "edges": pairs})["edges"]), 1000)

    def test_view_k_clamped(self):
        for value, expected in ((0, 0.2), (0.01, 0.2), (10, 3), (99, 3), (1.5, 1.5)):
            self.assertEqual(sanitize_canvas({"view": {"k": value}})["view"]["k"], expected)
        self.assertEqual(sanitize_canvas({"view": "bad"})["view"], {"x": 0, "y": 0, "k": 1})

    def test_non_finite_numbers_zeroed(self):
        node_in = {"id": "n", "type": "gen", "x": float("nan"), "y": float("inf"),
                   "w": float("-inf"), "created": float("nan")}
        view_in = {"x": float("inf"), "y": float("nan"), "k": float("nan")}
        out = sanitize_canvas({"nodes": [node_in], "view": view_in})
        node = out["nodes"][0]
        self.assertEqual((node["x"], node["y"], node["created"]), (0, 0, 0))
        self.assertEqual(node["w"], 300)
        self.assertEqual(out["view"], {"x": 0, "y": 0, "k": 1})
        # 不含 NaN/Infinity，可安全写盘
        json.dumps(out, allow_nan=False)

    def test_save_load_roundtrip(self):
        original = server.CANVAS_FILE
        with tempfile.TemporaryDirectory() as td:
            try:
                server.CANVAS_FILE = os.path.join(td, "canvas.json")
                self.assertEqual(load_canvas(), DEFAULT_CANVAS)
                for broken in ("{bad json", "[1,2,3]", '"text"'):
                    with open(server.CANVAS_FILE, "w", encoding="utf-8") as f:
                        f.write(broken)
                    self.assertEqual(load_canvas(), DEFAULT_CANVAS)
                saved = save_canvas({"nodes": [{"id": "a", "type": "text", "text": "hi"}],
                                     "view": {"x": 5, "k": 1.2}, "updated": "old"})
                self.assertEqual(saved["view"], {"x": 5, "y": 0, "k": 1.2})
                self.assertRegex(saved["updated"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
                self.assertEqual(load_canvas(), saved)
                with open(server.CANVAS_FILE, encoding="utf-8") as f:
                    self.assertEqual(json.load(f), saved)
            finally:
                server.CANVAS_FILE = original

    def test_string_truncation(self):
        big = "x" * 10000
        node = sanitize_canvas({"nodes": [{
            "id": big, "type": "text", "title": big, "text": big, "prompt": big,
            "path": big, "status": big, "prompt_id": big,
            "model": big, "endpoint": big,
            "pending": [big, "p2", "p3", "p4", "p5"],
        }]})["nodes"][0]
        self.assertEqual(len(node["id"]), 64)
        self.assertEqual(len(node["title"]), 120)
        self.assertEqual(len(node["text"]), 8000)
        self.assertEqual(len(node["prompt"]), 4000)
        self.assertEqual(len(node["path"]), 600)
        self.assertEqual(len(node["status"]), 40)
        self.assertEqual(len(node["prompt_id"]), 80)
        self.assertEqual(len(node["model"]), 500)
        self.assertEqual(len(node["endpoint"]), 500)
        self.assertEqual(len(node["pending"]), 4)
        self.assertEqual(len(node["pending"][0]), 80)
        self.assertEqual(len(sanitize_canvas({"updated": big})["updated"]), 40)

    def test_gen_node_target_count_and_flags(self):
        nodes = sanitize_canvas({"nodes": [
            {"id": "a", "type": "gen", "target": "cloud", "count": 99, "failed": 1, "pending": ["j1", "j2"]},
            {"id": "b", "type": "gen", "target": "invalid", "count": -3, "failed": 0, "pending": "bad"},
            {"id": "c", "type": "gen"},
        ]})["nodes"]
        self.assertEqual((nodes[0]["target"], nodes[0]["count"], nodes[0]["failed"], nodes[0]["pending"]),
                         ("cloud", 4, True, ["j1", "j2"]))
        self.assertEqual((nodes[1]["target"], nodes[1]["count"], nodes[1]["failed"], nodes[1]["pending"]),
                         ("local", 1, False, []))
        self.assertEqual((nodes[2]["target"], nodes[2]["count"], nodes[2]["failed"], nodes[2]["pending"]),
                         ("local", 1, False, []))


if __name__ == "__main__":
    unittest.main()
