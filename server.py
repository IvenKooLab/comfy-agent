#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
ComfyAgent — 可视化创作控制台后端
纯 Python 标准库实现，零第三方依赖。
功能：ComfyUI 代理/进度转发(SSE)、成果画廊(扫描 output 目录 + PNG 元数据 + 视频缩略图)、
     工作流库 + UI->API 转换、Obsidian 归档、规则式 Agent。
"""
import base64
import hashlib
import json
import math
import mimetypes
import os
import queue as queue_mod
import random
import re
import shlex
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import threading
import tempfile
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# 打包成 exe（PyInstaller）时：静态资源在 _MEIPASS，数据目录放系统 APPDATA（重建/更新永不触碰用户数据）
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
    STATIC_DIR = os.path.join(sys._MEIPASS, "static")
    DATA_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~/AppData/Roaming"), "ComfyAgent", "data")
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    STATIC_DIR = os.path.join(BASE_DIR, "static")
    DATA_DIR = os.path.join(BASE_DIR, "data")
WORKFLOW_DIR = os.path.join(DATA_DIR, "workflows")
CACHE_DIR = os.path.join(DATA_DIR, "cache")
THUMB_DIR = os.path.join(CACHE_DIR, "thumbs")
TRASH_DIR = os.path.join(DATA_DIR, "trash")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
RUNS_FILE = os.path.join(DATA_DIR, "runs.json")
ARCHIVE_LOG = os.path.join(DATA_DIR, "archives.json")
CANVAS_FILE = os.path.join(DATA_DIR, "canvas.json")

DEFAULT_SETTINGS = {
    "port": 8190,
    "comfy_url": "http://127.0.0.1:8188",
    # 本机路径不内置默认值（首次启动由向导填写）；comfy_dir 留空时按 COMFY_INSTALL_CANDIDATES 探测
    "output_dir": "",
    "vault_path": "",
    "zhipu_key": "",
    "zhipu_model": "glm-4-flash",
    "client_id": uuid.uuid4().hex,
    "gallery_cap": 2000,
    "comfy_dir": "",
    "comfy_python": "",
    "comfy_launch_args": "--listen 127.0.0.1 --port 8188 --reserve-vram 2.5 --vram-headroom 0.5 --disable-pinned-memory",
    "gitee_repo": "IvenKooLab/comfy-agent",
    "gitee_token": "",
    "llm_provider": "zhipu",
    "llm_base_url": "https://open.bigmodel.cn/api/paas/v4",
    "llm_key": "",
    "llm_model": "glm-4-flash",
    "comfy_watchdog": False,  # 默认关闭：避免用户手动停 ComfyUI（如打游戏）时被自动拉起抢 GPU
    "comfy_autorequeue": True,
    "batch_auto_retry": 2,
    "lan_access": False,
}

# 常见 ComfyUI 安装位置（秋叶整合包默认目录）：设置里没填 comfy_dir 时才探测，且只在该目录确实存在于本机时采用
COMFY_INSTALL_CANDIDATES = (r"D:\tools\ComfyUI-aki-v3\ComfyUI",)

# LLM 厂商预设（OpenAI 兼容协议）；models 为兜底列表，优先用 /models 动态拉取
LLM_PRESETS = {
    "zhipu":       {"name": "智谱 GLM",     "base": "https://open.bigmodel.cn/api/paas/v4",             "models": ["glm-4-flash", "glm-4-plus", "glm-4.5", "glm-4.5-air"]},
    "deepseek":    {"name": "DeepSeek",      "base": "https://api.deepseek.com/v1",                       "models": ["deepseek-chat", "deepseek-reasoner"]},
    "moonshot":    {"name": "月之暗面 Kimi", "base": "https://api.moonshot.cn/v1",                        "models": ["moonshot-v1-8k", "moonshot-v1-32k", "kimi-k2-0711-preview"]},
    "dashscope":   {"name": "阿里通义千问",  "base": "https://dashscope.aliyuncs.com/compatible-mode/v1", "models": ["qwen-plus", "qwen-turbo", "qwen-max"]},
    "siliconflow": {"name": "硅基流动",      "base": "https://api.siliconflow.cn/v1",                     "models": ["Qwen/Qwen2.5-7B-Instruct", "deepseek-ai/DeepSeek-V3"]},
    "openai":      {"name": "OpenAI",        "base": "https://api.openai.com/v1",                         "models": ["gpt-4o-mini", "gpt-4o"]},
    "custom":      {"name": "自定义 OpenAI 兼容", "base": "", "models": []},
}

MEDIA_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv", ".avi"}
FFMPEG = shutil.which("ffmpeg")

# ---------------------------------------------------------------- utilities

def ensure_dirs():
    for d in (DATA_DIR, WORKFLOW_DIR, CACHE_DIR, THUMB_DIR, os.path.dirname(SETTINGS_FILE)):
        os.makedirs(d, exist_ok=True)
    os.makedirs(THUMB_DIR, exist_ok=True)


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as f:
                s.update(json.load(f))
        except Exception:
            pass
    # 旧版 zhipu_key/zhipu_model → 新 llm_* 字段迁移
    if not s.get("llm_key") and s.get("zhipu_key"):
        s["llm_provider"] = "zhipu"
        s["llm_key"] = s["zhipu_key"]
        s["llm_model"] = s.get("zhipu_model", "glm-4-flash")
        s["llm_base_url"] = LLM_PRESETS["zhipu"]["base"]
    if not s.get("comfy_dir"):
        s["comfy_dir"] = next((c for c in COMFY_INSTALL_CANDIDATES
                               if os.path.isfile(os.path.join(c, "main.py"))), "")
    cdir = s["comfy_dir"]
    if cdir and not s.get("comfy_python"):
        # 与 launcher_info() 的解释器探测同序：包内 python_embeded → venv → 上级目录的 python（秋叶包布局）
        parent = os.path.dirname(cdir.rstrip("\\/"))
        s["comfy_python"] = next((py for py in (os.path.join(cdir, "python_embeded", "python.exe"),
                                                os.path.join(cdir, "venv", "Scripts", "python.exe"),
                                                os.path.join(parent, "python", "python.exe"))
                                  if os.path.isfile(py)), "")
    if not s.get("output_dir") and cdir:
        s["output_dir"] = os.path.join(cdir, "output")
    return s


def write_text_atomic(path, text):
    """原子写文本：先写 .tmp 再 os.replace，断电/崩溃不会留下半截文件。"""
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".comfy-", suffix=".tmp", dir=d or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def save_settings(s):
    write_text_atomic(SETTINGS_FILE, json.dumps(s, ensure_ascii=False, indent=2))


def backup_now(reason="manual"):
    """打包核心数据（工作流库/批次/角色/设置/任务记录）到 data/backups，保留最近 20 份。"""
    import zipfile
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bdir = os.path.join(DATA_DIR, "backups")
    os.makedirs(bdir, exist_ok=True)
    dst = os.path.join(bdir, f"backup_{ts}_{reason}.zip")
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for sub in ("workflows", "batches", "characters"):
            root = os.path.join(DATA_DIR, sub)
            if os.path.isdir(root):
                for dp, _, fs in os.walk(root):
                    for f in fs:
                        fp = os.path.join(dp, f)
                        z.write(fp, os.path.relpath(fp, DATA_DIR))
        for f in (SETTINGS_FILE, RUNS_FILE, ARCHIVE_LOG):
            if os.path.isfile(f):
                z.write(f, os.path.relpath(f, DATA_DIR))
    zips = sorted([os.path.join(bdir, f) for f in os.listdir(bdir) if f.startswith("backup_")],
                  key=os.path.getmtime)
    for old in zips[:-20]:
        try:
            os.remove(old)
        except OSError:
            pass
    return {"file": os.path.basename(dst), "count": len(zips[-20:])}


SETTINGS = None  # set in main()


def read_json_file(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json_file(path, obj):
    write_text_atomic(path, json.dumps(obj, ensure_ascii=False, indent=2))


def _canvas_str(value, limit):
    """画布字符串字段：只接受标量，统一截断，拒绝非有限浮点。"""
    if isinstance(value, str):
        return value[:limit]
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return str(value)[:limit]
    if isinstance(value, float):
        return str(value)[:limit] if math.isfinite(value) else ""
    return ""


def _canvas_num(value, default=0):
    """画布数值字段：非数值/NaN/inf 一律回落到 default。"""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else default
    return default


def sanitize_canvas(data):
    """把任意输入规范成可安全写盘的画布结构（纯函数，不依赖全局状态）。"""
    if not isinstance(data, dict):
        data = {}

    nodes = []
    raw_nodes = data.get("nodes")
    if isinstance(raw_nodes, list):
        for item in raw_nodes:
            if len(nodes) >= 500:
                break
            if not isinstance(item, dict):
                continue
            ntype = item.get("type")
            if ntype not in ("text", "image", "video", "audio", "gen"):
                continue
            w = _canvas_num(item.get("w"), 300)
            nodes.append({
                "id": _canvas_str(item.get("id"), 64),
                "type": ntype,
                "x": _canvas_num(item.get("x"), 0),
                "y": _canvas_num(item.get("y"), 0),
                "w": max(120, min(800, w)),
                "title": _canvas_str(item.get("title"), 120),
                "text": _canvas_str(item.get("text"), 8000),
                "prompt": _canvas_str(item.get("prompt"), 4000),
                "mode": item.get("mode") if item.get("mode") in ("image", "video") else "image",
                "path": _canvas_str(item.get("path"), 600),
                "status": _canvas_str(item.get("status"), 40),
                "created": _canvas_num(item.get("created"), 0),
                "prompt_id": _canvas_str(item.get("prompt_id"), 80),
                "model": _canvas_str(item.get("model"), 500),
                "target": "cloud" if item.get("target") == "cloud" else "local",
                "endpoint": _canvas_str(item.get("endpoint"), 500),
                "count": int(max(1, min(4, _canvas_num(item.get("count"), 1)))),
                "pending": [_canvas_str(v, 80) for v in item["pending"][:4]] if isinstance(item.get("pending"), list) else [],
                "failed": bool(item.get("failed")),
            })

    valid_ids = {n["id"] for n in nodes}
    edges = []
    seen_edges = set()
    raw_edges = data.get("edges")
    if isinstance(raw_edges, list):
        for item in raw_edges:
            if len(edges) >= 1000:
                break
            if not isinstance(item, dict):
                continue
            source = _canvas_str(item.get("source"), 64)
            target = _canvas_str(item.get("target"), 64)
            if not source or not target or source == target:
                continue
            if source not in valid_ids or target not in valid_ids:
                continue
            if (source, target) in seen_edges:
                continue
            seen_edges.add((source, target))
            edges.append({
                "id": _canvas_str(item.get("id"), 64),
                "source": source,
                "target": target,
            })

    raw_view = data.get("view")
    if not isinstance(raw_view, dict):
        raw_view = {}
    view = {
        "x": _canvas_num(raw_view.get("x"), 0),
        "y": _canvas_num(raw_view.get("y"), 0),
        "k": max(0.2, min(3, _canvas_num(raw_view.get("k"), 1))),
    }

    return {
        "version": 1,
        "nodes": nodes,
        "edges": edges,
        "view": view,
        "updated": _canvas_str(data.get("updated"), 40),
    }


def load_canvas():
    """读取 data/canvas.json；缺失/损坏/非字典均返回空画布。"""
    obj = read_json_file(CANVAS_FILE, None)
    if not isinstance(obj, dict):
        return sanitize_canvas({})
    return sanitize_canvas(obj)


def save_canvas(data):
    """规范化画布、写入 updated 时间戳并原子写盘，返回写好的对象。"""
    obj = sanitize_canvas(data)
    obj["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    write_json_file(CANVAS_FILE, obj)
    return obj


def human_size(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f}{unit}" if unit != "B" else f"{n}B"
        n /= 1024.0


def kind_of(ext):
    return "video" if ext in VIDEO_EXTS else "image"


def safe_name(name):
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip()[:80]


# ---------------------------------------------------------------- ComfyUI client

def remote_mode():
    return bool(SETTINGS and (SETTINGS.get("remote_gpu") or
        urllib.parse.urlsplit(SETTINGS.get("comfy_url", "")).hostname not in
        (None, "localhost", "127.0.0.1", "::1")))


class ComfyClient:
    """HTTP 客户端 + 便携 WebSocket 客户端（标准库实现）。"""

    def __init__(self, base_url):
        self.base = base_url.rstrip("/")
        self.online = False
        self.object_info_cache = None
        self.object_info_ts = 0

    def http(self, path, payload=None, method=None, timeout=10):
        url = self.base + path
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(url, data=data, method=method or ("POST" if data else "GET"))
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            try:
                return json.loads(body)
            except Exception:
                return body

    def probe(self):
        try:
            st = self.http("/system_stats", timeout=4)
            if not isinstance(st, dict):
                return None
            self.online = True
            return st
        except Exception:
            self.online = False
            return None

    def object_info(self, max_age=600):
        if self.object_info_cache and time.time() - self.object_info_ts < max_age:
            return self.object_info_cache
        oi = self.http("/object_info", timeout=60)
        self.object_info_cache = oi
        self.object_info_ts = time.time()
        return oi


class MiniWS:
    """够用的 WebSocket 客户端：握手 + 文本帧收发 + ping/pong。"""

    def __init__(self, url):
        self.url = url
        self.sock = None
        self.alive = False

    def connect(self):
        u = urllib.parse.urlparse(self.url)
        host, port = u.hostname, u.port or (443 if u.scheme == "wss" else 80)
        path = u.path + ("?" + u.query if u.query else "")
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock = socket.create_connection((host, port), timeout=10)
        if u.scheme == "wss":
            self.sock = ssl.create_default_context().wrap_socket(self.sock, server_hostname=host)
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("ws handshake eof")
            buf += chunk
        head, _, rest = buf.partition(b"\r\n\r\n")
        if b"101" not in head.split(b"\r\n")[0]:
            raise ConnectionError("ws handshake rejected: " + head[:120].decode("utf-8", "ignore"))
        self.sock.settimeout(None)
        self.alive = True
        self._leftover = rest

    def _read_exact(self, n):
        data = self._leftover
        self._leftover = b""
        while len(data) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("ws eof")
            data += chunk
        self._leftover = data[n:]
        return data[:n]

    def recv_text(self):
        """阻塞收一帧；返回 (opcode, text-or-None)。二进制帧直接丢弃。"""
        while True:
            hdr = self._read_exact(2)
            fin_op = hdr[0]
            opcode = fin_op & 0x0F
            mask_len = hdr[1]
            masked = bool(mask_len & 0x80)
            length = mask_len & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else None
            payload = self._read_exact(length) if length else b""
            if opcode == 0x9:  # ping -> pong
                self._send_frame(0xA, payload)
                continue
            if opcode == 0x8:  # close
                raise ConnectionError("ws closed by server")
            if opcode in (0x1, 0x2):
                return opcode, payload.decode("utf-8", "replace")
            # pong / 其他：忽略

    def _send_frame(self, opcode, payload=b""):
        mask = os.urandom(4)
        header = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack(">Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(header + mask + masked)

    def close(self):
        self.alive = False
        try:
            if self.sock:
                self._send_frame(0x8)
        except Exception:
            pass
        finally:
            if self.sock:
                self.sock.close()


COMFY = None  # set in main()

# ---------------------------------------------------------------- SSE hub

class SSEHub:
    def __init__(self):
        self.lock = threading.Lock()
        self.subscribers = []
        self.state = {"comfy_online": False, "queue_remaining": 0, "progress": None,
                      "executing": None, "last_event": None}

    def subscribe(self):
        q = queue_mod.Queue(maxsize=500)
        with self.lock:
            self.subscribers.append(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            if q in self.subscribers:
                self.subscribers.remove(q)

    def publish(self, event):
        self.state["last_event"] = event
        if event.get("type") == "status":
            self.state["queue_remaining"] = event.get("data", {}).get("value", self.state["queue_remaining"])
        elif event.get("type") == "progress":
            d = event.get("data", {})
            self.state["progress"] = {"value": d.get("value"), "max": d.get("max"),
                                      "prompt_id": d.get("prompt_id"), "node": d.get("node")}
        elif event.get("type") == "executing":
            d = event.get("data", {})
            if d.get("node") is None:
                self.state["progress"] = None
                self.state["executing"] = None
            else:
                self.state["executing"] = d
        elif event.get("type") in ("execution_success", "execution_error", "execution_interrupted"):
            self.state["progress"] = None
            self.state["executing"] = None
        with self.lock:
            subs = list(self.subscribers)
        for q in subs:
            try:
                q.put_nowait(event)
            except queue_mod.Full:
                pass


HUB = SSEHub()


def ws_monitor_loop():
    """维持与 ComfyUI 的 WS 长连，事件转发到 SSE hub。"""
    while True:
        client = COMFY
        ws_url = client.base.replace("http://", "ws://").replace("https://", "wss://")
        ws_url += "/ws?clientId=" + SETTINGS["client_id"]
        ws = MiniWS(ws_url)
        try:
            ws.connect()
            client.online = True
            HUB.state["comfy_online"] = True
            HUB.publish({"type": "comfy_status", "data": {"online": True}})
            def close_on_change(ws=ws, client=client):
                while ws.alive and COMFY is client:
                    time.sleep(0.2)
                if ws.alive and ws.sock:
                    try:
                        ws.sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
            threading.Thread(target=close_on_change, daemon=True).start()
            while True:
                if COMFY is not client:
                    break
                opcode, text = ws.recv_text()
                if opcode != 1:
                    continue
                try:
                    msg = json.loads(text)
                except Exception:
                    continue
                if isinstance(msg, dict) and "type" in msg:
                    HUB.publish(msg)
        except Exception:
            pass
        finally:
            ws.close()
            client.online = False
            HUB.state["comfy_online"] = False
            HUB.state["progress"] = None
            HUB.state["executing"] = None
            HUB.publish({"type": "comfy_status", "data": {"online": False}})
        time.sleep(4)


def queue_poll_loop():
    """WS 断开时的兜底：轮询 /queue。"""
    last = None
    while True:
        time.sleep(3)
        if COMFY.online:
            continue
        try:
            q = COMFY.http("/queue", timeout=4)
            running, pending = len(q.get("queue_running", [])), len(q.get("queue_pending", []))
            cur = (running, pending)
            if cur != last:
                last = cur
                HUB.publish({"type": "queue_state", "data": {"running": running, "pending": pending}})
        except Exception:
            pass


# ---------------------------------------------------------------- gallery

_gallery_cache = {"ts": 0, "items": []}
_meta_cache = {}


def scan_gallery(force=False):
    if not force and time.time() - _gallery_cache["ts"] < 4:
        return _gallery_cache["items"]
    root = SETTINGS["output_dir"]
    items = []
    if os.path.isdir(root):
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for fn in filenames:
                ext = os.path.splitext(fn)[1].lower()
                if ext not in MEDIA_EXTS and ext not in VIDEO_EXTS:
                    continue
                full = os.path.join(dirpath, fn)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                rel = os.path.relpath(full, root).replace("\\", "/")
                it = {"path": rel, "name": fn, "kind": kind_of(ext), "ext": ext,
                      "size": st.st_size, "mtime": int(st.st_mtime)}
                items.append(it)
    items.sort(key=lambda x: x["mtime"], reverse=True)
    items = items[:SETTINGS.get("gallery_cap", 2000)]
    # 只打开展示范围内的 PNG，避免状态轮询时反复读取历史图片。
    for it in items:
        if it["ext"] == ".png":
            try:
                it["w"], it["h"] = png_size(os.path.join(root, it["path"]))
            except (OSError, struct.error):
                pass  # 扫描后文件被移走或尚未写完
    _gallery_cache["ts"] = time.time()
    _gallery_cache["items"] = items
    return items


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(26)
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None, None
    w, h = struct.unpack(">II", head[16:24])
    return w, h


def png_workflow_meta(path):
    """读取 ComfyUI 写入 PNG tEXt 块里的 prompt(API) 与 workflow(UI) 元数据。"""
    key = (path, os.path.getmtime(path) if os.path.exists(path) else 0)
    if key in _meta_cache:
        return _meta_cache[key]
    out = {"prompt": None, "workflow": None}
    try:
        with open(path, "rb") as f:
            data = f.read()
        pos = 8
        while pos + 8 <= len(data):
            (length,) = struct.unpack(">I", data[pos:pos + 4])
            ctype = data[pos + 4:pos + 8]
            cdata = data[pos + 8:pos + 8 + length]
            if ctype == b"tEXt":
                null = cdata.find(b"\x00")
                if null > 0:
                    kw = cdata[:null].decode("latin-1")
                    val = cdata[null + 1:].decode("utf-8", "replace")
                    if kw in ("prompt", "workflow"):
                        try:
                            out[kw] = json.loads(val)
                        except Exception:
                            pass
            elif ctype == b"IDAT":
                break
            pos += 12 + length
    except Exception:
        pass
    _meta_cache[key] = out
    return out


def summarize_api_graph(api):
    """把 API 工作流摘要成可读参数（画廊详情/归档用）。"""
    if not isinstance(api, dict):
        return {}
    summary = {"model": None, "sampler": None, "steps": None, "cfg": None, "seed": None,
               "dimensions": None, "prompt": None, "negative": None, "nodes": len(api)}
    for nid, node in api.items():
        ct = node.get("class_type", "")
        ins = node.get("inputs", {}) or {}
        if ct in ("CheckpointLoaderSimple", "CheckpointLoader", "UNETLoader", "VAELoader"):
            for k in ("ckpt_name", "unet_name", "vae_name"):
                if isinstance(ins.get(k), str):
                    summary["model"] = ins[k]
        elif "KSampler" in ct or "Sampler" in ct and "Custom" not in ct:
            for k in ("steps", "cfg", "seed", "sampler_name", "denoise"):
                v = ins.get(k)
                if isinstance(v, (int, float, str)):
                    summary[{"sampler_name": "sampler"}.get(k, k)] = v
        elif ct == "EmptySD3LatentImage" or ct == "EmptyLatentImage":
            summary["dimensions"] = f"{ins.get('width')}x{ins.get('height')}"
        elif ct == "CLIPTextEncode":
            t = ins.get("text")
            if isinstance(t, str):
                if summary["prompt"] is None:
                    summary["prompt"] = t
                elif summary["negative"] is None:
                    summary["negative"] = t
    for k, v in list(summary.items()):
        if isinstance(v, str) and len(v) > 500:
            summary[k] = v[:500] + "…"
    return summary


def thumb_path_for(rel, mtime):
    h = hashlib.md5(f"{rel}|{mtime}".encode()).hexdigest()[:16]
    return os.path.join(THUMB_DIR, h + ".jpg")


def make_video_thumb(src, dst):
    if not FFMPEG:
        return False
    try:
        r = subprocess.run([FFMPEG, "-v", "error", "-ss", "0.5", "-i", src,
                            "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "4", "-y", dst],
                           capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0 and os.path.exists(dst)
    except Exception:
        return False


def make_image_thumb(src, dst):
    if not FFMPEG:
        return False
    try:
        r = subprocess.run([FFMPEG, "-v", "error", "-i", src, "-vf", "scale='min(720,iw)':-2",
                            "-q:v", "4", "-y", dst],
                           capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0 and os.path.exists(dst)
    except Exception:
        return False


def path_within(root, rel):
    """Resolve symlinks and require a complete directory boundary."""
    root = os.path.realpath(root)
    full = os.path.realpath(os.path.join(root, rel))
    try:
        return full if os.path.commonpath([root, full]) == root else None
    except ValueError:
        return None


def resolve_media(rel):
    """解析画廊相对路径。SETTINGS 未初始化（模块被单独导入/测试）时安全返回 None。"""
    root = (SETTINGS or {}).get("output_dir") if isinstance(SETTINGS, dict) else None
    if not root or not rel:
        return None
    return path_within(root, rel)


# ---------------------------------------------------------------- workflows store

BUILTIN_WORKFLOWS = {
    "Flux 文生图（内置）": {
        "id": "builtin-flux",
        "name": "Flux 文生图（内置）",
        "builtin": True,
        "updated": "2026-08-29 10:00",
        "api": {
            "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "flux1-dev-fp8.safetensors"}},
            "2": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": "masterpiece, best quality"}},
            "3": {"class_type": "FluxGuidance", "inputs": {"conditioning": ["2", 0], "guidance": 3.5}},
            "4": {"class_type": "EmptySD3LatentImage", "inputs": {"width": 832, "height": 1216, "batch_size": 1}},
            "5": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "positive": ["3", 0], "negative": ["3", 0],
                                                       "seed": 0, "steps": 20, "cfg": 1.0, "sampler_name": "euler",
                                                       "scheduler": "simple", "denoise": 1.0, "latent_image": ["4", 0]}},
            "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
            "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "flux"}},
        },
    },
    "MOSS-Image 文生图（内置）": {
        "id": "builtin-moss",
        "name": "MOSS-Image 文生图（内置）",
        "builtin": True,
        "updated": "2026-10-30 10:00",
        "api": {
            "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "moss_image_sft_int8_convrot.safetensors", "weight_dtype": "default"}},
            "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3.5_9b_w4a8_gptq.safetensors", "type": "moss_image", "device": "default"}},
            "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": "masterpiece, best quality"}},
            "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": "nsfw, worst quality, bad anatomy, watermark, jpeg artifact"}},
            "5": {"class_type": "SkipLayerGuidanceDiTSimple", "inputs": {"model": ["1", 0], "double_layers": "",
                                                                         "single_layers": "22", "start_percent": 0, "end_percent": 0.5}},
            "6": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
            "7": {"class_type": "KSampler", "inputs": {"model": ["5", 0], "positive": ["3", 0], "negative": ["4", 0],
                                                       "seed": 0, "steps": 25, "cfg": 2.5, "sampler_name": "er_sde",
                                                       "scheduler": "simple", "denoise": 1.0, "latent_image": ["6", 0]}},
            "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["9", 0]}},
            "9": {"class_type": "VAELoader", "inputs": {"vae_name": "flux2-vae_small.safetensors"}},
            "10": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "moss"}},
        },
    },
    "FLUX 3 Klein 文生图（内置）": {
        "id": "builtin-klein",
        "name": "FLUX 3 Klein 文生图（内置）",
        "builtin": True,
        "updated": "2026-10-30 10:00",
        "api": {
            "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "flux3-image-klein-int8-convrot.safetensors", "weight_dtype": "default"}},
            "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl_4b_int8_convrot.safetensors", "type": "flux3", "device": "default"}},
            "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": "masterpiece, best quality"}},
            "4": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
            "5": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "positive": ["3", 0], "negative": ["3", 0],
                                                       "seed": 0, "steps": 16, "cfg": 1.0, "sampler_name": "euler",
                                                       "scheduler": "simple", "denoise": 1.0, "latent_image": ["4", 0]}},
            "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["7", 0]}},
            "7": {"class_type": "VAELoader", "inputs": {"vae_name": "flux2-vae.safetensors"}},
            "8": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": "flux3-klein"}},
        },
    },
    "连通性测试（内置）": {
        "id": "builtin-smoke",
        "name": "连通性测试（内置）",
        "builtin": True,
        "updated": "2026-08-29 10:00",
        "api": {
            "1": {"class_type": "LoadImage", "inputs": {"image": "example.png", "upload": "image"}},
            "2": {"class_type": "SaveImage", "inputs": {"images": ["1", 0], "filename_prefix": "agent_smoke"}},
        },
    },
}


# H3 档位元数据（实测值来自 minimax-h3-turing 研究会话，代码侧注入避免改动工作流 json 文件）
# tier: final=成片（同 seed 可复现） draft=草稿（T8 缓存命中致采样分叉，同 seed 不可复现）
WF_META = {
    "builtin-flux": {"tier": "final", "est_min": 1.5},
    "builtin-moss": {"tier": "final", "est_min": 2.0},
    "builtin-klein": {"tier": "final", "est_min": 1.0},
    "h3-t2v": {"tier": "final", "est_min": 4.7},
    "h3-i2v": {"tier": "final", "est_min": 7.0},
    "h3-t2v-t8draft": {"tier": "draft", "est_min": 2.7},
    "h3-i2v-t8draft": {"tier": "draft", "est_min": 4.3},
    "h3-t2v-pdd8-t8": {"tier": "draft", "est_min": 3.5},
}
# 草稿快跑映射：成片工作流 → 对应草稿档（PDD8 版需 master+PDD 权重，留手动选择）
DRAFT_MAP = {"h3-t2v": "h3-t2v-t8draft", "h3-i2v": "h3-i2v-t8draft"}


def list_workflows():
    out = list(BUILTIN_WORKFLOWS.values())
    for fn in os.listdir(WORKFLOW_DIR):
        # .crashed. 归档（如 sage 崩溃版 h3_t2v.sage_cuda.crashed.json）只留档不入库——误跑会让 ComfyUI 原生崩溃
        if fn.endswith(".json") and ".crashed." not in fn:
            wf = read_json_file(os.path.join(WORKFLOW_DIR, fn), None)
            if wf:
                out.append(wf)
    out.sort(key=lambda w: (w.get("builtin", False) is False, w.get("name", "")))
    for w in out:
        m = WF_META.get(w.get("id"))
        if m:
            w.update(m)
    return out


def workflow_path(wid):
    return os.path.join(WORKFLOW_DIR, safe_name(wid) + ".json")


# ---------------------------------------------------------------- UI -> API converter

LINK_TYPE_TOKENS = {"MODEL", "CLIP", "VAE", "CONDITIONING", "LATENT", "IMAGE", "MASK", "CONTROL_NET",
                    "SAMPLER", "SIGMAS", "NOISE", "GUIDER", "LATENT_KEYFRAME"}

# 前端专属节点：不进执行图
_SKIP_UI_TYPES = {"MarkdownNote", "Note"}

_IN_BORDER, _OUT_BORDER = -10, -20  # 子图输入/输出虚拟节点 id（官方约定）
_INNER_LNK_BASE, _BRIDGE_LNK_BASE = 100000, 200000  # 展开后内部连线/桥接连线的新 id 基址


def _flatten_subgraphs(ui):
    """展开 definitions.subgraphs 的引用节点为扁平执行图（单层；嵌套子图抛错）。
    数据流：子图输入槽的外部值 → 内部终点（fan-out 复制）；子图输出槽 → 主图消费者
    （UUID 链式相连时递归解析到最终内部源）。widget 值留在子图内部 Primitive 节点上的
    官方模板风格：widget 绑定连线忽略，Primitive 用自己的 widgets_values。"""
    subdefs = {s.get("id"): s for s in (ui.get("definitions") or {}).get("subgraphs") or []}
    if not subdefs:
        return ui

    def norm(l):
        # 主图 links 为 list [id,o,os,t,ts,type]；子图 links 为 dict
        if isinstance(l, dict):
            return [l["id"], l.get("origin_id"), l.get("origin_slot", 0),
                    l.get("target_id"), l.get("target_slot", 0), l.get("type", "*")]
        return list(l)

    instances = {}  # uuid节点id -> 实例信息
    out_nodes, out_links = [], []
    pending = []  # (uuid_id, in_name, 终点id_str, 终点slot, type)
    max_lid = max([l[0] for l in (ui.get("links") or [])] or [0])

    for n in ui.get("nodes") or []:
        if n.get("type") in _SKIP_UI_TYPES:
            continue
        if n.get("type") in subdefs:
            sub = subdefs[n.get("type")]
            inner = [x for x in sub.get("nodes") or [] if x.get("type") not in _SKIP_UI_TYPES]
            if any(x.get("type") in subdefs for x in inner):
                raise ValueError("嵌套子图暂不支持，请用 ComfyUI 前端导出 API 格式")
            instances[n.get("id")] = {
                "pref": f"{n.get('id')}x", "sub": sub, "inner": inner,
                "in_by_name": {s.get("name"): s for s in sub.get("inputs") or []},
                "out_by_idx": sub.get("outputs") or [],
                "links": {norm(l)[0]: norm(l) for l in sub.get("links") or []},
                "slot_default": {},  # 槽名 -> 从 widget 绑定端点提取的当前值
            }
        else:
            out_nodes.append(n)

    # 输出槽解析：UUID(id, slot) -> 最终实体 (id_str, slot)
    def resolve_out(nid, slot):
        inst = instances.get(nid)
        if not inst:
            return str(nid), slot
        for L in (inst["out_by_idx"][slot].get("linkIds") or [] if slot < len(inst["out_by_idx"]) else []):
            l = inst["links"].get(L)
            if l and l[1] not in (_IN_BORDER, _OUT_BORDER):
                return f"{inst['pref']}{l[1]}", l[2]
        return None

    def _is_widget_bind(l, inst):
        """子图输入槽 -> 内部节点 widget 的穿透线（值在节点自己的 widgets_values 上）。
        UI json 把 widget 槽也列在 inputs 数组里（带 widget 标记），据此精确区分。"""
        tgt = next((x for x in inst["inner"] if x.get("id") == l[3]), None)
        if not tgt:
            return True
        t_ins = tgt.get("inputs") or []
        if l[4] >= len(t_ins):
            return True
        return "widget" in t_ins[l[4]]

    _PRIM_BY_TYPE = {"INT": "PrimitiveInt", "FLOAT": "PrimitiveFloat", "BOOLEAN": "PrimitiveBoolean", "STRING": "PrimitiveString"}

    for inst in instances.values():
        pref = inst["pref"]
        # 槽默认值：widget 绑定端点承载了槽的当前值（UI 里外层 widget 是它的镜像）
        for s in (inst["sub"].get("inputs") or []):
            for L in s.get("linkIds") or []:
                l = inst["links"].get(L)
                if not l or l[1] != _IN_BORDER or not _is_widget_bind(l, inst):
                    continue
                t = next((x for x in inst["inner"] if x.get("id") == l[3]), None)
                if not t or not t.get("widgets_values"):
                    continue
                widx = l[4] - sum(1 for i in (t.get("inputs") or [])[:l[4]] if "widget" not in i)
                if 0 <= widx < len(t["widgets_values"]):
                    inst["slot_default"][s.get("name")] = t["widgets_values"][widx]
                break
        # widget 绑定线的 id 集合：引用直接清 None，让 schema 消费 widgets_values
        wbound = {_INNER_LNK_BASE + l[0] for l in inst["links"].values() if l[1] == _IN_BORDER and _is_widget_bind(l, inst)}
        for x in inst["inner"]:
            c = dict(x)
            c["id"] = f"{pref}{x.get('id')}"
            for inp in c.get("inputs") or []:
                if inp.get("link") is None:
                    continue
                newl = _INNER_LNK_BASE + inp["link"]
                inp["link"] = None if newl in wbound else newl
            out_nodes.append(c)
        for l in inst["links"].values():
            if l[1] == _IN_BORDER:
                if _is_widget_bind(l, inst):
                    continue  # widget 绑定连线：值在节点 widgets_values 上
                s_in = next((s for s in (inst["sub"].get("inputs") or []) if s.get("linkIds") and l[0] in s["linkIds"]), None)
                if s_in:
                    pending.append((l, s_in, f"{pref}{l[3]}", l[4], l[5]))
                continue
            if l[3] == _OUT_BORDER:
                continue
            nid = _INNER_LNK_BASE + l[0]
            out_links.append([nid, f"{pref}{l[1]}", l[2], f"{pref}{l[3]}", l[4], l[5]])

    # 主图连线：实体→实体保留；目标/源头是 UUID 的转桥接
    fed_slots = set()  # (uuid_id, 槽名)：已被主图连线/widget 值喂到的槽
    for l in ui.get("links") or []:
        src_is_uuid = l[1] in instances
        tgt_is_uuid = l[3] in instances
        if not src_is_uuid and not tgt_is_uuid:
            out_links.append(list(l))
            continue
        if tgt_is_uuid:
            u_in = next((i for i in next(n for n in ui["nodes"] if n.get("id") == l[3]).get("inputs") or []
                         if i.get("link") == l[0]), None)
            if u_in:
                fed_slots.add((l[3], u_in.get("name")))
                s, sslot = (resolve_out(l[1], l[2]) if src_is_uuid else (str(l[1]), l[2]))
                if s is None:
                    continue
                # 找到该输入槽对应的内部终点
                inst = instances[l[3]]
                s_in = inst["in_by_name"].get(u_in.get("name"))
                for L in (s_in or {}).get("linkIds") or []:
                    il = inst["links"].get(L)
                    if not il or il[1] != _IN_BORDER:
                        continue
                    if _is_widget_bind(il, inst):
                        continue
                    max_lid += 1
                    tid = f"{inst['pref']}{il[3]}"
                    out_links.append([max_lid, s, sslot, tid, il[4], l[5] or il[5]])
                    consumer = next((n for n in out_nodes if n.get("id") == tid), None)
                    if consumer and (consumer.get("inputs") or []) and il[4] < len(consumer["inputs"]):
                        consumer["inputs"][il[4]]["link"] = max_lid
                continue
        # 源是 UUID、目标是实体
        s = resolve_out(l[1], l[2])
        if s is None:
            continue
        max_lid += 1
        out_links.append([max_lid, s[0], s[1], l[3], l[4], l[5]])
        consumer = next((n for n in out_nodes if str(n.get("id")) == str(l[3])), None)
        if consumer and (consumer.get("inputs") or []) and l[4] < len(consumer["inputs"]):
            consumer["inputs"][l[4]]["link"] = max_lid

    # 未被主图连线喂到的槽：其数据穿透端点改由 Primitive 节点承载槽默认值
    for uuid_id, inst in instances.items():
        pref = inst["pref"]
        for s in (inst["sub"].get("inputs") or []):
            sname = s.get("name")
            if (uuid_id, sname) in fed_slots or sname not in inst["slot_default"]:
                continue
            # 只为真正有数据穿透端点的槽生成 Primitive（纯 widget 端点的槽值已在内部节点上）
            data_tgts = [L for L in s.get("linkIds") or []
                         if (lambda l: l and l[1] == _IN_BORDER and not _is_widget_bind(l, inst))(inst["links"].get(L))]
            if not data_tgts:
                continue
            ptype = _PRIM_BY_TYPE.get(s.get("type"))
            if not ptype:
                continue
            pid = f"{pref}s_{sname}"
            out_nodes.append({"id": pid, "type": ptype, "inputs": [],
                              "widgets_values": [inst["slot_default"][sname]]})
            for L in s.get("linkIds") or []:
                l = inst["links"].get(L)
                if not l or l[1] != _IN_BORDER or _is_widget_bind(l, inst):
                    continue
                max_lid += 1
                tid = f"{pref}{l[3]}"
                out_links.append([max_lid, pid, 0, tid, l[4], s.get("type")])
                consumer = next((n for n in out_nodes if n.get("id") == tid), None)
                if consumer and (consumer.get("inputs") or []) and l[4] < len(consumer["inputs"]):
                    consumer["inputs"][l[4]]["link"] = max_lid

    # 未被主图连线覆盖的 pending（理论上主图连线已消费；此处兜底跳过）
    return {"nodes": out_nodes, "links": out_links}


def convert_ui_to_api(ui, object_info):
    """ComfyUI 前端导出的 UI 格式 -> API(prompt) 格式。启发式映射 widgets_values。
    支持 definitions.subgraphs 子图自动展开（官方 SCAIL-2 等新模板）。"""
    if not isinstance(ui, dict) or "nodes" not in ui:
        raise ValueError("不是 ComfyUI UI 格式（缺少 nodes）")
    if (ui.get("definitions") or {}).get("subgraphs"):
        ui = _flatten_subgraphs(ui)
    links = {l[0]: l for l in ui.get("links", [])}
    warnings = []
    api = {}
    for node in ui["nodes"]:
        ntype = node.get("type", "")
        if ntype in _SKIP_UI_TYPES:
            continue
        nid = str(node.get("id"))
        schema = (object_info or {}).get(ntype)
        ins_def = {}
        if schema:
            ins_def.update(schema.get("input", {}).get("required", {}) or {})
            ins_def.update(schema.get("input", {}).get("optional", {}) or {})
        api[nid] = {"class_type": ntype, "inputs": {}, "_pos": node.get("pos", [0, 0])}
        # 1) 连线输入
        for inp in node.get("inputs", []) or []:
            lname = inp.get("name")
            lid = inp.get("link")
            if lid is None or lid not in links:
                continue
            l = links[lid]
            api[nid]["inputs"][lname] = [str(l[1]), l[2]]
        # 2) widget 标量输入：按 schema 顺序消费 widgets_values
        wv = list(node.get("widgets_values", []) or [])
        consumed = 0
        for pname, pdef in ins_def.items():
            if pname in api[nid]["inputs"]:
                continue
            if not isinstance(pdef, list) or not pdef:
                continue
            ptype = pdef[0]
            if isinstance(ptype, str) and ptype in LINK_TYPE_TOKENS:
                continue  # 连线类型
            if not wv:
                break
            val = wv.pop(0)
            consumed += 1
            api[nid]["inputs"][pname] = val
            # seed 类 INT 自带 control_after_generate 下拉，多吃一个值
            if ptype == "INT" and re.search(r"seed", pname, re.I) and wv and isinstance(wv[0], str) \
                    and wv[0] in ("fixed", "increment", "decrement", "randomize"):
                wv.pop(0)
        if wv:
            warnings.append(f"节点{nid}({ntype}) 有 {len(wv)} 个未能映射的控件值，请检查参数")
    return api, warnings


# ---------------------------------------------------------------- runs registry

def load_runs():
    return read_json_file(RUNS_FILE, [])


_runs_lock = threading.RLock()


def add_run(run):
    with _runs_lock:
        runs = load_runs()
        runs.insert(0, run)
        write_json_file(RUNS_FILE, runs[:300])


def update_run(prompt_id, **kw):
    with _runs_lock:
        runs = load_runs()
        for r in runs:
            if r.get("prompt_id") == prompt_id:
                r.update(kw)
                break
        write_json_file(RUNS_FILE, runs[:300])


# ---------------------------------------------------------------- obsidian

def vault_name():
    return os.path.basename(SETTINGS["vault_path"].rstrip("\\/"))


def vault_dirs():
    v = SETTINGS["vault_path"]
    return (os.path.join(v, "ComfyAgent", "attachments"),
            os.path.join(v, "ComfyAgent", "notes"),
            os.path.join(v, "ComfyAgent", "workflows"))


def obsidian_uri(relpath):
    q = urllib.parse.quote
    return f"obsidian://open?vault={q(vault_name())}&file={q(relpath)}"


def obsidian_status():
    v = SETTINGS["vault_path"]
    valid = os.path.isdir(v)
    att, notes, wfs = vault_dirs()
    n_notes = len([f for f in os.listdir(notes) if f.endswith(".md")]) if os.path.isdir(notes) else 0
    n_att = len(os.listdir(att)) if os.path.isdir(att) else 0
    return {"path": v, "valid": valid, "is_vault": os.path.isdir(os.path.join(v, ".obsidian")),
            "name": vault_name(), "notes": n_notes, "attachments": n_att}


def vault_unset():
    """vault_path 为空时返回给接口的错误结果：此时 vault_dirs() 全是相对路径，不能据此落盘。"""
    if SETTINGS.get("vault_path", ""):
        return None
    return {"ok": False, "error": "未配置 Obsidian 知识库：请先到「设置」填写 vault 路径"}


def archive_media(paths, title="", note="", tags=None):
    """把 output 里的成果复制进 vault，并生成带元数据的 Markdown 笔记。"""
    err = vault_unset()
    if err:
        return err
    att_dir, notes_dir, _ = vault_dirs()
    for d in (att_dir, notes_dir):
        os.makedirs(d, exist_ok=True)
    copied, metas = [], []
    ts = datetime.now()
    for rel in paths:
        full = resolve_media(rel)
        if not full or not os.path.exists(full):
            continue
        base = safe_name(os.path.splitext(os.path.basename(rel))[0])
        target = os.path.join(att_dir, f"{ts:%Y%m%d_%H%M%S}_{base}{os.path.splitext(full)[1]}")
        shutil.copy2(full, target)
        st = os.stat(full)
        meta = {"path": rel, "name": os.path.basename(rel), "size": st.st_size,
                "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                "att": os.path.basename(target)}
        if full.lower().endswith(".png"):
            pm = png_workflow_meta(full)
            if pm.get("prompt"):
                meta["summary"] = summarize_api_graph(pm["prompt"])
        metas.append(meta)
        copied.append(os.path.basename(target))
    if not copied:
        return {"ok": False, "error": "没有可归档的文件"}
    title = safe_name(title or (metas[0]["name"] if metas else "归档")) or "归档"
    fname = f"{ts:%Y%m%d_%H%M%S}_{title}.md"
    lines = ["---", f"created: {ts:%Y-%m-%d %H:%M}", "source: ComfyAgent",
             "tags: [" + ", ".join(["comfyui"] + (tags or [])) + "]", "---", "",
             f"# {title}", ""]
    for m in metas:
        lines.append(f"![[{m['att']}]]")
        lines.append("")
        lines.append("| 属性 | 值 |")
        lines.append("|---|---|")
        lines.append(f"| 原文件 | {m['path']} |")
        lines.append(f"| 大小 | {human_size(m['size'])} |")
        lines.append(f"| 生成时间 | {m['mtime']} |")
        s = m.get("summary") or {}
        if s:
            for k, lab in (("model", "模型"), ("sampler", "采样器"), ("steps", "步数"), ("cfg", "CFG"),
                           ("seed", "种子"), ("dimensions", "尺寸")):
                if s.get(k) is not None:
                    lines.append(f"| {lab} | {s[k]} |")
            if s.get("prompt"):
                lines.append(f"| 提示词 | {str(s['prompt']).replace('|', '\\|')[:300]} |")
        lines.append("")
    if note:
        lines += ["## 手记", "", note, ""]
    lines.append(f"*归档自 ComfyUI output · {ts:%Y-%m-%d %H:%M}*")
    rel_note = os.path.relpath(os.path.join(notes_dir, fname), SETTINGS["vault_path"]).replace("\\", "/")
    with open(os.path.join(notes_dir, fname), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    log = read_json_file(ARCHIVE_LOG, [])
    log.insert(0, {"note": rel_note, "title": title, "count": len(copied), "time": f"{ts:%Y-%m-%d %H:%M}",
                   "files": copied[:20], "uri": obsidian_uri(rel_note)})
    write_json_file(ARCHIVE_LOG, log[:100])
    return {"ok": True, "note": rel_note, "uri": obsidian_uri(rel_note), "count": len(copied)}


def sync_workflows_to_vault():
    err = vault_unset()
    if err:
        return err
    _, _, wf_dir = vault_dirs()
    os.makedirs(wf_dir, exist_ok=True)
    synced = []
    for wf in list_workflows():
        name = wf.get("name", "workflow")
        md = ["---", f"name: {name}", "source: ComfyAgent 工作流同步",
              f"updated: {wf.get('updated', '')}", "tags: [comfyui, workflow]", "---", "", f"# {name}", "",
              "```json", json.dumps(wf.get("api", {}), ensure_ascii=False, indent=2), "```", ""]
        fn = safe_name(name) + ".md"
        with open(os.path.join(wf_dir, fn), "w", encoding="utf-8") as f:
            f.write("\n".join(md))
        synced.append(fn)
    return {"ok": True, "count": len(synced), "dir": "ComfyAgent/workflows"}


# ---------------------------------------------------------------- hardware monitor

_NVIDIA_SMI = shutil.which("nvidia-smi")
_hw_cache = {"ts": 0, "data": None}


def get_hardware():
    """GPU/内存实时状态：nvidia-smi(利用率/温度/显存) + ComfyUI system_stats(内存)。1.5s 缓存。"""
    now = time.time()
    if _hw_cache["data"] and now - _hw_cache["ts"] < 1.5:
        return _hw_cache["data"]
    out = {"gpu": None, "ram": None, "queue": HUB.state.get("queue_remaining") or 0,
           "comfy_online": COMFY.online}
    try:
        st = COMFY.http("/system_stats", timeout=4)
        sysi = st.get("system", {})
        out["ram"] = {"total": sysi.get("ram_total"), "free": sysi.get("ram_free")}
        dev = (st.get("devices") or [{}])[0]
        out["gpu"] = {"name": dev.get("name"), "vram_total": dev.get("vram_total"),
                      "vram_free": dev.get("vram_free"), "util": None, "temp": None, "source": "torch"}
    except Exception:
        pass
    if _NVIDIA_SMI:
        try:
            r = subprocess.run(
                [_NVIDIA_SMI, "--query-gpu=name,utilization.gpu,temperature.gpu,memory.used,memory.total",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            line = r.stdout.strip().splitlines()[0]
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 5:
                g = {"name": parts[0], "util": float(parts[1]), "temp": float(parts[2]),
                     "vram_used": float(parts[3]) * 1048576, "vram_total": float(parts[4]) * 1048576,
                     "source": "nvidia-smi"}
                out["gpu"] = g
        except Exception:
            pass
    _hw_cache["ts"] = now
    _hw_cache["data"] = out
    return out


# ---------------------------------------------------------------- style SOPs

# 风格 SOP：每个风格 = GLM 增强方向词(direction) + 令牌块(tokens) + 参数覆盖(params)
QUALITY_TAIL = "masterpiece, best quality, ultra detailed, professional color grading, sharp focus, 8k"
STYLE_SOPS = {
    "guoman_epic": {
        "name": "国漫史诗", "emoji": "",
        "desc": "《凡人修仙传》式 3D 国漫，仙侠史诗感",
        "direction": "3D Chinese animation (guoman) like epic xianxia donghua: stylized realistic characters, painterly skin and fabric textures, grand immortal-mountains atmosphere",
        "tokens": "guoman 3d animation style, epic xianxia atmosphere, stylized character design, cinematic wide composition, volumetric god rays, ",
    },
    "guofeng_ink": {
        "name": "国风水墨", "emoji": "",
        "desc": "水墨留白，雾山云海，东方意境",
        "direction": "traditional Chinese ink-wash painting (shui-mo) with generous negative space, misty mountains, subtle color accents on rice paper texture",
        "tokens": "chinese ink wash painting, xieyi brushwork, misty negative space, rice paper texture, muted indigo accents, ",
    },
    "cinematic_film": {
        "name": "电影质感", "emoji": "",
        "desc": "写实电影感，浅景深，专业调色",
        "direction": "cinematic film still: anamorphic lens, shallow depth of field, motivated practical lighting, teal-and-orange professional color grading, filmic grain",
        "tokens": "cinematic film still, anamorphic bokeh, shallow depth of field, dramatic rim lighting, film grain, color graded, ",
    },
    "cyber_neon": {
        "name": "赛博霓虹", "emoji": "",
        "desc": "雨夜霓虹，高对比科幻都市",
        "direction": "cyberpunk aesthetic: rain-soaked neon streets, holographic signage, high contrast cyan-magenta palette, reflective wet surfaces",
        "tokens": "cyberpunk, neon signage glow, rain reflections, cyan and magenta palette, night city haze, ",
    },
    "storybook": {
        "name": "插画绘本", "emoji": "",
        "desc": "温暖童书插画，柔和手绘质感",
        "direction": "warm children's storybook illustration: soft hand-painted textures, gentle rounded shapes, cozy narrative mood",
        "tokens": "storybook illustration, soft hand-painted texture, warm pastel palette, cozy whimsical mood, ",
    },
    "ghibli_warm": {
        "name": "温暖手绘", "emoji": "",
        "desc": "吉卜力式自然光手绘，治愈日常",
        "direction": "hand-drawn animation style inspired by studio ghibli: lush painted backgrounds, natural light, gentle nostalgic warmth",
        "tokens": "ghibli inspired hand-drawn style, lush painted background, cumulus clouds, natural soft light, nostalgic warmth, ",
    },
    "thick_paint": {
        "name": "厚涂油画", "emoji": "",
        "desc": "印象派厚涂笔触，颜料质感",
        "direction": "impressionist oil painting with thick impasto brushstrokes, visible palette-knife texture, rich layered colors",
        "tokens": "thick impasto oil painting, visible brushstrokes, palette knife texture, rich layered pigments, ",
    },
    "figure_3d": {
        "name": "3D 手办", "emoji": "",
        "desc": "收藏级手办渲染，棚拍布光",
        "direction": "collectible 3D figure render: glossy anime-style figurine on a display base, studio softbox lighting, product photography",
        "tokens": "3d collectible figure, glossy anime figurine, studio product lighting, display base, octane render, ",
    },
    "chibi_sticker": {
        "name": "Q版贴纸", "emoji": "",
        "desc": "圆润 Q 版，透明贴纸风",
        "direction": "cute chibi sticker art: oversized head, tiny body, bold clean outline, flat vivid colors, die-cut sticker with white border",
        "tokens": "chibi sticker, big head tiny body, bold clean outline, flat vivid colors, white die-cut border, ",
    },
    "poster_minimal": {
        "name": "极简海报", "emoji": "",
        "desc": "大留白版式，几何图形构成",
        "direction": "minimalist graphic poster: bold geometric shapes, generous empty space, limited 3-color palette, flat design",
        "tokens": "minimalist poster design, bold geometric shapes, generous negative space, limited palette, flat vector look, ",
    },
    "portrait_photo": {
        "name": "写真人像", "emoji": "",
        "desc": "85mm 人像，自然肤色质感",
        "direction": "professional portrait photography: 85mm lens, natural skin texture with pores, soft window light, creamy bokeh background",
        "tokens": "professional portrait photo, 85mm f1.4, natural skin texture, soft window light, creamy bokeh, ",
    },
    "vaporwave": {
        "name": "蒸汽波", "emoji": "",
        "desc": "80 年代复古合成器美学",
        "direction": "vaporwave retro aesthetic: 1980s synthwave sunset grid, chrome text vibes, pastel pink and cyan gradient sky",
        "tokens": "vaporwave aesthetic, retro 80s synthwave, chrome gradients, pink cyan sunset grid, vhs grain, ",
    },
}


def get_style(sid):
    return STYLE_SOPS.get(sid or "", None)


# ---------------------------------------------------------------- prompt enhance (zh -> en)

_ZH_RE = re.compile(r"[\u4e00-\u9fff]")

# MyMemory 直译的高频误修 → Flux 友好词表
_TRANSLATION_FIXES = [
    ("national comedy", "Chinese donghua (guoman) animation"),
    ("national comic", "Chinese donghua animation"),
    ("close-up of the movie", "cinematic close-up"),
    ("movie feeling", "cinematic look"),
    ("the sea of clouds", "a sea of clouds"),
    ("looking back", "glancing back over the shoulder"),
]
_STYLE_BOOST = "cinematic lighting, highly detailed, guoman 3d animation style"


def translate_mymemory(text):
    q = urllib.parse.quote(text)
    url = f"https://api.mymemory.translated.net/get?q={q}&langpair=zh-CN|en"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=12) as r:
        d = json.loads(r.read())
    en = (d.get("responseData") or {}).get("translatedText")
    if not en or "IS AN INVALID" in en.upper() or "MYMEMORY WARNING" in en.upper():
        raise ValueError("myMemory 无译文")
    return en


def polish_english(en):
    low = en
    for bad, good in _TRANSLATION_FIXES:
        low = low.replace(bad, good)
    # 去掉句尾多余的 "and"
    low = re.sub(r",\s*and\s*$", "", low)
    en = low.strip()
    if not en.endswith("."):
        en = en.rstrip(",;")
    return en + ", " + _STYLE_BOOST


def image_to_prompt(path):
    """图生文反推：读图 → 视觉 LLM 生成英文提示词。"""
    full = resolve_media(path)
    if not full or not os.path.isfile(full):
        return {"ok": False, "error": "图片不存在"}
    import base64
    ext = os.path.splitext(full)[1].lower().lstrip(".")
    mime = "jpeg" if ext in ("jpg", "jpeg") else ext
    with open(full, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    data_url = f"data:image/{mime};base64,{b64}"
    key = SETTINGS.get("llm_key") or SETTINGS.get("zhipu_key") or ""
    if not key:
        return {"ok": False, "error": "未配置 API Key（图生文需要视觉模型）"}
    base = (SETTINGS.get("llm_base_url") or LLM_PRESETS.get(SETTINGS.get("llm_provider"), {}).get("base", "")).rstrip("/")
    model = SETTINGS.get("llm_model") or ""
    body = json.dumps({"model": model, "temperature": 0.3, "messages": [
        {"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": data_url}},
            {"type": "text", "text": "Reverse-engineer this image into a detailed English generation prompt (40-90 words): subject, action, environment, lighting, camera, style. Output only the prompt."}]}]}).encode()
    req = urllib.request.Request(base + "/chat/completions", data=body,
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            resp = json.loads(r.read())
        return {"ok": True, "prompt": resp["choices"][0]["message"]["content"].strip()}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:150]
        hint = "当前模型可能不支持视觉输入，可换 glm-4v-flash 或其他视觉型号" if e.code == 400 else detail
        return {"ok": False, "error": f"反推失败：{hint}"}
    except Exception as e:
        return {"ok": False, "error": f"反推失败：{e}"}


def _llm_chat_full(messages, tools=None, temperature=0.3, timeout=60):
    """统一 LLM 通道（完整版）：返回 choices[0].message 对象（含 tool_calls 时 content 可能为 None）。"""
    provider = SETTINGS.get("llm_provider", "zhipu")
    base = (SETTINGS.get("llm_base_url") or LLM_PRESETS.get(provider, {}).get("base", "")).rstrip("/")
    key = SETTINGS.get("llm_key") or SETTINGS.get("zhipu_key") or ""
    model = SETTINGS.get("llm_model") or SETTINGS.get("zhipu_model") or "glm-4-flash"
    if not key:
        raise RuntimeError("未配置 API Key（设置页 → AI 厂商）")
    if not base:
        raise RuntimeError("未配置接口地址（设置页 → AI 厂商）")
    payload = {"model": model, "messages": messages, "temperature": temperature}
    if tools:
        payload["tools"] = tools
    req = urllib.request.Request(base + "/chat/completions", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read())
    return data["choices"][0]["message"]


def _llm_chat(messages, temperature=0.3, timeout=60):
    """统一 LLM 通道：OpenAI 兼容协议，按设置里的厂商/BaseURL/Key/模型调用。"""
    return (_llm_chat_full(messages, temperature=temperature, timeout=timeout).get("content") or "").strip()


def llm_models_fetch(provider, base_url=None, key=None):
    """拉取厂商模型列表（OpenAI 兼容 /models）。失败返回 None。"""
    preset = LLM_PRESETS.get(provider, {})
    base = (base_url or preset.get("base", "")).rstrip("/")
    key = key or SETTINGS.get("llm_key") or SETTINGS.get("zhipu_key") or ""
    if not base:
        return None
    req = urllib.request.Request(base + "/models",
                                 headers={"Authorization": f"Bearer {key}", "User-Agent": "comfyagent"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read())
        ids = [m.get("id") for m in (data.get("data") or []) if m.get("id")]
        return sorted(ids) or None
    except Exception:
        return None


_IMG_FORMULA = ("主体(the subject) → 动作/姿态 → 环境 → 光线 → 镜头/构图 → 艺术风格，"
                "写成一段连贯的自然语言长描述（Flux 的 T5 编码器吃密集描述，不要关键词堆砌）")

_VIDEO_FORMULA = ("一个连续镜头（5 秒内）：主体 → 主体动作/表情变化 → 运镜方式（缓慢推近/横移/固定机位）"
                  " → 环境与光线 → 环境音描述。遵守 h3lite 提示词规范：单一场景、动作幅度小、不写对白。")


def enhance_prompt(text, style_id=None, mode="image"):
    """中文→英文增强（风格感知）。返回 {ok, english, engine, note?}；已是英文则加风格令牌。"""
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "空提示词"}
    style = get_style(style_id)
    if SETTINGS.get("llm_key") or SETTINGS.get("zhipu_key"):
        try:
            formula = _VIDEO_FORMULA if mode == "video" else _IMG_FORMULA
            style_line = f"\n风格方向（务必贯彻）：{style['direction']}" if style else ""
            en = _llm_chat([
                {"role": "system", "content": (
                    f"你是{'视频' if mode == 'video' else '图像'}生成提示词专家。把用户的中文描述翻译并重写为"
                    f"一段 40-90 词的英文提示词。结构公式：{formula}{style_line}\n"
                    "只输出英文提示词本身，不要解释或引号。")},
                {"role": "user", "content": text},
            ])
            if style and style["tokens"].split(",")[0].strip().lower() not in en.lower():
                en = en.rstrip(".") + ", " + style["tokens"].rstrip(", ")
            return {"ok": True, "english": en, "engine": "llm", "style": style_id}
        except Exception as e:
            note = f"LLM 增强失败({e})，用免费翻译兜底"
    else:
        note = None
    try:
        en = polish_english(translate_mymemory(text))
        if style:
            en = en.rstrip(",;") + ", " + style["tokens"].rstrip(", ")
        en = en.rstrip(",") + ", " + QUALITY_TAIL
        return {"ok": True, "english": en, "engine": "mymemory", "note": note, "style": style_id}
    except Exception as e:
        return {"ok": False, "error": f"翻译失败：{e}" + ("；" + note if note else "") + "（将按原文提交）"}




# ---------------- 助手 function calling 工具循环 ----------------
AGENT_TOOLS = [
    {"type": "function", "function": {
        "name": "query_queue",
        "description": "查询 ComfyUI 当前状态：正在执行/排队的任务数、GPU 显存。用户问「状态/队列/现在怎么样」时用。",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "search_gallery",
        "description": "按关键词搜索本地画廊（output 目录）成果文件，返回文件名/类型/时间。用户问「有没有…图/视频」时用。",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "文件名关键词，空字符串=列出最新"},
            "limit": {"type": "integer", "description": "返回条数，默认 8，上限 20"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "read_log",
        "description": "读取应用运行日志（data/app.log）尾部若干行，用于排查错误。",
        "parameters": {"type": "object", "properties": {
            "lines": {"type": "integer", "description": "行数，默认 30，上限 200"}}, "required": []}}},
    {"type": "function", "function": {
        "name": "launcher",
        "description": "操作 ComfyUI 启动器。action=status 只查状态；start/stop/restart 会真实启停 ComfyUI（用户明确要求时才用）。",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["status", "start", "stop", "restart"]}}, "required": ["action"]}}},
    {"type": "function", "function": {
        "name": "submit_generation",
        "description": "提交生成任务到 ComfyUI（会占用 GPU）。仅当用户明确要求生成图片/视频时使用；count 上限 4。",
        "parameters": {"type": "object", "properties": {
            "prompt": {"type": "string", "description": "画面描述（中文即可，会自动增强为英文）"},
            "mode": {"type": "string", "enum": ["image", "video"]},
            "count": {"type": "integer", "description": "张数/条数，默认 1"}},
            "required": ["prompt"]}}},
]


def generate_submit(args):
    """提交生成（图片=Flux / 视频=H3）。中文 prompt 自动增强英文。返回 dict（含 prompt_ids）。"""
    prompt = (args.get("prompt") or "").strip()
    if not prompt:
        return {"ok": False, "error": "prompt is required"}
    mode = args.get("mode", "image")
    count = max(1, min(int(args.get("count") or 1), 4))
    seed = args.get("seed")
    try:
        seed = int(seed) if seed is not None else None
    except (TypeError, ValueError):
        seed = None
    if mode == "video":
        wf = next((w for w in list_workflows() if w.get("id") == "h3-t2v"), None)
        if not wf:
            return {"ok": False, "error": "video workflow not found"}
        return submit_workflow(wf, times=count, seed=seed, overrides={"text": prompt})
    enh = enhance_prompt(prompt)
    if enh.get("ok") and enh.get("english"):
        prompt = enh["english"]
    wf = BUILTIN_WORKFLOWS["Flux 文生图（内置）"]
    return submit_workflow(wf, times=count, seed=seed, overrides={"text": prompt})


def _tool_exec(name, args):
    """执行工具并返回摘要字符串（控制体积，供 LLM 阅读）。"""
    try:
        if name == "query_queue":
            q = COMFY.http("/queue", timeout=5)
            st = COMFY.probe() or {}
            dev = (st.get("devices") or [{}])[0]
            return (f"online={comfy_running()} running={len(q.get('queue_running', []))} "
                    f"pending={len(q.get('queue_pending', []))} "
                    f"vram_total_MB={dev.get('vram_total', 0) // (1 << 20)} "
                    f"vram_free_MB={dev.get('vram_free', 0) // (1 << 20)}")
        if name == "search_gallery":
            q = (args.get("query") or "").lower()
            limit = max(1, min(int(args.get("limit") or 8), 20))
            items = scan_gallery()
            if q:
                items = [i for i in items if q in i.get("name", "").lower() or q in i.get("path", "").lower()]
            if not items:
                return "no results"
            return "; ".join(f"{i.get('name')}|{'video' if i.get('kind') == 'video' else 'image'}|"
                             f"{i.get('mtime') and ''}{i.get('path')}" for i in items[:limit])
        if name == "read_log":
            n = max(1, min(int(args.get("lines") or 30), 200))
            logp = os.path.join(DATA_DIR, "app.log")
            if not os.path.isfile(logp):
                return "(log file not found)"
            with open(logp, "r", encoding="utf-8", errors="replace") as fh:
                tail = fh.readlines()[-n:]
            return "".join(l[-200:] if len(l) > 200 else l for l in tail) or "(empty)"
        if name == "launcher":
            action = args.get("action", "status")
            if action == "status":
                port = _comfy_port()
                return f"comfy_running={comfy_running()} port={port}"
            if action == "stop":
                return str(comfy_stop())
            if action == "start":
                return str(comfy_launch())
            if action == "restart":
                r1 = comfy_stop()
                time.sleep(1)
                return str(r1) + " -> " + str(comfy_launch())
            return "unknown action"
        if name == "submit_generation":
            return str(generate_submit(args))
        return f"unknown tool: {name}"
    except Exception as e:
        return f"tool error: {e}"


AGENT_SYS = (
    "你是 ComfyAgent（本地 AI 创作台）的控制台助手。回答用户关于本机生成状态、画廊成果、日志、ComfyUI 启停的问题时，"
    "必须调用工具获取真实数据，禁止编造。生成类操作只在用户明确要求时执行，count 不超过 4。"
    "工具选择规则：问状态/队列→query_queue；问画廊/成果/找图找视频→search_gallery；问报错/日志→read_log；问 ComfyUI 开关→launcher；明确要生成→submit_generation。"
    "用简短中文回复，把工具返回的关键数字转成人话。"
)


def agent_tool_loop(text, max_rounds=6):
    """function calling 工具循环。厂商不支持 tools（HTTP 400 等）时抛异常由调用方回落。"""
    msgs = [{"role": "system", "content": AGENT_SYS}, {"role": "user", "content": text}]
    trace = []
    for _ in range(max_rounds):
        msg = _llm_chat_full(msgs, tools=AGENT_TOOLS, temperature=0.2, timeout=45)
        calls = msg.get("tool_calls") or []
        if not calls:
            return {"reply": (msg.get("content") or "").strip() or "（无回复）", "tool_trace": trace}
        msgs.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for tc in calls:
            fn = (tc.get("function") or {}).get("name", "")
            try:
                args = json.loads((tc.get("function") or {}).get("arguments") or "{}")
            except Exception:
                args = {}
            result = _tool_exec(fn, args)
            trace.append({"tool": fn, "args": args, "summary": str(result)[:160]})
            msgs.append({"role": "tool", "tool_call_id": tc.get("id"), "content": result})
    return {"reply": "（工具轮次达到上限，以下是目前掌握的信息）\n" + "\n".join(
        f"{t2['tool']}: {t2['summary']}" for t2 in trace), "tool_trace": trace}


def agent_intent_llm(text, bind_note=""):
    """助手意图理解：统一 LLM 通道，输出 JSON 动作。
    bind_note 为 @选择器的显式绑定（模型必须遵守，不得另猜）。"""
    sys_extra = ""
    if bind_note:
        sys_extra += f"\n用户已通过 @ 显式绑定实体（必须原样使用，不要改用其它名称或新建）：{bind_note.strip()}"
    return _llm_chat([
        {"role": "system", "content": (
            "你是 ComfyAgent 控制台助手，把用户中文指令转成 JSON 动作。单个动作用单个对象；需要多步时输出 {\"actions\":[动作1,动作2]}。可用动作："
            '{"run":{"workflow":"名称","times":1,"seed":null,"text":"提示词覆盖"},'
            '{"interrupt":{}},{"clear_queue":{}},{"status":{}},'
            '{"archive":{"count":5,"title":""}},{"open":{"view":"gallery"}}。'
            "只输出一个 JSON 对象，不要多余文字。无法理解则输出 {\"reply\":\"解释原因\"}") + sys_extra},
        {"role": "user", "content": text},
    ], temperature=0.1)


# ---------------------------------------------------------------- 实体解析（确定性优先）

def _levenshtein(a, b, cap=3):
    """编辑距离（带 cap 早退：超 cap 直接返回 cap+1，避免长串 O(n²) 全算）。"""
    la, lb = len(a), len(b)
    if abs(la - lb) > cap:
        return cap + 1
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        best = cur[0]
        for j in range(1, lb + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] != b[j - 1]))
            best = min(best, cur[j])
        if best > cap:
            return cap + 1
        prev = cur
    return prev[lb]


def _entity_index():
    """本机可枚举实体集合：工作流 / 角色 / 风格。返回 [(kind, id, name, obj)]。"""
    out = []
    for w in list_workflows():
        out.append(("workflow", w.get("id") or w.get("name"), w.get("name", ""), w))
    try:
        for c in list_characters():
            out.append(("character", c.get("id"), c.get("name", ""), c))
    except Exception:
        pass
    for sid, s in STYLE_SOPS.items():
        out.append(("style", sid, s.get("name", sid), s))
    return out


def _norm_name(s):
    """实体名归一化：去空格、去括号内容（「（内置）」等后缀不参与纠错）。"""
    return re.sub(r"[（(].*?[)）]", "", (s or "").lower()).replace(" ", "").strip()


def resolve_entity(kind, frag):
    """实体解析：精确 → 前缀 → 子串 → 编辑距离纠错（阈值随长度放宽）。
    返回 (id, name, exact) 或 None。已有实体只在本机枚举集合内收敛，不命中即 None，绝不造新 ID。"""
    frag = (frag or "").strip()
    if not frag:
        return None
    cands = [(i, n) for k, i, n, _ in _entity_index() if k == kind]
    nf = _norm_name(frag)
    exact = [(i, n) for i, n in cands if _norm_name(n) == nf]
    if exact:
        return exact[0][0], exact[0][1], True
    pref = [(i, n) for i, n in cands if _norm_name(n).startswith(nf)]
    if len(pref) == 1:
        return pref[0][0], pref[0][1], False
    sub = [(i, n) for i, n in cands if nf and nf in _norm_name(n)]
    if len(sub) == 1:
        return sub[0][0], sub[0][1], False
    if len(sub) > 1:  # 多子串命中：挑最短名（指称更精确）
        sub.sort(key=lambda x: len(x[1]))
        return sub[0][0], sub[0][1], False
    thr = 1 if len(nf) <= 3 else (2 if len(nf) <= 6 else 3)
    best, bd = None, thr + 1
    for i, n in cands:
        d = _levenshtein(nf, _norm_name(n), cap=thr)
        if d < bd:
            best, bd = (i, n), d
    return (best[0], best[1], False) if best and bd <= thr else None


def find_wf_smart(frag):
    """工作流解析（规则层/校验层共用）：先按 ID 精确，再 resolve_entity 名称纠错。"""
    fl = (frag or "").strip().lower()
    for w in list_workflows():
        if (w.get("id") or "").lower() == fl:
            return w
    r = resolve_entity("workflow", frag)
    if r:
        for w in list_workflows():
            if (w.get("id") or w.get("name")) == r[0] or w.get("name") == r[1]:
                return w
    return None


# ---------------------------------------------------------------- LLM 动作 schema 校验

_ACTION_KEYS = {"run", "interrupt", "clear_queue", "status", "archive", "open", "reply", "actions"}
_OPEN_VIEWS = ("gallery", "obsidian", "editor", "runs", "models", "templates")


def validate_llm_actions(obj):
    """LLM 输出白名单校验 + 实体收敛。合法返回 {"actions":[...]} 或 {"reply":...}；
    非法抛 ValueError（调用方降级为引导话术，不裸抛报错）。
    - 动作键白名单：未知键直接拒绝（防输出格式漂移被静默吞掉）
    - workflow 必须解析到本机已有实体（ID/名称/近似名纠错），解析不了转为提示
    - times/seed/count 数值域约束；view 枚举约束"""
    if not isinstance(obj, dict):
        raise ValueError("输出不是 JSON 对象")
    bad = [k for k in obj if k not in _ACTION_KEYS]
    if bad:
        raise ValueError(f"未知动作键：{bad}")
    if "reply" in obj:
        return obj
    if "actions" in obj:
        if not isinstance(obj["actions"], list) or not obj["actions"] or len(obj["actions"]) > 10:
            raise ValueError("actions 必须是 1-10 个动作的数组")
        out = []
        for a in obj["actions"]:
            if isinstance(a, dict):
                out.extend(validate_llm_actions(a).get("actions", []))
        return {"actions": out} if out else {"reply": "（LLM 未给出有效动作）"}
    acts = []
    if "run" in obj:
        r = obj["run"] or {}
        if not isinstance(r, dict):
            raise ValueError("run 参数不是对象")
        wf = find_wf_smart(str(r.get("workflow", "")))
        if not wf:
            return {"reply": f"没找到工作流「{r.get('workflow')}」。可用："
                    + "、".join(w["name"] for w in list_workflows()[:8])}
        try:
            times = max(1, min(int(r.get("times", 1) or 1), 20))
        except (TypeError, ValueError):
            times = 1
        seed = None
        try:
            seed = int(r["seed"]) if r.get("seed") is not None else None
        except (TypeError, ValueError):
            seed = None
        run = {"run": {"workflow": wf.get("id") or wf.get("name"), "times": times, "seed": seed}}
        if r.get("text") and isinstance(r["text"], str):
            run["run"]["text"] = r["text"]
        acts.append(run)
    for k in ("interrupt", "clear_queue", "status"):
        if k in obj:
            acts.append({k: {}})
    if "archive" in obj:
        try:
            n = max(1, min(int((obj["archive"] or {}).get("count", 5) or 5), 30))
        except (TypeError, ValueError):
            n = 5
        acts.append({"archive": {"count": n}})
    if "open" in obj:
        v = (obj["open"] or {}).get("view", "gallery")
        if v not in _OPEN_VIEWS:
            v = "gallery"
        acts.append({"open": {"view": v}})
    if not acts:
        raise ValueError("没有可执行的动作")
    return {"actions": acts}


def _norm_entities(entities):
    """@选择器传入的显式绑定：按 ID 校验存在性，失效即丢弃。返回 {kind: entity_obj}。"""
    ents = {}
    for e in entities or []:
        if not isinstance(e, dict) or not e.get("id"):
            continue
        kind = e.get("kind")
        if kind == "workflow":
            for w in list_workflows():
                if (w.get("id") or w.get("name")) == e["id"]:
                    ents["workflow"] = w
                    break
        elif kind == "character":
            for c in list_characters():
                if c.get("id") == e["id"]:
                    ents["character"] = c
                    break
        elif kind == "style":
            if e["id"] in STYLE_SOPS:
                ents["style"] = {"id": e["id"], **STYLE_SOPS[e["id"]]}
    return ents


def _inject_char_lora(api_g, char):
    """服务端版角色 LoRA 注入（与创作页同逻辑）：已有 LoRA 节点填值，否则插 LoraLoaderModelOnly。"""
    lora = (char or {}).get("lora")
    if not lora or not isinstance(api_g, dict):
        return api_g
    api_g = json.loads(json.dumps(api_g))
    existing = next((nid for nid, n in api_g.items() if re.search(r"LoraLoader", n.get("class_type", ""))), None)
    if existing:
        api_g[existing]["inputs"]["lora_name"] = lora
        api_g[existing]["inputs"]["strength_model"] = float(char.get("lora_strength") or 0.8)
        return api_g
    src = next((nid for nid, n in api_g.items()
                if n.get("class_type") in ("UNETLoader", "CheckpointLoaderSimple")), None)
    if not src:
        return api_g
    api_g["char_lora"] = {"class_type": "LoraLoaderModelOnly",
                          "inputs": {"lora_name": lora, "strength_model": float(char.get("lora_strength") or 0.8),
                                     "model": [src, 0]}}
    for n in api_g.values():
        for v in n.get("inputs", {}).values():
            if isinstance(v, list) and len(v) == 2 and v[0] == src and v[1] == 0:
                v[0] = "char_lora"
    return api_g


def agent_execute(text, entities=None):
    """规则式指令解析 + 执行。entities 为 @选择器的显式 ID 绑定（优先于名称猜测）。
    返回 {reply, actions}。"""
    t = text.strip()
    acts, reply = [], ""
    ents = _norm_entities(entities)

    m = re.search(r"^跑\s+(.+?)(?:\s*[×xX*]\s*(\d+))?\s*(?:seed\s*=\s*(\d+))?$", t)
    m2 = re.search(r"^(?:运行|执行)\s+(.+?)(?:\s*[×xX*]\s*(\d+))?\s*(?:seed\s*=\s*(\d+))?$", t)
    mm = m or m2
    if mm:
        wf = ents.get("workflow") or find_wf_smart(mm.group(1).strip())
        if not wf:
            reply = f"没找到名称包含「{mm.group(1)}」的工作流。已有：" + "、".join(w["name"] for w in list_workflows()[:10])
        else:
            times = int(mm.group(2) or 1)
            seed = int(mm.group(3)) if mm.group(3) else None
            res = submit_workflow(wf, times=times, seed=seed)
            reply = res.get("msg", "")
            acts.append({"type": "submitted", "prompt_ids": res.get("prompt_ids", [])})
    elif re.match(r"^(状态|status|队列|现在怎么样)", t):
        try:
            q = COMFY.http("/queue", timeout=5)
            st = COMFY.probe() or {}
            dev = (st.get("devices") or [{}])[0]
            reply = (f"ComfyUI 在线。正在执行 {len(q.get('queue_running', []))} 个，"
                     f"排队 {len(q.get('queue_pending', []))} 个。显存 {dev.get('vram_total', 0) // (1 << 20)}MB"
                     f"（空闲 {dev.get('vram_free', 0) // (1 << 20)}MB）。")
        except Exception:
            reply = "ComfyUI 不在线，先启动它（h3_launch.sh）。"
    elif re.search(r"(中断|停止|暂停|停掉)", t):
        try:
            COMFY.http("/interrupt", payload={}, timeout=5)
            reply = "已发送中断指令（只中断当前执行中的任务）。"
        except Exception as e:
            reply = f"中断失败：{e}"
    elif re.search(r"清空(队列)?", t):
        try:
            COMFY.http("/queue", payload={"clear": True}, timeout=5)
            reply = "队列已清空。"
        except Exception as e:
            reply = f"清空失败：{e}"
    elif re.search(r"归档(?:最近)?\s*(\d+)?\s*(张|个|条|个成果)?", t) and "归档" in t:
        n = int(re.search(r"(\d+)", t).group(1)) if re.search(r"(\d+)", t) else 5
        n = min(n, 30)
        items = scan_gallery()[:n]
        r = archive_media([i["path"] for i in items], title=f"最新{n}个成果")
        reply = (f"已把最新 {r.get('count', 0)} 个成果归档到知识库笔记 {r.get('note', '')}。"
                 if r.get("ok") else f"归档失败：{r.get('error')}")
        acts.append({"type": "archive", "uri": r.get("uri")})
    elif re.match(r"^打开\s*(最新|画廊|知识库|工作流|任务)?", t):
        view = {"最新": "gallery", "画廊": "gallery", "知识库": "obsidian", "工作流": "editor", "任务": "runs",
                "模型": "models", "模板": "templates"}.get(
            re.match(r"^打开\s*(最新|画廊|知识库|工作流|任务|模型|模板)?", t).group(1) or "画廊", "gallery")
        acts.append({"type": "open", "view": view})
        reply = f"已切换到{view}。"
    elif re.search(r"^(?:画|生成|来)\s*[:：]\s*(.+)", t) or \
            re.search(r"^(?:画|生成|来)\s*(?:一张|一幅|一个|张|个)\s*(?:图|图片)?\s*[:：]?\s*(.+)", t):
        # 显式生成形态才走规则层：带冒号（画：xxx）或带量词（来一张 xxx）；
        # 其余（画廊里…/来源…/来看看…）落到 LLM 工具循环，由模型判断是否真要生成
        prompt_text = (re.search(r"^(?:画|生成|来)\s*[:：]\s*(.+)", t) or
                       re.search(r"^(?:画|生成|来)\s*(?:一张|一幅|一个|张|个)\s*(?:图|图片)?\s*[:：]?\s*(.+)", t)).group(1).strip()
        size = None
        ms = re.search(r"(\d{3,4})\s*[xX×]\s*(\d{3,4})", prompt_text)
        if ms:
            size = (int(ms.group(1)), int(ms.group(2)))
            prompt_text = prompt_text[:ms.start()].strip()
        # 风格：@显式绑定优先，其次「用国漫史诗画：xxx」文本检测（迭代24）
        style_id = ents["style"]["id"] if "style" in ents else None
        if not style_id:
            for sid, s in STYLE_SOPS.items():
                if s["name"] in prompt_text:
                    style_id = sid
                    prompt_text = prompt_text.replace(s["name"], "").strip("，,：: ")
                    break
        # 角色：@绑定 → 锁定串追加（与创作页同口径，一并增强）
        char = ents.get("character")
        if char and char.get("lock"):
            prompt_text = prompt_text.rstrip("，,. 。") + "，" + char["lock"]
        enh = enhance_prompt_tracked(prompt_text, style_id=style_id)
        if enh.get("ok") and enh.get("english"):
            prompt_text = enh["english"]
        wf = ents.get("workflow") or BUILTIN_WORKFLOWS["Flux 文生图（内置）"]
        overrides = {"text": prompt_text}
        if size:
            overrides.update({"width": size[0], "height": size[1]})
        res = submit_workflow({"name": wf.get("name"), "api": _inject_char_lora(wf.get("api", {}), char)},
                              times=1, seed=None, overrides=overrides)
        reply = res.get("msg", "")
        acts.append({"type": "submitted", "prompt_ids": res.get("prompt_ids", [])})
    else:
        if SETTINGS.get("llm_key") or SETTINGS.get("zhipu_key"):
            bind_note = "".join(f"[已绑定{ {'workflow':'工作流','character':'角色','style':'风格'}.get(k, k)}:{v.get('name', v.get('id'))}] "
                                for k, v in ents.items())
            # 工具循环里的生成工具硬编码 Flux，无法承载显式工作流绑定——有绑定时跳过它，
            # 直接走 LLM JSON 动作路径（那里绑定 ID 会强制压过模型输出）
            if "workflow" not in ents:
                try:
                    r = agent_tool_loop(t + (" " + bind_note if bind_note else ""))
                    if r and r.get("reply"):
                        return {"reply": r["reply"], "actions": acts, "tool_trace": r.get("tool_trace") or []}
                except Exception:
                    pass  # 厂商不支持 tools / 网络失败 → 回落旧意图链路
            try:
                raw = agent_intent_llm(t, bind_note=bind_note)
                raw = raw.strip().strip("`")
                raw = re.sub(r"^json\s*", "", raw)
                obj = json.loads(raw)
                obj = validate_llm_actions(obj)  # 白名单 + 实体收敛；非法抛 ValueError
                if "reply" in obj and "actions" not in obj:
                    reply = obj["reply"]
                elif obj.get("actions"):
                    # @显式绑定的工作流优先级最高：压过 LLM 输出里可能出现的其它名称
                    if "workflow" in ents:
                        wid = ents["workflow"].get("id") or ents["workflow"].get("name")
                        for a in obj["actions"]:
                            if isinstance(a, dict) and "run" in a and isinstance(a["run"], dict):
                                a["run"]["workflow"] = wid
                    return run_action_plan(obj["actions"], t, entities or [])
                else:
                    reply = AGENT_HELP
            except ValueError as e:
                # 输出格式漂移/未知动作：降级为引导话术，不裸抛异常文本
                reply = f"（指令没解析成功：{e}）换个说法试试，或用 @ 直接绑定工作流/角色/风格。" + AGENT_HELP
            except Exception:
                reply = AGENT_HELP
        else:
            reply = AGENT_HELP
    return {"reply": reply, "actions": acts}


def agent_execute_coerce(obj):
    """把（已校验的）动作对象转成实际执行（递归复用规则层动作）。
    返回 {reply, actions, ok}：run 类动作以 prompt_ids 判成败，供动作序列断点判定。"""
    acts, reply, ok = [], "", True
    if isinstance(obj, dict):
        if "reply" in obj:
            return {"reply": str(obj.get("reply", "")), "actions": [], "ok": True}
        if "run" in obj:
            r = obj["run"] or {}
            wf = find_wf_smart(str(r.get("workflow", "")))
            if wf:
                ov = {}
                if r.get("text"):
                    ov["text"] = r["text"]
                res = submit_workflow(wf, times=int(r.get("times", 1) or 1),
                                      seed=r.get("seed"), overrides=ov or None)
                reply = res.get("msg", "")
                pids = res.get("prompt_ids") or []
                ok = bool(pids) or bool(res.get("ok"))
                acts.append({"type": "submitted", "prompt_ids": pids})
            else:
                reply = f"工作流「{r.get('workflow')}」没找到。"
                ok = False
        elif "status" in obj:
            return {**agent_execute("状态"), "ok": True}
        elif "interrupt" in obj:
            return {**agent_execute("中断"), "ok": True}
        elif "clear_queue" in obj:
            return {**agent_execute("清空队列"), "ok": True}
        elif "archive" in obj:
            n = max(1, min(int((obj.get("archive") or {}).get("count", 5) or 5), 30))
            r = agent_execute(f"归档最近 {n} 个")
            return {**r, "ok": bool(r.get("actions"))}
        elif "open" in obj:
            v = (obj.get("open") or {}).get("view", "gallery")
            zh = {"gallery": "画廊", "obsidian": "知识库", "editor": "工作流", "runs": "任务",
                  "models": "模型", "templates": "模板"}.get(v, "画廊")
            return {**agent_execute("打开" + zh), "ok": True}
    if not reply:
        reply = AGENT_HELP
    return {"reply": reply, "actions": acts, "ok": ok}


# ---------------------------------------------------------------- 动作序列计划（断点续跑）

PLAN_FILE = os.path.join(DATA_DIR, "action_plans.json")
_plans_lock = threading.Lock()


def load_plans():
    return read_json_file(PLAN_FILE, [])


def save_plans(lst):
    write_json_file(PLAN_FILE, lst[-50:])  # 只留最近 50 个计划


def _persist_plan(plan):
    """按 id 把计划对象写回磁盘（不依赖列表里的对象引用，断点续跑传进来的 plan 是独立副本）。"""
    with _plans_lock:
        plans = load_plans()
        for i, p in enumerate(plans):
            if p.get("id") == plan.get("id"):
                plans[i] = plan
                break
        else:
            plans.append(plan)
        save_plans(plans)


def run_action_plan(actions, source_text="", entities=None, plan=None):
    """顺序执行动作序列并落盘进度。多步（≥2）才建计划；中途失败保留断点供续跑。
    单步直接执行不落盘（与旧行为一致）。"""
    actions = [a for a in actions if isinstance(a, dict) and a]
    if not actions:
        return {"reply": "（没有可执行的动作）", "actions": []}
    if len(actions) == 1 and plan is None:
        r = agent_execute_coerce(actions[0])
        return {"reply": r.get("reply", ""), "actions": r.get("actions", [])}

    with _plans_lock:
        plans = load_plans()
        if plan is None:
            plan = {"id": f"plan_{int(time.time() * 1000)}", "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "source": (source_text or "")[:200], "actions": actions, "done": 0,
                    "status": "running", "results": [], "last_error": ""}
            plans.append(plan)
        else:  # 断点续跑
            plan["status"] = "running"
            plan["last_error"] = ""
        save_plans(plans)

    start = plan.get("done", 0)
    acts, parts = [], []
    for i in range(start, len(actions)):
        a = actions[i]
        try:
            r = agent_execute_coerce(a)
        except Exception as e:
            r = {"reply": f"步骤异常：{e}", "actions": [], "ok": False}
        plan["results"].append({"idx": i, "reply": (r.get("reply") or "")[:300], "ok": r.get("ok", True)})
        parts.append(r.get("reply", ""))
        acts.extend(r.get("actions", []))
        if r.get("ok") is False:
            # 失败步不算完成：指针停在它前面，续跑时重跑该步
            plan["status"] = "failed"
            plan["last_error"] = (r.get("reply") or "")[:200]
            _persist_plan(plan)
            n = len(actions)
            return {"reply": f"第 {i + 1}/{n} 步失败：{plan['last_error']}\n进度已保存（完成 {i} 步），可点「断点续跑」从中断处继续。",
                    "actions": acts + [{"type": "plan", "plan_id": plan["id"], "status": "failed",
                                        "done": i, "total": n}]}
        plan["done"] = i + 1
        _persist_plan(plan)  # 每步落盘，进程中途被杀也能续
    plan["status"] = "done"
    _persist_plan(plan)
    acts.append({"type": "plan", "plan_id": plan["id"], "status": "done", "done": len(actions), "total": len(actions)})
    return {"reply": "\n".join(p for p in parts if p) or f"已完成全部 {len(actions)} 步。", "actions": acts}


def resume_plan(plan_id):
    """从断点续跑指定计划。"""
    with _plans_lock:
        plans = load_plans()
    plan = next((p for p in plans if p.get("id") == plan_id), None)
    if not plan:
        return {"reply": f"计划 {plan_id} 不存在。", "actions": []}
    if plan.get("status") == "done":
        return {"reply": "该计划已全部完成，无需续跑。", "actions": []}
    return run_action_plan(plan.get("actions", []), plan.get("source", ""), None, plan=plan)


# ---------------------------------------------------------------- 生成反馈记录（采纳信号）

FEEDBACK_FILE = os.path.join(DATA_DIR, "feedback.jsonl")
_fb_lock = threading.Lock()


def _style_of_prompt(prompt):
    """按风格 SOP 首令牌反查（增强后的英文提示词尾部带风格令牌）。"""
    p = (prompt or "").lower()
    for sid, s in STYLE_SOPS.items():
        first = (s.get("tokens") or "").split(",")[0].strip().lower()
        if first and first in p:
            return sid
    return None


def _feedback_params(path):
    """单文件生成参数：PNG 走内嵌工作流元数据，其余按文件名匹配 runs 账本。"""
    full = resolve_media(path) if path else None
    params = {"path": path}
    if full and full.lower().endswith(".png"):
        pm = png_workflow_meta(full)
        if pm.get("prompt"):
            s = summarize_api_graph(pm["prompt"])
            params.update({k: s.get(k) for k in ("model", "sampler", "steps", "cfg", "seed", "prompt")})
            params["style"] = _style_of_prompt(s.get("prompt"))
            return params
    name = os.path.basename(path or "")
    for r in load_runs():
        if name and name[:24] in json.dumps(r.get("graph", {}))[:4000]:
            params["workflow"] = r.get("name")
            params["seed"] = r.get("seed")
            break
    return params


def record_feedback(event, path="", extra=None):
    """追加一条行为事件（jsonl）。事件：adopt_archive / delete / rerun / enhance_ok / enhance_fail。"""
    try:
        rec = {"ts": int(time.time()), "event": event, **(extra or {})}
        if path and event in ("adopt_archive", "delete", "rerun"):
            rec["params"] = _feedback_params(path)
        with _fb_lock:
            os.makedirs(os.path.dirname(FEEDBACK_FILE), exist_ok=True)
            with open(FEEDBACK_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass  # 反馈记录永远不影响主操作


def record_feedback_many(event, paths):
    for p in paths or []:
        record_feedback(event, p)


def feedback_stats():
    """聚合：采纳率 / 按模型 / 重跑率 / 增强成功率。数据源 feedback.jsonl + runs 账本。"""
    events = []
    try:
        with open(FEEDBACK_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        events.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
    except FileNotFoundError:
        pass
    week_ago = time.time() - 7 * 86400
    recent = [e for e in events if e.get("ts", 0) >= week_ago]

    def _count(evs, name):
        return sum(1 for e in evs if e.get("event") == name)

    adopted, deleted = _count(events, "adopt_archive"), _count(events, "delete")
    total_actions = adopted + deleted
    by_model = {}
    for e in events:
        if e.get("event") in ("adopt_archive", "delete") and isinstance(e.get("params"), dict):
            m = e["params"].get("model") or e["params"].get("workflow") or "未知"
            d = by_model.setdefault(m, {"adopted": 0, "deleted": 0})
            d["adopted" if e["event"] == "adopt_archive" else "deleted"] += 1
    enh_ok, enh_fail = _count(events, "enhance_ok"), _count(events, "enhance_fail")
    submissions = len(load_runs())
    reruns = _count(events, "rerun")
    return {
        "total_events": len(events),
        "adopted": adopted, "deleted": deleted,
        "adoption_rate": round(adopted / total_actions, 3) if total_actions else None,
        "by_model": by_model,
        "enhance": {"ok": enh_ok, "fail": enh_fail,
                    "fail_rate": round(enh_fail / (enh_ok + enh_fail), 3) if (enh_ok + enh_fail) else None},
        "rerun": {"count": reruns, "submissions": submissions,
                  "rerun_rate": round(reruns / submissions, 3) if submissions else None},
        "recent_7d": {"adopted": _count(recent, "adopt_archive"), "deleted": _count(recent, "delete"),
                      "rerun": _count(recent, "rerun")},
    }


def enhance_prompt_tracked(text, style_id=None, mode="image"):
    """enhance_prompt 的埋点版：成功率入反馈账本（量化提示词增强解析失败率）。"""
    r = enhance_prompt(text, style_id=style_id, mode=mode)
    record_feedback("enhance_ok" if r.get("ok") else "enhance_fail", "",
                    extra={"engine": r.get("engine", ""), "mode": mode})
    return r


AGENT_HELP = ("我可以：\n"
              "· 「跑 Flux 文生图 ×3」/「运行 xxx seed=42」——提交工作流（名称打错一两个字母也能对上）\n"
              "· 「画：雪夜少女 832x1216」——直接生图；输入 @ 可显式绑定工作流/角色/风格，不用我猜\n"
              "· 「状态 / 中断 / 清空队列」——控制台管理\n"
              "· 「归档最近 10 个」——最新成果写入 Obsidian\n"
              "· 「打开画廊/知识库/工作流/模型/模板」——页面跳转\n"
              "· 多步指令（如「跑两个工作流再归档」）会存成任务，中途失败可断点续跑\n"
              "（设置里填智谱 API Key 后，其它说法我会用 GLM 帮你理解）")


# ---------------------------------------------------------------- prompt submit

def submit_workflow(wf, times=1, seed=None, overrides=None, params=None, client=None):
    """提交工作流到 ComfyUI，返回 {ok, msg, prompt_ids}。支持批量变 seed、参数覆盖与风格参数。"""
    if (client or COMFY).probe() is None:
        return {"ok": False, "error": "ComfyUI 未启动。请到「启动器」页一键启动后再生成。"}
    client = client or COMFY
    api = json.loads(json.dumps(wf.get("api", {})))  # deep copy
    if not api:
        return {"ok": False, "msg": "工作流为空"}
    if params:
        # 风格 SOP 参数：steps → KSampler 系，guidance → Guidance 系
        for nid, node in api.items():
            ct = node.get("class_type", "")
            ins = node.get("inputs", {})
            if "KSampler" in ct and "steps" in params and "steps" in ins:
                ins["steps"] = int(params["steps"])
            if "Guidance" in ct and "guidance" in params and "guidance" in ins:
                ins["guidance"] = float(params["guidance"])
    if overrides:
        applied = 0
        image_name = overrides.pop("__image__", None)
        # 定向注图：{节点id: input 目录文件名}——首尾帧需要分别写不同 LoadImage
        image_map = overrides.pop("__image_map__", None) or {}
        audio_map = overrides.pop("__audio_map__", None) or {}
        # 「text」类覆盖只写第一个命中的文本节点：正向 CLIPTextEncode 约定排在负向之前，
        # 不做限定会把同一段提示词灌进负向编码节点（MOSS 等双编码工作流直接坏档）
        text_applied = False
        for nid, node in api.items():
            ins = node.get("inputs", {})
            ct = node.get("class_type", "")
            for k, v in overrides.items():
                if k == "text":
                    if text_applied:
                        continue
                    if "text" in ins and isinstance(ins["text"], (str, int, float)):
                        ins["text"] = v
                        applied += 1
                        text_applied = True
                    else:
                        # H3 等视频工作流的文本键叫 prompt/caption
                        for alt in ("prompt", "caption"):
                            if alt in ins and isinstance(ins[alt], str):
                                ins[alt] = v
                                applied += 1
                                text_applied = True
                                break
                elif k in ins and isinstance(ins[k], (str, int, float)):
                    ins[k] = v
                    applied += 1
            if image_name:
                # i2v 首帧：只改 LoadImage 的源图选择；first_frame 等连线输入保持不动
                # （i2v 模板里 first_frame 是 ["LoadImage节点", 0] 连线，覆盖会破坏图）
                # 已被 __image_map__ 定向指定的节点不再被整体注入覆盖（首尾帧分别写）
                if ct == "LoadImage" and "image" in ins and nid not in image_map:
                    ins["image"] = image_name
        # 定向注图：只认 LoadImage 节点，避免写坏其它节点的同名输入
        for nid, fname in image_map.items():
            node = api.get(str(nid))
            if node and node.get("class_type") == "LoadImage" and isinstance(fname, str):
                node.setdefault("inputs", {})["image"] = fname
        # 音频参考定向注入（LoadAudio 的键是 audio）
        for nid, aname in audio_map.items():
            node = api.get(str(nid))
            if node and node.get("class_type") == "LoadAudio" and isinstance(aname, str):
                node.setdefault("inputs", {})["audio"] = aname
        if applied == 0 and "text" in overrides:
            # 常见场景：把 text 塞给第一个 CLIPTextEncode
            for nid, node in api.items():
                if node.get("class_type") == "CLIPTextEncode":
                    node["inputs"]["text"] = overrides["text"]
                    break
    # 找 seed 类输入用于随机化
    seed_nodes = []
    for nid, node in api.items():
        for k, v in (node.get("inputs") or {}).items():
            if re.search(r"seed", k, re.I) and isinstance(v, int):
                seed_nodes.append((nid, k))
    prompt_ids = []
    try:
        for i in range(max(1, min(times, 20))):
            if seed_nodes:
                use_seed = seed if seed is not None else random.randint(0, 2 ** 31 - 1)
                if seed is not None and times > 1:
                    use_seed = seed + i
                nid, k = seed_nodes[0]
                api[nid]["inputs"][k] = use_seed
            body = {"prompt": api, "client_id": SETTINGS["client_id"]}
            r = client.http("/prompt", payload=body, timeout=30)
            if "prompt_id" not in r:
                return {"ok": False, "msg": "提交被拒绝：" + json.dumps(r, ensure_ascii=False)[:400]}
            pid = r["prompt_id"]
            prompt_ids.append(pid)
            cur_seed = api[seed_nodes[0][0]]["inputs"][seed_nodes[0][1]] if seed_nodes else None
            add_run({"prompt_id": pid, "name": wf.get("name", "未命名"), "seed": cur_seed,
                     "submitted": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "status": "queued",
                     "graph": json.loads(json.dumps(api))})
        n = len(prompt_ids)
        msg = f"已提交「{wf.get('name')}」×{n}（seed=" + (
            str(seed) if seed is not None else "随机") + "），到「任务」页看进度。"
        return {"ok": True, "msg": msg, "prompt_ids": prompt_ids}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:500]
        return {"ok": False, "msg": f"ComfyUI 拒绝（{e.code}）：{detail}"}
    except Exception as e:
        return {"ok": False, "msg": f"提交失败：{e}（ComfyUI 在线吗？）"}


# ---------------------------------------------------------------- launcher (绘世式启动器)

_comfy_proc = {"handle": None}


def _comfy_port():
    try:
        return urllib.parse.urlparse(SETTINGS.get("comfy_url", "")).port or 8188
    except Exception:
        return 8188


def comfy_running():
    return COMFY.probe() is not None


def comfy_stop():
    if remote_mode():
        return {"ok": False, "error": "远程模式请在云端管理 ComfyUI / Manage ComfyUI on the remote host"}
    """只杀监听 ComfyUI 端口的那个 PID（/T 连子进程），绝不波及其他进程。"""
    port = str(_comfy_port())
    r = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True,
                       timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    pids = set()
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(":" + port) and "LISTENING" in line.upper():
            pids.add(parts[-1])
    if not pids:
        return {"ok": False, "msg": "没找到监听该端口的进程（可能已经停止）"}
    for pid in pids:
        subprocess.run(["taskkill", "/F", "/T", "/PID", pid], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    time.sleep(1.5)
    return {"ok": True, "msg": f"已停止 ComfyUI（PID {', '.join(sorted(pids))}）"}


def comfy_launch():
    if remote_mode():
        return {"ok": False, "error": "远程模式请在云端管理 ComfyUI / Manage ComfyUI on the remote host"}
    if comfy_running():
        return {"ok": False, "msg": "ComfyUI 已在运行，无需重复启动"}
    exe = SETTINGS.get("comfy_python", "")
    cdir = SETTINGS.get("comfy_dir", "")
    if not os.path.isfile(exe):
        return {"ok": False, "msg": f"找不到 Python 解释器：{exe}（到启动器页修改）"}
    if not os.path.isdir(cdir):
        return {"ok": False, "msg": f"ComfyUI 目录不存在：{cdir}（到启动器页修改）"}
    try:
        args = shlex.split(SETTINGS.get("comfy_launch_args", ""))
    except ValueError:
        args = []
    logp = os.path.join(DATA_DIR, "comfy.log")
    lf = open(logp, "a", encoding="utf-8")
    proc = subprocess.Popen([exe, "main.py", *args], cwd=cdir, stdout=lf, stderr=subprocess.STDOUT,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))  # CREATE_NO_WINDOW | NEW_PROCESS_GROUP
    _comfy_proc["handle"] = proc
    return {"ok": True, "msg": f"ComfyUI 启动中（PID {proc.pid}）… 首次加载模型约 1-3 分钟，可到「启动器」页看日志"}


_ai_env_cache = {"ts": 0.0, "data": {}}


def launcher_info():
    cdir = SETTINGS.get("comfy_dir", "")
    models = {}
    for sub in ("checkpoints", "loras", "vae", "upscale_models", "controlnet"):
        p = os.path.join(cdir, "models", sub)
        items, total_size, count = [], 0, 0
        if os.path.isdir(p):
            allf = []
            for f in os.listdir(p):
                fp = os.path.join(p, f)
                if os.path.isfile(fp) and not f.startswith("put_"):
                    allf.append((f, os.path.getsize(fp)))
            allf.sort(key=lambda x: -x[1])
            count = len(allf)
            total_size = sum(s for _, s in allf)
            items = [{"name": n, "size": s} for n, s in allf[:30]]
        models[sub] = {"items": items, "count": count, "size": total_size}
    nodes_dir = os.path.join(cdir, "custom_nodes")
    nodes = []
    if os.path.isdir(nodes_dir):
        nodes = sorted(d for d in os.listdir(nodes_dir)
                       if os.path.isdir(os.path.join(nodes_dir, d)) and not d.startswith(("_", ".")))
    try:
        disk = shutil.disk_usage(SETTINGS.get("output_dir") or BASE_DIR)
        disk_info = {"free": disk.free, "total": disk.total}
    except Exception:
        disk_info = None
    ai_env = {}
    # torch 探测要 fork 解释器 + import（秒级），而启动器页每 4s 轮询本接口——结果缓存 10 分钟
    if time.time() - _ai_env_cache["ts"] > 600:
        try:
            cpy = SETTINGS.get("comfy_python", "")
            if not cpy or not os.path.isfile(cpy):
                # 默认路径不存在（分发到其他机器）时自动探测 ComfyUI 自带解释器
                parent = os.path.dirname(cdir.rstrip("\\/")) if cdir else ""
                for cand in (os.path.join(cdir, "python_embeded", "python.exe"),
                             os.path.join(cdir, "venv", "Scripts", "python.exe"),
                             os.path.join(parent, "python", "python.exe")):
                    if os.path.isfile(cand):
                        cpy = cand
                        break
            if cpy and os.path.isfile(cpy):
                probe = (
                    "import torch, importlib.metadata as im, json\n"
                    "def _v(p):\n"
                    "    try:\n"
                    "        return im.version(p)\n"
                    "    except Exception:\n"
                    "        return ''\n"
                    "print(json.dumps({'torch': torch.__version__, 'triton-windows': _v('triton-windows'), 'sageattention': _v('sageattention')}))\n"
                )
                r = subprocess.run([cpy, "-c", probe], capture_output=True, text=True, timeout=30,
                                   encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if r.returncode == 0 and r.stdout.strip():
                    jlines = [l for l in r.stdout.strip().splitlines() if l.strip().startswith("{")]
                    d = json.loads(jlines[-1])
                    ai_env = {"torch": d.get("torch", ""),
                              "triton-windows": d.get("triton-windows", ""),
                              "sageattention": d.get("sageattention", "")}
        except Exception:
            pass
        _ai_env_cache["ts"] = time.time()
        _ai_env_cache["data"] = ai_env
    else:
        ai_env = _ai_env_cache["data"]
    return {
        "comfy_dir": cdir, "models": models, "nodes": nodes, "disk": disk_info,
        "python_version": sys.version.split()[0], "ffmpeg": bool(FFMPEG),
        "running": comfy_running(), "port": _comfy_port(),
        "ai_env": ai_env,
    }


# ---------------------------------------------------------------- comfyui version maintenance

def comfy_git_info():
    cdir = SETTINGS.get("comfy_dir", "")
    if not os.path.isdir(os.path.join(cdir, ".git")):
        return {"git": False}

    def g(*a, timeout=30):
        return subprocess.run(["git", *a], cwd=cdir, capture_output=True, text=True,
                              timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    head = (g("rev-parse", "--short", "HEAD").stdout or "").strip()
    branch = (g("rev-parse", "--abbrev-ref", "HEAD").stdout or "").strip()
    lines = (g("status", "--porcelain").stdout or "").splitlines()
    dirty_tracked = len([l for l in lines if not l.startswith("??")])
    ui_ver = None
    try:
        ui_ver = COMFY.http("/system_stats", timeout=4).get("system", {}).get("comfyui_version")
    except Exception:
        pass
    return {"git": True, "head": head, "branch": branch, "dirty_tracked": dirty_tracked, "ui_version": ui_ver}


def comfy_check_remote():
    """fetch 远端并计算落后多少个提交。返回 {ok, behind, remote_head, error?}"""
    info = comfy_git_info()
    if not info.get("git"):
        return {"ok": False, "error": "ComfyUI 目录不是 git 仓库"}
    cdir = SETTINGS.get("comfy_dir", "")

    def g(*a, timeout=180):
        return subprocess.run(["git", *a], cwd=cdir, capture_output=True, text=True,
                              timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    ls = g("ls-remote", "origin", "HEAD", timeout=30)
    if ls.returncode != 0:
        return {"ok": False, "error": "无法连接远端（网络问题或被墙）：" + ls.stderr.strip()[:120]}
    remote_sha = (ls.stdout or "").split()[0] if ls.stdout else ""
    f = g("fetch", "origin", "--quiet", timeout=180)
    if f.returncode != 0:
        return {"ok": False, "error": "fetch 失败：" + f.stderr.strip()[:120]}
    cnt = g("rev-list", "--count", f"HEAD..{remote_sha}")
    behind = int(cnt.stdout.strip() or 0) if cnt.returncode == 0 else 0
    return {"ok": True, "behind": behind, "remote_head": remote_sha[:7], **{k: info[k] for k in ("head", "branch", "ui_version")}}


def comfy_do_update():
    if remote_mode():
        return {"ok": False, "error": "远程模式请在云端管理 ComfyUI / Manage ComfyUI on the remote host"}
    """一键更新：stash 本地改动 → ff-only pull → 恢复改动。"""
    info = comfy_git_info()
    if not info.get("git"):
        return {"ok": False, "msg": "ComfyUI 目录不是 git 仓库，无法一键更新"}
    cdir = SETTINGS.get("comfy_dir", "")

    def g(*a, timeout=240):
        return subprocess.run(["git", *a], cwd=cdir, capture_output=True, text=True,
                              timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    stashed = False
    if info.get("dirty_tracked", 0) > 0:
        g("stash", "push", "-q", "-m", "comfyagent-auto-stash")
        stashed = True
    pull = g("pull", "--ff-only", timeout=240)
    if pull.returncode != 0:
        if stashed:
            g("stash", "pop")
        return {"ok": False, "msg": "更新失败（已恢复本地改动）：" + (pull.stderr or pull.stdout).strip()[:200]}
    new_head = (g("rev-parse", "--short", "HEAD").stdout or "").strip()
    popped = ""
    if stashed:
        pop = g("stash", "pop")
        popped = "本地改动已恢复" if pop.returncode == 0 else "注意：本地改动恢复有冲突，在 git stash list 里"
    return {"ok": True, "msg": f"ComfyUI 已更新：{info.get('head')} → {new_head}。{popped}",
            "note": "需要重启 ComfyUI 生效（启动器页可一键重启）", "head": new_head}


# ---------------------------------------------------------------- obsidian vault visualization

def vault_scan():
    """扫描整个 vault：笔记列表 + 字数 + wiki 双链。"""
    v = SETTINGS.get("vault_path", "")
    notes = []
    if not os.path.isdir(v):
        return notes
    for dirpath, dirnames, filenames in os.walk(v):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for fn in filenames:
            if not fn.endswith(".md"):
                continue
            fp = os.path.join(dirpath, fn)
            try:
                st = os.stat(fp)
                with open(fp, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            rel = os.path.relpath(fp, v).replace("\\", "/")
            links = re.findall(r"\[\[([^\]|#]+)", text)
            notes.append({"path": rel, "name": fn[:-3], "mtime": int(st.st_mtime),
                          "words": len(text), "links": [l.strip() for l in links]})
    notes.sort(key=lambda x: -x["mtime"])
    return notes


def vault_note_content(rel):
    v = os.path.abspath(SETTINGS.get("vault_path", ""))
    fp = path_within(v, rel)
    if not fp or not fp.endswith(".md") or not os.path.isfile(fp):
        return None
    with open(fp, encoding="utf-8", errors="replace") as f:
        return f.read(8000)


# ---------------------------------------------------------------- watchdog & auto-resume

_watch = {"last_online": None, "last_restart": 0.0}


def resume_stale_runs():
    """ComfyUI 重启后，把中断的排队/执行中任务按图快照重新提交（同 seed 保证可复现）。"""
    runs = load_runs()
    n = 0
    for r in runs:
        if r.get("status") in ("queued", "running") and r.get("graph"):
            res = submit_workflow({"name": "续跑·" + r.get("name", ""), "api": r["graph"]},
                                  times=1, seed=r.get("seed"))
            if res.get("ok"):
                n += 1
                r["status"] = "superseded"
                r["resumed_as"] = (res.get("prompt_ids") or [None])[0]
    if n:
        write_json_file(RUNS_FILE, runs[:300])
    return n


def watchdog_loop():
    """看门狗：ComfyUI 掉线自动重启；重启成功后自动续跑中断任务。"""
    startup_probed = False
    while True:
        time.sleep(8)
        if remote_mode():
            _watch["last_online"] = None
            continue
        try:
            online = COMFY.probe() is not None
        except Exception:
            online = False
        was = _watch["last_online"]
        if was is None:
            _watch["last_online"] = online
            if not online and not startup_probed and SETTINGS.get("comfy_watchdog", False):
                # 应用启动时 ComfyUI 就不在线 → 直接自动拉起（补盲区）
                startup_probed = True
                _watch["last_restart"] = time.time()
                r = comfy_launch()
                HUB.publish({"type": "watchdog", "data": {"phase": "restart", "ok": r.get("ok"), "msg": r.get("msg", r.get("error", ""))}})
            continue
        if was and not online:
            HUB.publish({"type": "watchdog", "data": {"phase": "down"}})
            time.sleep(10)
            still_down = True
            try:
                still_down = COMFY.probe() is None
            except Exception:
                pass
            if still_down and time.time() - _watch["last_restart"] > 180 and SETTINGS.get("comfy_watchdog", False):
                _watch["last_restart"] = time.time()
                r = comfy_launch()
                HUB.publish({"type": "watchdog", "data": {"phase": "restart", "ok": r.get("ok"), "msg": r.get("msg", r.get("error", ""))}})
                if r.get("ok"):
                    for _ in range(60):  # 最多等 10 分钟上线
                        time.sleep(10)
                        try:
                            if COMFY.probe():
                                break
                        except Exception:
                            pass
                    if not remote_mode() and SETTINGS.get("comfy_autorequeue", True):
                        try:
                            n = resume_stale_runs()
                            HUB.publish({"type": "watchdog", "data": {"phase": "resumed", "count": n}})
                        except Exception:
                            pass
        if not was and online:
            HUB.publish({"type": "watchdog", "data": {"phase": "up"}})
        _watch["last_online"] = online


# ---------------------------------------------------------------- batches (产线批次)

BATCH_DIR = os.path.join(DATA_DIR, "batches")
CHAR_DIR = os.path.join(DATA_DIR, "characters")


def _batch_path(bid):
    return os.path.join(BATCH_DIR, safe_name(bid) + ".json")


def _list_batches():
    out = []
    if os.path.isdir(BATCH_DIR):
        for fn in sorted(os.listdir(BATCH_DIR)):
            if fn.endswith(".json"):
                b = read_json_file(os.path.join(BATCH_DIR, fn), None)
                if b:
                    out.append({"id": b.get("id"), "name": b.get("name"), "created": b.get("created"),
                                "total": len(b.get("items", [])),
                                "done": sum(1 for i in b.get("items", []) if i.get("status") == "success"),
                                "failed": sum(1 for i in b.get("items", []) if i.get("status") == "error")})
    return out


def _load_batch(bid):
    return read_json_file(_batch_path(bid), None)


def _save_batch(b):
    write_text_atomic(_batch_path(b["id"]), json.dumps(b, ensure_ascii=False, indent=1))


def parse_script_text(text):
    """解析分集脚本：提取 ### SHOT编号【画风】 + ```text 块 的逐镜提示词。"""
    items = []
    pattern = re.compile(r"###\s*(\S+?)\s*[【\[]([^】\]]*)[】\]]\s*```[^\n]*\n(.*?)```", re.S)
    for m in pattern.finditer(text or ""):
        shot_id, style_tag, block = m.group(1), m.group(2).strip(), m.group(3).strip()
        items.append({"name": shot_id + (f"·{style_tag}" if style_tag else ""), "prompt": block})
    # 兜底：管道表格行（| SHOT01 | ... |）
    if not items:
        for line in (text or "").splitlines():
            mm = re.match(r"\|\s*(SHOT\w+|\S*E\d+S?\d*\w*)\s*\|", line, re.I)
            if mm and "|" in line[mm.end():]:
                cells = [c.strip() for c in line.strip("|").split("|")]
                items.append({"name": cells[0], "prompt": " / ".join(c for c in cells[1:] if c)})
    return items


def board_client(target):
    if target not in ("local", "cloud"):
        return COMFY
    if (target == "cloud") == remote_mode():
        return COMFY
    url = SETTINGS.get(target + "_comfy_url")
    if not url:
        raise ValueError("请先在启动器配置该连接 / Configure this target in Launcher")
    return ComfyClient(url)


def board_generate(body):
    if body.get("target") not in ("local", "cloud"):
        body = dict(body, target="cloud" if remote_mode() else "local")
    client = board_client(body["target"])
    prompt = (body.get("prompt") or "").strip()
    paths = body.get("images") or []
    if not prompt or len(paths) > 9:
        raise ValueError("需要提示词，最多支持 9 张参考图 / Prompt required, up to 9 references")
    video = body.get("mode") == "video"
    if paths and not video:
        raise ValueError("参考图请选视频模式 / Select video for image references")
    wid = ("h3-ref2v" if len(paths) > 1 else "h3-i2v" if paths else
           "h3-t2v" if video else "builtin-flux")
    wf = next((w for w in list_workflows() if w.get("id") == wid), None)
    if not wf:
        raise ValueError("Missing workflow: " + wid)
    overrides = {"text": prompt}
    if video and wid in ("h3-t2v", "h3-i2v"):
        fp8 = "minimax_h3_fl2va_pruned_fp8_scaled.safetensors"
        model = body.get("model")
        if not model and body["target"] == "cloud":
            info = client.object_info()
            choices = info.get("UNETLoader", {}).get("input", {}).get("required", {}).get("unet_name", [[]])[0]
            if fp8 in choices and "ClipProjLoader" not in info:
                model = fp8
        if model == fp8:
            # Standard H3 uses the full encoder and 20 steps without the four-step LoRA.
            graph = json.loads(json.dumps(wf["api"]))
            graph["1"] = {"class_type": "CLIPLoader", "inputs": {
                "clip_name": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
                "type": "minimax", "device": "default"}}
            graph["2"]["inputs"]["unet_name"] = fp8
            graph.pop("105:201", None)
            graph.pop("3", None)
            graph["7"]["inputs"]["model"] = ["2", 0]
            graph["9"]["inputs"].update(model=["2", 0], steps=20)
            wf = dict(wf, api=graph)
    if body.get("model"):
        overrides["unet_name" if video else "ckpt_name"] = body["model"]
    names = [copy_to_input(path, client=client, cloud=body.get("target") == "cloud")
             for path in paths]
    if not all(names):
        raise ValueError("参考图不可用 / Reference unavailable")
    if len(names) == 1:
        overrides["__image__"] = names[0]
    elif names:
        slots = ref_slots(wf["api"])["image"]
        overrides["__image_map__"] = {slots[i]: name for i, name in enumerate(names, 1)}
        wf = dict(wf, api=prune_ref_graph(wf["api"], len(names), 0))
    result = submit_workflow(wf, times=max(1, min(4, int(body.get("count", 1)))),
                             client=client, overrides=overrides)
    result["endpoint"] = client.base
    return result


def board_result(body):
    client = board_client(body.get("target"))
    pid = body.get("id")
    if client.base != body.get("endpoint") or not isinstance(pid, str) or not re.fullmatch(r"[\w-]{1,80}", pid):
        raise ValueError("连接已改变，请恢复原地址 / Restore original endpoint")
    hist = client.http("/history/" + pid)
    item = hist.get(pid, {}) if isinstance(hist, dict) else {}
    status = item.get("status", {})
    if status.get("status_str") == "error":
        return {"ok": True, "state": "error"}
    if not status.get("completed"):
        return {"ok": True, "state": "queued"}
    outputs = []
    for node in item.get("outputs", {}).values():
        for key in ("images", "videos", "gifs"):
            for info in node.get(key, []):
                if info.get("type", "output") != "output":
                    continue
                name = info["filename"]
                ext = os.path.splitext(name)[1].lower()
                if ext not in MEDIA_EXTS | VIDEO_EXTS:
                    continue
                rel = os.path.join(info.get("subfolder", ""), name).replace(chr(92), "/")
                if body.get("target") == "cloud":
                    rel = f"canvas/{pid}_{len(outputs)}{ext}"
                    dst = resolve_media(rel)
                    if not dst or not os.path.isdir(SETTINGS["output_dir"]):
                        raise ValueError("请设置本机输出目录 / Set a local output directory")
                    if not os.path.isfile(dst):
                        os.makedirs(os.path.dirname(dst), exist_ok=True)
                        query = urllib.parse.urlencode(dict(filename=name, subfolder=info.get("subfolder", ""), type="output"))
                        tmp = dst + "." + uuid.uuid4().hex + ".part"
                        try:
                            with urllib.request.urlopen(client.base + "/view?" + query, timeout=180) as src, open(tmp, "wb") as dest:
                                shutil.copyfileobj(src, dest)
                            os.replace(tmp, dst)
                        finally:
                            if os.path.exists(tmp):
                                os.unlink(tmp)
                if not resolve_media(rel) or not os.path.isfile(resolve_media(rel)):
                    raise ValueError("请检查本机输出目录 / Check local output directory")
                outputs.append(dict(path=rel, kind=kind_of(ext), name=name))
    return {"ok": True, "state": "done" if outputs else "error", "outputs": outputs}


def copy_to_input(src_rel, tag="frame", client=None, cloud=None):
    """把画廊里的图复制进 ComfyUI input 目录（作 i2v 关键帧/参考图）。返回 input 文件名。"""
    full = resolve_media(src_rel)
    if not full or not os.path.isfile(full):
        return None
    if cloud is None:
        cloud = remote_mode()
    if cloud:
        boundary = uuid.uuid4().hex
        name = uuid.uuid4().hex + os.path.splitext(full)[1].lower()
        header = (f'--{boundary}\r\nContent-Disposition: form-data; name="image"; '
                  f'filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n')
        with open(full, "rb") as f:
            data = header.encode() + f.read() + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request((client or COMFY).base + "/upload/image", data=data,
            headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
        with urllib.request.urlopen(req, timeout=600) as response:
            result = json.load(response)
        return "/".join(filter(None, [result.get("subfolder"), result["name"]]))
    cdir = SETTINGS.get("comfy_dir", "")
    input_dir = os.path.join(cdir, "input")
    if not os.path.isdir(input_dir):
        return None
    base = safe_name(os.path.splitext(os.path.basename(src_rel))[0])[:40] or tag
    if client is not None:
        tag = uuid.uuid4().hex[:10]
    name = f"agent_{tag}_{base}{os.path.splitext(full)[1]}"
    dst = os.path.join(input_dir, name)
    shutil.copy2(full, dst)  # 同名覆盖：幂等，重试不产生副本膨胀
    return name



# ---------------------------------------------------------------- 参考生视频（9 图 + 3 音频，对应文中「一图一用途」）

def ref_slots(api):
    """工作流里的参考图/音频槽位：{"image": {1: 节点id}, "audio": {1: 节点id}}。"""
    out = {"image": {}, "audio": {}}
    for nid, n in (api or {}).items():
        for k in (n.get("inputs") or {}):
            m = re.fullmatch(r"ref_image_(\d+)", k)
            if m and isinstance(n["inputs"][k], list):
                out["image"][int(m.group(1))] = str(n["inputs"][k][0])
            m = re.fullmatch(r"ref_audio_(\d+)", k)
            if m and isinstance(n["inputs"][k], list):
                out["audio"][int(m.group(1))] = str(n["inputs"][k][0])
    return out


def prune_ref_graph(api, n_images=0, n_audios=0):
    """只保留前 N 个参考槽并删掉它们的来源节点（占位图/占位音频不进执行图）。"""
    api = json.loads(json.dumps(api or {}))
    slots = ref_slots(api)
    ref_node = next((nid for nid, n in api.items() if n.get("class_type") == "MiniMaxH3ReferenceToVideo"), None)
    if not ref_node:
        return api
    for idx, nid in slots["image"].items():
        if idx > n_images:
            api[ref_node]["inputs"].pop(f"ref_image_{idx}", None)
            if not any(isinstance(v, list) and v[0] == nid for m in api.values() for v in (m.get("inputs") or {}).values()):
                api.pop(nid, None)
    for idx, nid in slots["audio"].items():
        if idx > n_audios:
            api[ref_node]["inputs"].pop(f"ref_audio_{idx}", None)
            if not any(isinstance(v, list) and v[0] == nid for m in api.values() for v in (m.get("inputs") or {}).values()):
                api.pop(nid, None)
    return api


def ref_tag_prompt(prompt, image_labels, audio_labels=()):
    """把参考素材的用途写进提示词（模型读的是 <Picture i> / <Audio j> 标签）。"""
    lines = []
    for i, lab in enumerate(image_labels or [], 1):
        if lab:
            lines.append(f"<Picture {i}> is {lab}.")
    for j, lab in enumerate(audio_labels or [], 1):
        if lab:
            lines.append(f"<Audio {j}> is {lab}.")
    if not lines:
        return prompt
    head = " ".join(lines)
    return (prompt or "").strip() + ("\n\n" if (prompt or "").strip() else "") + head


DIALOGUE_MARKERS = ("说：", "说道", "内心独白", "画外音", "旁白")


def dialogue_stats(prompt):
    """粗估台词：引号内文字算台词；返回 {chars, has_monologue, has_voiceover, has_speech}。"""
    quoted = re.findall(r"[「“\"]([^」”\"]{1,200})[」”\"]", prompt or "")
    chars = sum(len(q) for q in quoted)
    return {"chars": chars, "lines": len(quoted),
            "has_monologue": "内心独白" in (prompt or ""),
            "has_voiceover": "画外音" in (prompt or "") or "旁白" in (prompt or ""),
            "has_speech": bool(re.search(r"说[：:]", prompt or ""))}


def shots_to_srt(items, start_at=0.0):
    """按镜头台词与时长拼 SRT（AI 画不出字，字幕在这里补——对应文中 3.4）。"""
    def fmt(t):
        h, rem = divmod(t, 3600)
        m, s = divmod(rem, 60)
        return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int(round((s - int(s)) * 1000)):03d}"
    cues, t = [], start_at
    for it in items or []:
        dur = float(it.get("gen_secs") or 5)
        quoted = re.findall(r"[「“\"]([^」”\"]{1,200})[」”\"]", it.get("prompt") or "")
        text = " / ".join(q.strip() for q in quoted if q.strip())
        if text:
            cues.append(f"{len(cues) + 1}\n{fmt(t)} --> {fmt(t + dur)}\n{text}\n")
        t += dur
    return "\n".join(cues)


def edit_sheet_md(b):
    """剪辑单：镜头号/时长/台词/类型，直接对着剪映排片（对应文中 3.0 的剪辑单）。"""
    lines = [f"# 剪辑单 · {b.get('name', '')}", "",
             "| # | 镜头 | 类型 | 时长(s) | 台词 | 备注 |", "|---|---|---|---|---|---|"]
    t = 0.0
    for i, it in enumerate(b.get("items", []), 1):
        dur = float(it.get("gen_secs") or 5)
        quoted = re.findall(r"[「“\"]([^」”\"]{1,200})[」”\"]", it.get("prompt") or "")
        text = " / ".join(q.strip() for q in quoted if q.strip()) or "—"
        note = "反应镜头（无台词）" if (it.get("kind") == "reaction") else ""
        if it.get("seed") is not None:
            note = (note + " " if note else "") + f"seed={it['seed']}"
        lines.append(f"| {i} | {it.get('name', '')} | {it.get('kind') or 'dialogue'} | {dur:g} | {text[:40]} | {note} |")
        t += dur
    lines += ["", f"总时长：{round(t, 2)} 秒", "",
              "字幕：用 `GET /api/pipeline/srt?id=<批次>` 导出 SRT 后在剪映里导入。"]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- 出片前门禁（把错误挡在花钱之前）

SEVEN_SECTIONS = ("画风", "镜头", "构图", "人物", "逐秒", "声音", "约束")
# 文中总结的「AI 拍得出来/容易抽卡」场景：命中即提示，不阻断
FILMABILITY_RISKS = [
    (r"手(里|中)?(拿|握|捏|端着|提着)[^，。]{0,4}", "手拿小物容易糊，改成放在桌面/器物上或换成大件"),
    (r"文字|字幕|招牌|标语|海报|logo|LOGO|字母|写着", "画面有文字/招牌时模型写不对字，改成空白招牌或无字设计"),
    (r"镜子|倒影|水面反射|映出", "镜子/倒影极易崩，换成实景或去掉"),
    (r"(两人|三个人|多人|人群)[^，。]{0,8}(交叉|交错|擦肩|穿插)", "人物交叉最容易穿帮，改成一前一后/入画出画"),
    (r"(同时|一边[^，。]{0,6}一边[^，。]{0,6}一边)", "一镜连做多个动作必乱，拆成一镜一两个动作"),
    (r"俯拍[^，。]{0,8}(脸|表情)|航拍[^，。]{0,8}(脸|表情)", "俯拍/航拍看不到脸，表情戏换平视或过肩"),
]

FLF2V_MAP = {"h3-i2v": "h3-flf2v"}
RETRO_DIR = os.path.join(DATA_DIR, "retro")


def _ffprobe_size(path):
    """ffmpeg -i 解析首条视频流尺寸；失败返回 None。"""
    if not FFMPEG or not path or not os.path.isfile(path):
        return None
    try:
        r = subprocess.run([FFMPEG, "-hide_banner", "-i", path], capture_output=True, text=True,
                           timeout=30, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        m = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", r.stderr or "")
        return (int(m.group(1)), int(m.group(2))) if m else None
    except Exception:
        return None


def _frame_ssim(a, b):
    """两图 SSIM（0-1），判断首尾帧机位/构图是否跑偏。失败返回 None。"""
    if not FFMPEG or not (a and b and os.path.isfile(a) and os.path.isfile(b)):
        return None
    try:
        r = subprocess.run([FFMPEG, "-hide_banner", "-i", a, "-i", b,
                            "-lavfi", "ssim", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=60,
                           encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        m = re.findall(r"All:([0-9.]+)", (r.stderr or "") + (r.stdout or ""))
        return round(float(m[-1]), 4) if m else None
    except Exception:
        return None


def wf_supports(wf, input_name):
    """工作流是否含某个输入（如 last_frame）。"""
    for n in (wf or {}).get("api", {}).values():
        if input_name in (n.get("inputs") or {}):
            return True
    return False


def precheck_shot(item, wf=None, lock="", palette=None):
    """单镜头出片前确定性检查。fails 阻断提交（除非强制），warns 只提示——
    对应文章「文字能发现的错不要留到图上」。"""
    fails, warns = [], []
    prompt = (item.get("prompt") or "").strip()
    first, last = item.get("first_frame"), item.get("last_frame")

    if not prompt:
        fails.append({"code": "PROMPT_EMPTY", "msg": "提示词为空"})
    elif len(prompt) < 20:
        warns.append({"code": "PROMPT_SHORT", "msg": f"提示词只有 {len(prompt)} 字，太短容易跑偏"})

    if prompt:
        if "【" in prompt:
            missing = [s for s in SEVEN_SECTIONS if f"【{s}" not in prompt]
            if missing:
                warns.append({"code": "PROMPT_SECTIONS_MISSING",
                              "msg": "七段式缺段：" + "、".join(missing) + "（缺逐秒/约束最影响稳定性）"})
        else:
            warns.append({"code": "PROMPT_NO_STRUCTURE",
                          "msg": "未用七段式（画风/镜头/构图/人物/逐秒/声音/约束），建议套模板"})

    neg = len(re.findall(r"(?:^|[，。；！？\s])(不要|别|勿|禁止)", prompt))
    if neg:
        warns.append({"code": "PROMPT_NEGATION",
                      "msg": f"有 {neg} 处「不要/别」否定表述，常被忽略；改成正面约束（如「画面里只有…」）"})

    hits = 0
    for pat, hint in FILMABILITY_RISKS:
        m = re.search(pat, prompt)
        if m:
            warns.append({"code": "FILMABILITY", "msg": f"易抽卡：{m.group(0)[:16]} → {hint}"})
            hits += 1
            if hits >= 3:
                break

    if last and not first:
        fails.append({"code": "FRAME_FIRST_MISSING", "msg": "只设了尾帧：尾帧必须配首帧（FL2V 两端都要锚定）"})
    if last and wf is not None and not wf_supports(wf, "last_frame"):
        fails.append({"code": "WF_NO_LASTFRAME",
                      "msg": f"工作流「{wf.get('name')}」不支持 last_frame，请改用 H3 首尾帧生视频（FL2V）"})

    frames = {}
    if first and last:
        ffull, lfull = resolve_media(first), resolve_media(last)
        sz = (_ffprobe_size(ffull), _ffprobe_size(lfull))
        frames["sizes"] = [list(s) if s else None for s in sz]
        if sz[0] and sz[1] and sz[0] != sz[1]:
            fails.append({"code": "FRAME_SIZE_MISMATCH",
                          "msg": f"首帧 {sz[0][0]}×{sz[0][1]} 与尾帧 {sz[1][0]}×{sz[1][1]} 不一致，视频会形变"})
        s = _frame_ssim(ffull, lfull)
        frames["ssim"] = s
        if s is not None:
            if s < 0.5:
                warns.append({"code": "FRAME_LAYOUT_DRIFT",
                              "msg": f"首尾帧相似度仅 {s}（<0.5）：机位/构图可能对不上，建议在尾帧上改出首帧"})
            elif s > 0.985:
                warns.append({"code": "FRAME_IDENTICAL",
                              "msg": f"首尾帧相似度 {s}（>0.985）：等于没动，推进/拉远镜头要裁切放大尾帧"})
    elif not FFMPEG:
        warns.append({"code": "NO_FFMPEG", "msg": "未检测到 ffmpeg，跳过首尾帧尺寸/相似度检查"})

    if lock and lock not in prompt:
        warns.append({"code": "CHAR_LOCK_MISSING", "msg": "镜头挂了角色但提示词缺锁定串，人物一致性会掉"})

    # 配色前置：主体/背景亮度差太小 → 转黑白后糊在一起（对应文中「色表转黑白验明暗」）
    if palette is not None:
        sep = value_separation({**palette, **(item.get("palette") or {})})
        if sep < 25:
            warns.append({"code": "PALETTE_LOW_CONTRAST",
                          "msg": f"主体与背景亮度差仅 {sep}（<25）：黑白后分不开，先调配色再画首尾帧"})

    # 台词与时长：文中经验「每 10 字台词约 2 秒」，超了必然口型崩
    if prompt:
        ds = dialogue_stats(prompt)
        secs = float(item.get("gen_secs") or 5)
        budget = secs / 2.0 * 10
        if ds["chars"] > budget * 1.15:
            warns.append({"code": "DIALOGUE_TOO_LONG",
                          "msg": f"台词约 {ds['chars']} 字，{secs:g} 秒只能放约 {int(budget)} 字（每 10 字≈2 秒），删台词或加时长"})
        if ds["chars"] and not any(k in prompt for k in ("内心独白", "画外音", "旁白")) and not re.search(r"说[：:]", prompt):
            warns.append({"code": "DIALOGUE_UNTAGGED",
                          "msg": "有引号台词但没标「说/内心独白/画外音」，模型会让角色张嘴念心里话"})
        if item.get("kind") == "reaction" and ds["chars"]:
            warns.append({"code": "REACTION_HAS_LINES",
                          "msg": "反应镜头不该有台词（只要表情），把台词挪到对白镜头"})
        refs = item.get("refs") or []
        if refs and wf is not None and wf_supports(wf, "ref_image_1"):
            used = [int(m) for m in re.findall(r"<Picture (\d+)>", prompt)]
            if not used:
                warns.append({"code": "REFS_NOT_REFERENCED",
                              "msg": "喂了参考图但提示词没写 <Picture 1> 之类的用途，模型会用错图"})

    return {"fails": fails, "warns": warns, "frames": frames, "ok": not fails}


def resolve_shot_workflow(item, wf):
    """按镜头特征自动选工作流：参考图 → 参考生视频；尾帧 → FL2V；首帧 → i2v；否则沿用。"""
    if item.get("refs") and wf and not wf_supports(wf, "ref_image_1"):
        for w in list_workflows():
            if w.get("id") == REF2V_MAP.get(wf.get("id")) and wf_supports(w, "ref_image_1"):
                return w, True
    if item.get("last_frame") and not wf_supports(wf, "last_frame"):
        for w in list_workflows():
            if w.get("id") == FLF2V_MAP.get(wf.get("id")) and wf_supports(w, "last_frame"):
                return w, True
    return wf, False


REF2V_MAP = {"h3-t2v": "h3-ref2v", "h3-i2v": "h3-ref2v", "h3-flf2v": "h3-ref2v"}


def _image_map_for(wf, first_name=None, last_name=None):
    """按连线找 first_frame/last_frame 的来源 LoadImage 节点，生成定向注图表。"""
    src_first = src_last = None
    for n in (wf or {}).get("api", {}).values():
        ins = n.get("inputs") or {}
        if src_first is None and isinstance(ins.get("first_frame"), list):
            src_first = str(ins["first_frame"][0])
        if src_last is None and isinstance(ins.get("last_frame"), list):
            src_last = str(ins["last_frame"][0])
    m = {}
    if first_name and src_first:
        m[src_first] = first_name
    if last_name and src_last:
        m[src_last] = last_name
    return m


def audit_shot(item, lock=""):
    """LLM 视觉审核（对应文章「提交前另开一个 agent 审核」）：首/尾帧 + 提示词逐条挑错。"""
    key = SETTINGS.get("llm_key") or SETTINGS.get("zhipu_key") or ""
    if not key:
        return {"ok": False, "note": "未配置 API Key，视觉审核不可用（预检仍可离线跑）"}
    import base64
    imgs = []
    for rel in (item.get("first_frame"), item.get("last_frame")):
        full = resolve_media(rel) if rel else None
        if not (full and os.path.isfile(full)):
            continue
        tmp = os.path.join(CACHE_DIR, "audit_" + hashlib.md5(full.encode()).hexdigest()[:10] + ".jpg")
        ok = make_image_thumb(full, tmp) if FFMPEG else False
        src = tmp if ok and os.path.isfile(tmp) else full
        with open(src, "rb") as f:
            imgs.append("data:image/jpeg;base64," + base64.b64encode(f.read()).decode())
    got = "、".join(s for s in SEVEN_SECTIONS if f"【{s}" in (item.get("prompt") or "")) or "无"
    check = (
        "你是审核，只读不改。这个镜头即将提交视频生成，花的是真钱。\n"
        f"提示词：\n{item.get('prompt', '')}\n\n已具备的七段：{got}\n"
        + (f"角色锁定串：{lock}\n" if lock else "")
        + "逐项核对并放大看图：1) 提示词每句与图对得上吗（位置/左右/颜色/人数/道具数量/衣服/表情）；"
          "2) 两张图机位、大小、背景一致吗；3) 动作现实吗、原因写了吗、手放在哪；"
          "4) 模型可能在哪出错（同时动作、凭空出现、走反方向、歧义词、文字、倒影）。\n"
          '只输出 JSON：{"verdict":"通过|不通过","issues":["问题1"]}，issues 每条写清哪张图/哪句话。'
    )
    content = [{"type": "image_url", "image_url": {"url": u}} for u in imgs]
    content.append({"type": "text", "text": check})
    base = (SETTINGS.get("llm_base_url") or LLM_PRESETS.get(SETTINGS.get("llm_provider"), {}).get("base", "")).rstrip("/")
    model = SETTINGS.get("llm_model") or ""
    body = json.dumps({"model": model, "temperature": 0.1,
                       "messages": [{"role": "user", "content": content}]}).encode()
    req = urllib.request.Request(base + "/chat/completions", data=body,
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            resp = json.loads(r.read())
        raw = resp["choices"][0]["message"]["content"].strip()
        obj = json.loads(re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M))
        verdict = "通过" if str(obj.get("verdict", "")).startswith("通过") else "不通过"
        return {"ok": True, "verdict": verdict, "issues": obj.get("issues") or [], "raw": raw[:800]}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:160]
        hint = "（当前模型可能不支持视觉输入，换 glm-4v-flash 等视觉型号）" if e.code == 400 else ""
        return {"ok": False, "note": f"审核失败：{detail}{hint}"}
    except Exception as e:
        return {"ok": False, "note": f"审核失败：{str(e)[:160]}"}


def retro_batch(b):
    """批次复盘：成败、门禁命中、审核结果写成 markdown 沉淀（文章第 8 步）。"""
    items = b.get("items", [])
    ok_n = sum(1 for i in items if i.get("status") == "success")
    code_hits = {}
    for i in items:
        pr = i.get("precheck") or {}
        for w in (pr.get("warns") or []) + (pr.get("fails") or []):
            code_hits[w["code"]] = code_hits.get(w["code"], 0) + 1
    audits = [i.get("audit") for i in items if i.get("audit")]
    passed = sum(1 for a in audits if a.get("verdict") == "通过")
    lines = [
        f"# 产线复盘 · {b.get('name', '')}", "",
        f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"- 镜头数：{len(items)}（成功 {ok_n}，失败 {sum(1 for i in items if i.get('status') == 'error')}，"
        f"拦截 {sum(1 for i in items if i.get('status') == 'blocked')}）",
        f"- GPU 时间：{b.get('gpu_min', 0)} 分钟",
        f"- 视觉审核：{len(audits)} 次，通过 {passed}，不通过 {len(audits) - passed}",
        "", "## 门禁命中", "",
    ]
    lines += [f"- `{c}`：{n} 次" for c, n in sorted(code_hits.items(), key=lambda x: -x[1])] or ["- 无"]
    lines += ["", "## 镜头清单", ""]
    for i, it in enumerate(items, 1):
        pr = it.get("precheck") or {}
        flag = "，".join([w["code"] for w in (pr.get("warns") or [])][:3]) or "-"
        lines.append(f"{i}. {it.get('name', '')}｜{it.get('status', '')}｜命中：{flag}")
    lines += ["", "## 下次改进", "",
              "- 命中 FILMABILITY：改写描述或补首尾帧锚定",
              "- 命中 PROMPT_SECTIONS_MISSING：补齐逐秒与约束段再提交",
              "- 命中 FRAME_LAYOUT_DRIFT：在尾帧上改出首帧，保证机位一致"]
    os.makedirs(RETRO_DIR, exist_ok=True)
    fn = os.path.join(RETRO_DIR, f"{safe_name(b.get('name', 'batch'))}_{datetime.now().strftime('%Y%m%d_%H%M')}.md")
    with open(fn, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return {"ok": True, "path": fn, "code_hits": code_hits}


# ---------------------------------------------------------------- 配色前置（色表 / 黑白验明暗 / 黄金比例草图）

DEFAULT_PALETTE = {"bg": "#2b2b30", "subject": "#e8dfd2", "accent": "#c8553d", "light": "#f0d9a8"}


def hex_to_rgb(v, fallback=(43, 43, 48)):
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", (v or "").strip())
    if not m:
        return fallback
    s = m.group(1)
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def luma_255(rgb):
    """Rec.709 亮度（0-255）：用于「转黑白看主体和背景能不能分开」。"""
    r, g, b = rgb
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def palette_of(b):
    p = dict(DEFAULT_PALETTE)
    if isinstance(b.get("palette"), dict):
        for k in p:
            if b["palette"].get(k):
                p[k] = b["palette"][k]
    return p


def value_separation(pal):
    """主体与背景亮度差（0-255）。<25 黑白后基本糊在一起。"""
    return round(abs(luma_255(hex_to_rgb(pal.get("subject"))) - luma_255(hex_to_rgb(pal.get("bg")))), 1)


def palette_sheet_html(b):
    """色板总表（HTML+SVG，零依赖）：每镜 1920×1080 色块草图 + 38%/62% 参考线 + 黑白对照。"""
    pal = palette_of(b)
    sep = value_separation(pal)
    rows = []
    for idx, it in enumerate(b.get("items", [])):
        shot_pal = {**pal, **(it.get("palette") or {})}
        bg, sub, acc = (hex_to_rgb(shot_pal["bg"]), hex_to_rgb(shot_pal["subject"]),
                        hex_to_rgb(shot_pal["accent"]))
        cx = int(1920 * (0.38 if idx % 2 == 0 else 0.62))  # 主体块交替落在 38%/62%
        gray = lambda c: "#%02x%02x%02x" % (int(luma_255(c)), int(luma_255(c)), int(luma_255(c)))
        name = (it.get("name") or f"#{idx + 1}")[:26]

        def svg(mode, shot_pal=shot_pal, bg=bg, sub=sub, acc=acc, cx=cx, name=name):
            cbg = bg if mode == "c" else gray(bg)
            csub = sub if mode == "c" else gray(sub)
            cacc = acc if mode == "c" else gray(acc)
            return (f'<svg viewBox="0 0 1920 1080" class="sheet" role="img">'
                    f'<rect width="1920" height="1080" fill="{cbg}"/>'
                    f'<rect x="{cx - 170}" y="420" width="340" height="520" rx="18" fill="{csub}"/>'
                    f'<rect x="120" y="840" width="240" height="90" rx="10" fill="{cacc}"/>'
                    f'<line x1="729" y1="0" x2="729" y2="1080" stroke="#00d0ff" stroke-width="4" stroke-dasharray="18 14"/>'
                    f'<line x1="1190" y1="0" x2="1190" y2="1080" stroke="#00d0ff" stroke-width="4" stroke-dasharray="18 14"/>'
                    f'<text x="740" y="60" fill="#00d0ff" font-size="42">38%</text>'
                    f'<text x="1200" y="60" fill="#00d0ff" font-size="42">62%</text>'
                    f'<text x="140" y="120" fill="#fff" font-size="52">{name}</text></svg>')

        rows.append(f'<section class="shot"><h3>{idx + 1}. {name} '
                    f'<span class="muted">生成 {it.get("gen_secs") or 5}s</span></h3>'
                    f'<div class="pair">{svg("c")}{svg("bw")}</div>'
                    f'<p class="muted">主体 {shot_pal["subject"]} / 背景 {shot_pal["bg"]} · 亮度差 {value_separation(shot_pal)}</p>'
                    f'</section>')
    swatches = "".join(f'<div class="sw"><span style="background:{v}"></span><b>{k}</b><code>{v}</code></div>'
                       for k, v in pal.items())
    warn = "" if sep >= 25 else f'<p class="warn">亮度差只有 {sep}（&lt;25）：转黑白后主体和背景分不开，建议拉开明暗</p>'
    return f'''<!doctype html><html lang="zh"><meta charset="utf-8">
<title>色板总表 · {b.get("name", "")}</title>
<style>
 body{{background:#12131a;color:#e7e7ea;font:15px/1.5 -apple-system,"PingFang SC",sans-serif;margin:0;padding:28px}}
 h1{{font-size:20px;margin:0 0 14px}} h3{{font-size:14px;margin:22px 0 8px}}
 .sw{{display:inline-flex;align-items:center;gap:8px;margin-right:18px}}
 .sw span{{width:26px;height:26px;border-radius:6px;display:inline-block;border:1px solid #333}}
 .pair{{display:grid;grid-template-columns:1fr 1fr;gap:12px}}
 .sheet{{width:100%;height:auto;border-radius:10px;border:1px solid #2a2a33}}
 .muted{{color:#9aa0aa;font-size:13px}} .warn{{color:#ffb86b;font-weight:600}}
 code{{color:#9aa0aa}}
</style>
<h1>色板总表 · {b.get("name", "")}</h1><div>{swatches}</div>{warn}
{"".join(rows) or '<p class="muted">该批次还没有镜头</p>'}
</html>'''


# ---------------------------------------------------------------- 节拍对齐（只从原曲测拍点）

def _decode_pcm(path, rate=8000):
    """ffmpeg 解码为 8kHz 单声道 s16le，返回 bytes（够做能量包络）。"""
    if not FFMPEG or not path or not os.path.isfile(path):
        return None
    try:
        r = subprocess.run([FFMPEG, "-v", "error", "-i", path, "-ac", "1", "-ar", str(rate),
                            "-f", "s16le", "-"], capture_output=True, timeout=180,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.stdout if r.returncode == 0 and r.stdout else None
    except Exception:
        return None


def beat_analysis(path, bpm_hint=None, rate=8000, hop=0.02):
    """能量包络 + 自相关估 BPM，再按相位取拍点。对应文中「拍点只从原曲上测」——
    传原始音乐文件，别传已剪过/压制过的成片。"""
    pcm = _decode_pcm(path, rate)
    if not pcm:
        return {"ok": False, "error": "解码失败（文件不存在或不是音频）"}
    import array
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) // 2 * 2])
    n = len(samples)
    duration = n / rate
    if duration < 3:
        return {"ok": False, "error": "音频太短（至少 3 秒）"}
    step = max(1, int(rate * hop))
    frames = [sum(abs(x) for x in samples[i:i + step]) / step for i in range(0, n - step, step)]
    if not frames:
        return {"ok": False, "error": "音频为空"}
    mean = sum(frames) / len(frames)
    env = [max(0.0, f - mean) for f in frames]
    if max(env) <= 0:
        return {"ok": False, "error": "没有可用的能量起伏（纯静音或纯噪声）"}
    lo, hi = int(60 / 200 / hop), int(60 / 60 / hop)
    scores = {}
    for lag in range(max(2, lo), min(hi, len(env) // 2) + 1):
        s = 0.0
        for i in range(len(env) - lag):
            s += env[i] * env[i + lag]
        scores[lag] = s / (len(env) - lag)
    if not scores:
        return {"ok": False, "error": "拍点估计失败"}
    peak = max(scores.values())
    if peak <= 0:
        return {"ok": False, "error": "拍点估计失败"}
    # 倍频歧义：滞后 0.5s 与 1.0s 的相关性可能几乎一样高（拍点同时落在两处）。
    # 取「达到峰值 90% 的最短滞后」——同一段音乐的较快拍才是人耳听到的 BPM。
    best_lag = min(lag for lag, sc in scores.items() if sc >= peak * 0.9)
    best_score = scores[best_lag]
    bpm = 60.0 / (best_lag * hop)
    if bpm_hint:
        try:
            hint = float(bpm_hint)
            if hint > 0:
                for mult in (0.5, 1.0, 2.0):
                    if abs(bpm * mult - hint) < 4:
                        bpm = hint
                        break
        except (TypeError, ValueError):
            pass
    period = 60.0 / bpm
    best_phase, phase_score = 0.0, -1.0
    for k in range(16):
        ph = period * k / 16
        score, t = 0.0, ph
        while t < duration:
            i = int(t / hop)
            if 0 <= i < len(env):
                score += env[i]
            t += period
        if score > phase_score:
            best_phase, phase_score = ph, score
    beats, t = [], best_phase
    while t < duration and len(beats) < 2000:
        beats.append(round(t, 3))
        t += period
    return {"ok": True, "bpm": round(bpm, 1), "beats": beats, "duration": round(duration, 2),
            "period": round(period, 3), "beat_count": len(beats)}


def beat_align(b, audio_path, beats_per_bar=4, bpm_hint=None):
    """镜头时长对齐小节：给出每镜建议生成秒数（取整小节）与落点偏差。"""
    a = beat_analysis(audio_path, bpm_hint)
    if not a.get("ok"):
        return a
    period = a["period"]
    bar = period * beats_per_bar
    total, changes, lines = 0.0, 0, []
    for i, it in enumerate(b.get("items", [])):
        secs = float(it.get("gen_secs") or 5)
        snapped = round(max(1, round(secs / bar)) * bar, 2)
        if abs(snapped - secs) > 0.05:
            changes += 1
        total += snapped
        lines.append({"index": i, "name": it.get("name", ""), "gen_secs": secs, "suggest": snapped,
                      "note": "" if abs(snapped - secs) <= 0.05 else "改到整小节"})
    drift = 0.0
    if a["beats"]:
        near = min(a["beats"], key=lambda x: abs(x - total))
        drift = round(total - near, 3)
    report = {"ok": True, "bpm": a["bpm"], "bar_secs": round(bar, 3), "audio_duration": a["duration"],
              "total_secs": round(total, 2), "drift_vs_beat": drift, "changes": changes, "shots": lines,
              "hint": f"片长 {round(total, 2)}s / 音频 {a['duration']}s；转折对副歌，关键动作落拍点"
                      f"（每小节 {round(bar, 2)}s）"}
    b["beat"] = {"bpm": a["bpm"], "bar_secs": round(bar, 3), "total_secs": round(total, 2),
                 "drift": drift, "ts": datetime.now().strftime("%Y-%m-%d %H:%M")}
    return report


def run_batch(bid, only_index=None, draft=False, force=False):
    b = _load_batch(bid)
    if not b:
        return {"ok": False, "msg": "批次不存在"}
    wf_id = b.get("workflow_id")
    if draft and wf_id in DRAFT_MAP:
        wf_id = DRAFT_MAP[wf_id]  # 草稿快跑：映射到对应 T8 草稿档（同 seed 不可复现，仅选镜用）
    wf = None
    for w in list_workflows():
        if w.get("id") == wf_id:
            wf = w
            break
    if not wf:
        wf = BUILTIN_WORKFLOWS["Flux 文生图（内置）"]
    # 优先级排序：priority=true 的镜头排前面
    indices = list(range(len(b.get("items", []))))
    if only_index is not None:
        indices = [only_index]
    else:
        indices.sort(key=lambda i: (not b["items"][i].get("priority", False), i))
    queued = 0
    blocked = 0
    lock = next((c.get("lock") for c in list_characters() if c.get("id") == b.get("character_id")), "") or ""
    for i in indices:
        item = b["items"][i]
        if only_index is None and item.get("status") == "success":
            continue
        # 尾帧镜头自动升级到 FL2V 工作流
        wf_use, upgraded = resolve_shot_workflow(item, wf)
        if upgraded:
            item["workflow_id"] = wf_use.get("id")
        # 出片前门禁：确定性检查，fail 级阻断（除非 force）
        pre = precheck_shot(item, wf_use, lock, palette_of(b))
        item["precheck"] = {"ok": pre["ok"], "fails": pre["fails"], "warns": pre["warns"],
                            "frames": pre.get("frames") or {},
                            "ts": datetime.now().strftime("%Y-%m-%d %H:%M")}
        if not pre["ok"] and not force:
            item["status"] = "blocked"
            item["error"] = "；".join(f["msg"] for f in pre["fails"])[:200]
            blocked += 1
            continue
        if not pre["ok"] and force:
            item["forced"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        overrides = {"text": item.get("prompt", "")}
        # 参考生视频：参考图/音频逐个复制并按槽位注入，未用槽位剪枝
        refs = [r for r in (item.get("refs") or []) if isinstance(r, dict) and r.get("path")]
        audio_refs = [r for r in (item.get("audio_refs") or []) if isinstance(r, dict) and r.get("path")]
        if refs or audio_refs:
            slots = ref_slots(wf_use.get("api", {}))
            imap2, amap2, labels, alabels = {}, {}, [], []
            for i, r in enumerate(refs[:9], 1):
                nm = copy_to_input(r["path"], tag=f"rf{i}")
                if nm and i in slots["image"]:
                    imap2[slots["image"][i]] = nm
                    labels.append(r.get("label") or "")
            for j, r in enumerate(audio_refs[:3], 1):
                nm = copy_to_input(r["path"], tag=f"ra{j}")
                if nm and j in slots["audio"]:
                    amap2[slots["audio"][j]] = nm
                    alabels.append(r.get("label") or "")
            overrides["text"] = ref_tag_prompt(item.get("prompt", ""), labels, alabels)
            if imap2:
                overrides["__image_map__"] = imap2
            if amap2:
                overrides["__audio_map__"] = amap2
            api_ref = prune_ref_graph(wf_use.get("api", {}), len(imap2), len(amap2))
        else:
            api_ref = wf_use.get("api", {})
        # 竖屏/横屏：H3 节点自带 width/height（步长 32），按批次比例覆盖
        aspect = (b.get("aspect") or "").strip()
        if aspect in ("9:16", "16:9"):
            overrides["width"], overrides["height"] = ((352, 640) if aspect == "9:16" else (640, 352))
        # 首/尾帧：复制进 input 目录，按连线定向注入（两张图不能写进同一个 LoadImage）
        first_name = last_name = None
        if item.get("first_frame"):
            first_name = copy_to_input(item["first_frame"], tag="ff")
            if not first_name:
                item["status"] = "error"
                item["error"] = f"关键帧图无效：{item['first_frame']}"
                continue
        if item.get("last_frame"):
            last_name = copy_to_input(item["last_frame"], tag="lf")
            if not last_name:
                item["status"] = "error"
                item["error"] = f"尾帧图无效：{item['last_frame']}"
                continue
        imap = _image_map_for(wf_use, first_name, last_name)
        if imap:
            overrides["__image_map__"] = imap
        elif first_name:
            overrides["__image__"] = first_name
        res = submit_workflow({"name": f"{b['name']}·{item['name']}", "api": api_ref},
                              times=1, seed=None,
                              overrides=overrides,
                              params=item.get("params"))
        if res.get("ok"):
            item["status"] = "queued"
            item["prompt_id"] = (res.get("prompt_ids") or [None])[0]
            item["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            queued += 1
        else:
            item["status"] = "error"
            item["error"] = (res.get("msg") or "")[:200]
    b["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    _save_batch(b)
    msg = f"已排队 {queued}/{len(b.get('items', []))} 个镜头"
    if blocked:
        msg += f"，{blocked} 个被预检拦截（补齐后重试，或强制提交）"
    return {"ok": True, "msg": msg, "batch": b, "blocked": blocked}


def batch_sync_status():
    """用 ComfyUI history 刷新所有批次里 queued/running 的状态。"""
    try:
        h = COMFY.http("/history?max_items=100", timeout=10)
    except Exception:
        return
    hmap = {}
    for pid, item in (h or {}).items():
        st = (item.get("status") or {}).get("status_str")
        outs = []
        for o in (item.get("outputs") or {}).values():
            for key in ("images", "gifs", "videos"):
                for im in (o.get(key) or []):
                    outs.append(((o.get("subfolder", "") + "/" if o.get("subfolder") else "") + im.get("filename", "")))
        hmap[pid] = (st, outs)
    if not os.path.isdir(BATCH_DIR):
        return
    for fn in os.listdir(BATCH_DIR):
        if not fn.endswith(".json"):
            continue
        b = read_json_file(os.path.join(BATCH_DIR, fn), None)
        if not b:
            continue
        changed = False
        for item in b.get("items", []):
            pid = item.get("prompt_id")
            if pid and pid in hmap and item.get("status") in ("queued", "running", None):
                stt, outs = hmap[pid]
                item["status"] = "success" if stt == "success" else ("error" if stt == "error" else item.get("status"))
                if outs:
                    item["output"] = outs[0]
                if item["status"] == "success":
                    item["completed"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    if item.get("started") and not item.get("duration"):
                        try:
                            stp = datetime.strptime(item["started"], "%Y-%m-%d %H:%M:%S")
                            item["duration"] = round((datetime.now() - stp).total_seconds() / 60, 1)
                        except Exception:
                            pass
                changed = True
                # 失败自动换种子重试（最多 batch_auto_retry 次）
                if item["status"] == "error":
                    max_retry = int(SETTINGS.get("batch_auto_retry", 2))
                    if item.get("retry_count", 0) < max_retry:
                        wf = next((w for w in list_workflows() if w.get("id") == b.get("workflow_id")), BUILTIN_WORKFLOWS["Flux 文生图（内置）"])
                        ov = {"text": item.get("prompt", "")}
                        if item.get("first_frame"):
                            input_name = copy_to_input(item["first_frame"], tag="ff")
                            if input_name:
                                ov["__image__"] = input_name
                        res = submit_workflow({"name": f"{b['name']}·{item['name']}·重试{item.get('retry_count', 0) + 1}", "api": wf["api"]},
                                              times=1, seed=None, overrides=ov, params=item.get("params"))
                        if res.get("ok"):
                            item["retry_count"] = item.get("retry_count", 0) + 1
                            item["status"] = "queued"
                            item["prompt_id"] = (res.get("prompt_ids") or [None])[0]
                            item["started"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            print(f"* batch auto-retry: {item['name']} 第{item['retry_count']}次")
        if changed:
            write_json_file(_batch_path(b.get("id")), b)


# ---------------------------------------------------------------- characters (角色资产库)

def _char_path(cid):
    return os.path.join(CHAR_DIR, safe_name(cid) + ".json")


def list_characters():
    out = []
    if os.path.isdir(CHAR_DIR):
        for fn in sorted(os.listdir(CHAR_DIR)):
            if fn.endswith(".json"):
                c = read_json_file(os.path.join(CHAR_DIR, fn), None)
                if c:
                    out.append(c)
    return out


# ---------------------------------------------------------------- template library (ComfyUI 模板库代理)

TPL_MIRRORS = [
    "https://cdn.jsdelivr.net/gh/Comfy-Org/workflow_templates@main/templates/",
    "https://gcore.jsdelivr.net/gh/Comfy-Org/workflow_templates@main/templates/",
    "https://raw.githubusercontent.com/Comfy-Org/workflow_templates/main/templates/",
]
TPL_INDEX_CACHE = os.path.join(CACHE_DIR, "templates_index.json")
TPL_CACHE = os.path.join(CACHE_DIR, "templates")


def tpl_fetch(rel, timeout=25):
    """从镜像链拉取模板库文件（index/工作流JSON/媒体），24h 磁盘缓存。"""
    rel = rel.lstrip("/")
    if ".." in rel:
        raise RuntimeError("illegal path")
    if not os.path.isdir(TPL_CACHE):
        os.makedirs(TPL_CACHE, exist_ok=True)
    dst = os.path.join(TPL_CACHE, hashlib.sha1(rel.encode()).hexdigest() + "_" + os.path.basename(rel))
    if os.path.isfile(dst) and time.time() - os.path.getmtime(dst) < 86400:
        return dst
    last = "unknown"
    for m in TPL_MIRRORS:
        try:
            req = urllib.request.Request(m + urllib.parse.quote(rel), headers={"User-Agent": "comfyagent"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
            if not data:
                continue
            tmp = dst + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, dst)
            return dst
        except Exception as e:
            last = str(e)
    raise RuntimeError(last)


def tpl_index():
    if os.path.isfile(TPL_INDEX_CACHE) and time.time() - os.path.getmtime(TPL_INDEX_CACHE) < 86400:
        return read_json_file(TPL_INDEX_CACHE, None)
    try:
        p = tpl_fetch("index.json", timeout=30)
        data = read_json_file(p, None)
        if data:
            write_text_atomic(TPL_INDEX_CACHE, json.dumps(data, ensure_ascii=False))
            return data
    except Exception:
        pass
    return read_json_file(TPL_INDEX_CACHE, None)  # 过期缓存兜底


# ---------------------------------------------------------------- models (模型管理)

MODEL_SUBDIRS = ["checkpoints", "diffusion_models", "text_encoders", "vae", "loras",
                 "clip_vision", "clip_projections", "controlnet", "upscale_models", "embeddings"]


def models_root():
    return os.path.join(SETTINGS.get("comfy_dir", ""), "models")


def scan_models():
    """扫描本地 ComfyUI 模型目录：{dir: [{name,size,mtime}]}"""
    root = models_root()
    out = {}
    for d in MODEL_SUBDIRS:
        p = os.path.join(root, d)
        items = []
        if os.path.isdir(p):
            for fn in sorted(os.listdir(p)):
                fp = os.path.join(p, fn)
                if os.path.isfile(fp) and not fn.startswith("put_") and not fn.endswith(".part"):
                    try:
                        st = os.stat(fp)
                        items.append({"name": fn, "size": st.st_size, "mtime": int(st.st_mtime)})
                    except OSError:
                        pass
        out[d] = items
    return out


# 预设套件：清单+下载地址内置（国内直连走 hf-mirror）。url=None 表示随环境提供、无公开下载。
PRESET_SUITES = [
    {
        "id": "scail2",
        "name": "SCAIL-2 角色动画（智谱 Z.AI）",
        "desc": "参考图人物 + 驱动视频 → 角色动画 / 角色替换（Wan2.1 14B，int8 量化 22G 卡可跑）",
        "models": [
            {"name": "wan2.1_14B_SCAIL_2_int8_convrot.safetensors", "dir": "diffusion_models", "size": 16650000000,
             "url": "https://hf-mirror.com/Comfy-Org/SCAIL-2/resolve/main/diffusion_models/wan2.1_14B_SCAIL_2_int8_convrot.safetensors"},
            {"name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "dir": "text_encoders", "size": 6273000000,
             "url": "https://hf-mirror.com/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors"},
            {"name": "sam3.1_multiplex_fp16.safetensors", "dir": "checkpoints", "size": 1745546848,
             "url": "https://hf-mirror.com/Comfy-Org/sam3.1/resolve/main/checkpoints/sam3.1_multiplex_fp16.safetensors"},
            {"name": "Wan2_1_VAE_bf16.safetensors", "dir": "vae", "size": 253806278,
             "url": "https://hf-mirror.com/Kijai/WanVideo_comfy/resolve/main/Wan2_1_VAE_bf16.safetensors"},
            {"name": "lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors", "dir": "loras", "size": 738005744,
             "url": "https://hf-mirror.com/Kijai/WanVideo_comfy/resolve/main/Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors"},
            {"name": "wan2.1_SCAIL_2_DPO_lora_bf16.safetensors", "dir": "loras", "size": 1226936552,
             "url": "https://hf-mirror.com/Comfy-Org/SCAIL-2/resolve/main/loras/wan2.1_SCAIL_2_DPO_lora_bf16.safetensors"},
        ],
    },
    {
        "id": "h3image",
        "name": "MiniMax H3-Image 图片生图（本机 22G 组合）",
        "desc": "文生图/图片编辑/多参考（33.1B DiT）。w4a8 主模型 + qwen3.5_9b 提示词扩展 + qwen3vl_32b 条件编码器（27G，CPU offload）+ VAE；4MP 起步，最佳 16MP",
        "models": [
            {"name": "minimax_h3_image_pruned_w4a8.safetensors", "dir": "diffusion_models", "size": 13479567360,
             "url": "https://hf-mirror.com/Comfy-Org/MiniMax-H3-Image/resolve/main/split_files/diffusion_models/minimax_h3_image_pruned_w4a8.safetensors"},
            {"name": "qwen3.5_9b_w4a8_gptq.safetensors", "dir": "text_encoders", "size": 7881021440,
             "url": "https://hf-mirror.com/Comfy-Org/MiniMax-H3-Image/resolve/main/split_files/text_encoders/qwen3.5_9b_w4a8_gptq.safetensors"},
            {"name": "minimax_h3_image_vae_fp16.safetensors", "dir": "vae", "size": 1256222720,
             "url": "https://hf-mirror.com/Comfy-Org/MiniMax-H3-Image/resolve/main/split_files/vae/minimax_h3_image_vae_fp16.safetensors"},
            {"name": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors", "dir": "text_encoders", "size": 29135687680,
             "url": "https://hf-mirror.com/Comfy-Org/MiniMax-H3-Image/resolve/main/split_files/text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors"},
        ],
    },
    {
        "id": "h3t2v",
        "name": "MiniMax H3 产线（本机内置）",
        "desc": "t2v/i2v 锁脸 · 双 VAE 原生音频 · 随环境提供，无需下载",
        "models": [
            {"name": "minimax_h3_fl2va_pruned_w4a8_mixed.safetensors", "dir": "diffusion_models", "size": 1723713944, "url": None},
            {"name": "MiniMax-H3-FL2VA-Acc-8Step_comfy.safetensors", "dir": "loras", "size": 1723713944, "url": None},
            {"name": "minimax_h3_video_vae_fp16.safetensors", "dir": "vae", "size": 0, "url": None},
            {"name": "minimax_h3_audio_vae_fp32.safetensors", "dir": "vae", "size": 0, "url": None},
            {"name": "qwen3vl_4b_fp8_scaled.safetensors", "dir": "text_encoders", "size": 0, "url": None},
        ],
    },
    {
        "id": "mossimage",
        "name": "MOSS-Image 文生图（OpenMOSS · 2026-10 开源）",
        "desc": "5B 双语文生图（Apache-2.0）：中英长文本渲染、JSON 排版控制、跳层细节锚定；25 步 er_sde/cfg 2.5。三件套可一键下载（int8 主模型 5.4G + qwen3.5 编码器 w4a8 7.3G + Flux2 VAE），另附 edit LoRA（改图）与色深控制 LoRA。需 ComfyUI ≥ 0.42",
        "models": [
            {"name": "moss_image_sft_int8_convrot.safetensors", "dir": "diffusion_models", "size": 5413698958,
             "url": "https://hf-mirror.com/Comfy-Org/MOSS-Image/resolve/main/diffusion_models/moss_image_sft_int8_convrot.safetensors"},
            {"name": "qwen3.5_9b_w4a8_gptq.safetensors", "dir": "text_encoders", "size": 7343591088,
             "url": "https://hf-mirror.com/Comfy-Org/MOSS-Image/resolve/main/text_encoders/qwen3.5_9b_w4a8_gptq.safetensors"},
            {"name": "flux2-vae_small.safetensors", "dir": "vae", "size": 249521340,
             "url": "https://hf-mirror.com/Comfy-Org/MOSS-Image/resolve/main/vae/flux2-vae_small.safetensors"},
            {"name": "moss_image_edit_lora_rank_64_bf16.safetensors", "dir": "loras", "size": 297382216,
             "url": "https://hf-mirror.com/Comfy-Org/MOSS-Image/resolve/main/loras/moss_image_edit_lora_rank_64_bf16.safetensors"},
            {"name": "moss_image_color_depth_control.safetensors", "dir": "loras", "size": 313063368,
             "url": "https://hf-mirror.com/Comfy-Org/MOSS-Image/resolve/main/loras/moss_image_color_depth_control.safetensors"},
        ],
    },
    {
        "id": "flux3klein",
        "name": "FLUX 3 Image Klein（Black Forest Labs · 2026-10 开源）",
        "desc": "5.6B 图像模型（flux-kommunity-license）：原生 4K、文字渲染、边界框排版、多参考图编辑；蒸馏 int8 16 步出图。BFL 仓库 gated——主模型与文本编码器需登录 Hugging Face 接受协议后手动放入 models 目录（VAE 与 MOSS 仓库逐字节相同可一键下载）。需 ComfyUI ≥ 0.42",
        "models": [
            {"name": "flux3-image-klein-int8-convrot.safetensors", "dir": "diffusion_models", "size": 5827874779, "url": None},
            {"name": "qwen3vl_4b_int8_convrot.safetensors", "dir": "text_encoders", "size": 4858559240, "url": None},
            {"name": "flux2-vae.safetensors", "dir": "vae", "size": 336211292,
             "url": "https://hf-mirror.com/Comfy-Org/MOSS-Image/resolve/main/vae/flux2-vae.safetensors"},
        ],
    },
]


class ModelDownloads:
    """模型下载任务：每文件一个后台线程，.part 断点续传，进度在内存（重启后 .part 自动续）。"""

    def __init__(self):
        self.jobs = {}
        self.lock = threading.Lock()

    def start(self, url, ddir, name):
        key = f"{ddir}/{name}"
        with self.lock:
            j = self.jobs.get(key)
            if j and j["status"] == "downloading":
                return j
            if os.path.isfile(os.path.join(models_root(), ddir, name)):
                j = {"key": key, "dir": ddir, "name": name, "status": "done", "done": 1, "total": 1, "error": ""}
            else:
                j = {"key": key, "dir": ddir, "name": name, "url": url, "status": "downloading",
                     "done": 0, "total": 0, "error": "", "t0": time.time()}
            self.jobs[key] = j
        if j["status"] == "downloading":
            threading.Thread(target=self._run, args=(j,), daemon=True).start()
        return j

    @staticmethod
    def _content_length(response):
        value = response.headers.get("Content-Length")
        if value is None:
            return 0  # 未声明长度
        if not value.isdigit() or int(value) <= 0:
            raise ValueError("模型文件长度无效")
        return int(value)

    def _run(self, job):
        dest = os.path.join(models_root(), job["dir"], job["name"])
        part = dest + ".part"
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            done = os.path.getsize(part) if os.path.exists(part) else 0
            with urllib.request.urlopen(urllib.request.Request(job["url"], method="HEAD"), timeout=30) as r:
                total = self._content_length(r)
            job.update(done=done, total=total)
            if total and done > total:
                raise ValueError("本地 .part 超过模型总长度，请移除该临时文件后重试")
            while not total or done < total:
                headers = {"Range": f"bytes={done}-"} if done else {}
                rq = urllib.request.Request(job["url"], headers=headers)
                with urllib.request.urlopen(rq, timeout=120) as r:
                    length = self._content_length(r)
                    if r.status == 206:
                        span = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+|\*)",
                                            r.headers.get("Content-Range", ""), re.I)
                        if not span:
                            raise ValueError("缺少有效的 Content-Range")
                        start, end = int(span[1]), int(span[2])
                        size = total if span[3] == "*" else int(span[3])
                        if start != done or not start <= end < size or (total and size != total):
                            raise ValueError("续传区间或模型总长度不匹配")
                        total, stop = size, end + 1
                    elif r.status == 200:
                        # 源站可能忽略 Range 并返回完整文件，不能追加到旧断点。
                        done = 0
                        total = stop = total or length
                    else:
                        raise ValueError(f"模型下载响应异常 HTTP {r.status}")
                    if length and length != stop - done:
                        raise ValueError("模型响应长度与预期不符")
                    job.update(done=done, total=total)
                    # 先读首块，空响应或连接失败时保留已有断点。
                    buf = r.read(512 * 1024)
                    if not buf:
                        raise ValueError("模型下载返回空数据，请重试")
                    with open(part, "ab" if done else "wb") as f:
                        while buf:
                            if stop and done + len(buf) > stop:
                                raise ValueError("下载数据超过预期长度")
                            f.write(buf)
                            done += len(buf)
                            job["done"] = done
                            buf = r.read(512 * 1024)
                    if stop and done != stop:
                        raise ValueError("模型下载不完整，请重试")
                    if not total:  # 完整 200 响应未声明长度，以 EOF 为准
                        job["total"] = total = done
            os.replace(part, dest)
            job["status"] = "done"
        except Exception as e:
            job["status"] = "error"
            job["error"] = str(e)[:200]

    def list(self):
        return [dict(v) for v in self.jobs.values()]


MDL = ModelDownloads()


def check_missing_models(api_g):
    """对照本地 models 目录，检查执行图引用的模型文件是否存在。"""
    local = set()
    root = models_root()
    for d in MODEL_SUBDIRS:
        p = os.path.join(root, d)
        if os.path.isdir(p):
            for fn in os.listdir(p):
                if os.path.isfile(os.path.join(p, fn)):
                    local.add(fn.lower())
    _LOADER_MAP = {
        "UNETLoader": ("unet_name", "diffusion_models"),
        "CheckpointLoaderSimple": ("ckpt_name", "checkpoints"),
        "CheckpointLoader": ("ckpt_name", "checkpoints"),
        "VAELoader": ("vae_name", "vae"),
        "CLIPLoader": ("clip_name", "text_encoders"),
        "DualCLIPLoader": ("clip_name", "text_encoders"),
        "CLIPVisionLoader": ("clip_name", "clip_vision"),
        "LoraLoader": ("lora_name", "loras"),
        "LoraLoaderModelOnly": ("lora_name", "loras"),
        "ControlNetLoader": ("control_net_name", "controlnet"),
        "UpscaleModelLoader": ("model_name", "upscale_models"),
    }
    missing = []
    for nid, n in (api_g or {}).items():
        mapping = _LOADER_MAP.get(n.get("class_type", ""))
        if not mapping:
            continue
        pname, pdir = mapping
        v = (n.get("inputs") or {}).get(pname)
        if isinstance(v, str) and v and os.path.basename(v).lower() not in local:
            missing.append({"node": nid, "param": pname, "file": v, "dir": pdir})
    return missing


# ---------------------------------------------------------------- scenes (场景库)

SCENE_DIR = os.path.join(DATA_DIR, "scenes")


def list_scenes():
    out = []
    if os.path.isdir(SCENE_DIR):
        for fn in sorted(os.listdir(SCENE_DIR)):
            if fn.endswith(".json"):
                s = read_json_file(os.path.join(SCENE_DIR, fn), None)
                if s:
                    out.append(s)
    return out


# ---------------------------------------------------------------- episodes (集数聚合)

def batch_episodes():
    """按批次名前缀提取集数聚合。"""
    eps = {}
    for b in _list_batches():
        bid_full = _load_batch(b["id"])
        if not bid_full:
            continue
        ep_key = b["name"].split("_")[0].split("·")[0].strip() or "未分组"
        if ep_key not in eps:
            eps[ep_key] = {"name": ep_key, "batches": [], "total": 0, "done": 0, "failed": 0,
                           "gpu_minutes": 0.0, "outputs": []}
        for item in bid_full.get("items", []):
            eps[ep_key]["total"] += 1
            if item.get("status") == "success":
                eps[ep_key]["done"] += 1
                if item.get("duration"):
                    eps[ep_key]["gpu_minutes"] += item["duration"]
                if item.get("output"):
                    eps[ep_key]["outputs"].append(item["output"])
            elif item.get("status") == "error":
                eps[ep_key]["failed"] += 1
        eps[ep_key]["batches"].append(b["id"])
    return sorted(eps.values(), key=lambda x: -x["total"])


# ---------------------------------------------------------------- audio assets

AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".aac", ".m4a"}


def scan_audio_assets():
    """扫描 output 目录及子目录中的音频文件。"""
    root = SETTINGS.get("output_dir", "")
    out = []
    if not os.path.isdir(root):
        return out
    for dp, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            if os.path.splitext(f)[1].lower() in AUDIO_EXTS:
                fp = os.path.join(dp, f)
                try:
                    st = os.stat(fp)
                    out.append({"path": os.path.relpath(fp, root).replace("\\", "/"),
                                "name": f, "size": st.st_size, "mtime": int(st.st_mtime)})
                except OSError:
                    pass
    out.sort(key=lambda x: -x["mtime"])
    return out


# ---------------------------------------------------------------- style induction

def induce_style_from_images(paths):
    """多张图 → GLM 视觉归纳共同风格关键词。"""
    import base64
    key = SETTINGS.get("llm_key") or SETTINGS.get("zhipu_key") or ""
    if not key:
        return {"ok": False, "error": "未配置 API Key"}
    base = (SETTINGS.get("llm_base_url") or LLM_PRESETS.get(SETTINGS.get("llm_provider"), {}).get("base", "")).rstrip("/")
    model = SETTINGS.get("llm_model") or ""
    content = [{"type": "text", "text": "分析这些图片的共同视觉风格。输出一段 30-60 词的英文风格描述（style tokens），可直接用作生成提示词的风格后缀。只输出风格描述。"}]
    for p in paths[:4]:
        full = resolve_media(p)
        if not full or not os.path.isfile(full):
            continue
        ext = os.path.splitext(full)[1].lower().lstrip(".")
        mime = "jpeg" if ext in ("jpg", "jpeg") else ext
        with open(full, "rb") as f:
            b64 = base64.b64encode(f.read()).decode()
        content.append({"type": "image_url", "image_url": {"url": f"data:image/{mime};base64,{b64}"}})
    if len(content) < 2:
        return {"ok": False, "error": "没有有效图片"}
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": content}], "max_tokens": 200}).encode()
    req = urllib.request.Request(base + "/chat/completions", data=body,
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        resp = json.loads(r.read())
    return {"ok": True, "style": resp["choices"][0]["message"]["content"].strip()}


# ---------------------------------------------------------------- subtitle burn

def burn_subtitles(video_path, srt_path, out_path):
    """ffmpeg srt 字幕烧入。"""
    srt_esc = srt_path.replace("\\", "/").replace(":", r"\:").replace("'", "\'")
    r = subprocess.run([FFMPEG, "-v", "error", "-i", video_path,
                        "-vf", f"subtitles='{srt_esc}':force_style='FontSize=18,PrimaryColour=&H00FFFFFF,OutlineColour=&H80000000,BorderStyle=3,Outline=1'",
                        "-c:a", "copy", "-y", out_path],
                       capture_output=True, text=True, timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.returncode == 0


# ---------------------------------------------------------------- HTTP handler

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ComfyAgent/1.0"

    def log_message(self, fmt, *args):
        sys.stdout.write("[%s] %s\n" % (datetime.now().strftime("%H:%M:%S"), fmt % args))
        sys.stdout.flush()

    # ---- helpers
    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        self._raw_body = raw  # multipart 透传等二进制场景复用，避免二次读 socket
        if (self.headers.get("Content-Type") or "").startswith("multipart/"):
            return {}
        try:
            return json.loads(raw)
        except Exception:
            return {}

    def send_file(self, path, mime, ranges=None, download_name=None):
        try:
            size = os.path.getsize(path)
        except OSError:
            self.send_json({"ok": False, "error": "file missing"}, 404)
            return
        f = open(path, "rb")
        start, end = 0, size - 1
        code = 200
        if ranges:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", ranges)
            if m and (m.group(1) or m.group(2)):
                if m.group(1):
                    start = int(m.group(1))
                    end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                else:
                    length = int(m.group(2))
                    start = max(0, size - length) if length else size
                if start >= size or start > end:
                    f.close()
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                code = 206
        clen = end - start + 1
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(clen))
        # 本地静态资源：禁止缓存，保证更新后前端立即生效
        self.send_header("Cache-Control", "no-store")
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if download_name:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" +
                             urllib.parse.quote(download_name))
        self.end_headers()
        try:
            f.seek(start)
            remaining = clen
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)
        finally:
            f.close()

    # ---- routing
    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_DELETE(self):
        self.route("DELETE")

    def route(self, method):
        try:
            u = urllib.parse.urlparse(self.path)
            path, q = u.path, dict(urllib.parse.parse_qsl(u.query))
            body = self.read_body() if method == "POST" else {}

            if path.startswith("/api/"):
                return self.api(method, path, q, body)
            if method != "GET":
                return self.send_json({"ok": False, "error": "bad method"}, 405)
            # 静态文件
            if path in ("/", "/index.html"):
                return self.send_file(os.path.join(STATIC_DIR, "index.html"), "text/html; charset=utf-8")
            fp = path_within(STATIC_DIR, urllib.parse.unquote(path).lstrip("/"))
            if not fp or not os.path.isfile(fp):
                return self.send_json({"ok": False, "error": "not found"}, 404)
            mime = mimetypes.guess_type(fp)[0] or "application/octet-stream"
            if fp.endswith(".js"):
                mime = "text/javascript"
            return self.send_file(fp, mime, ranges=self.headers.get("Range"))
        except (ConnectionResetError, BrokenPipeError):
            pass
        except Exception as e:
            traceback.print_exc()
            try:
                self.send_json({"ok": False, "error": str(e)}, 500)
            except Exception:
                pass

    def api(self, method, path, q, body):
        global COMFY
        # ---- 设置/状态
        if path == "/api/settings" and method == "GET":
            s = dict(SETTINGS)
            s["has_zhipu_key"] = bool(s.get("zhipu_key"))
            s["has_llm_key"] = bool(s.get("llm_key") or s.get("zhipu_key"))
            s.pop("zhipu_key", None)
            s.pop("llm_key", None)
            s.pop("gitee_token", None)
            s.pop("client_id", None)
            s["remote_gpu"] = remote_mode()
            return self.send_json({"ok": True, "settings": s})
        if path in ("/api/settings", "/api/comfy/test") and method == "POST":
            try:
                url = body.get("comfy_url", SETTINGS["comfy_url"]).strip().rstrip("/")
                parsed = urllib.parse.urlsplit(url)
                if (parsed.scheme not in ("http", "https") or not parsed.hostname or
                        parsed.username is not None or parsed.query or parsed.fragment or parsed.port == 0):
                    raise ValueError
            except (AttributeError, ValueError):
                return self.send_json({"ok": False, "error": "请输入 HTTP(S) 服务地址 / Invalid ComfyUI URL"}, 400)
            if path == "/api/comfy/test":
                stats = ComfyClient(url).probe()
                valid = isinstance(stats, dict) and isinstance(stats.get("devices"), list)
                return self.send_json({"ok": valid, "comfy_online": valid, "system_stats": stats if valid else None})
            body["comfy_url"] = url
        if path == "/api/settings" and method == "POST":
            # gitee_repo/gitee_token 内置不外露；zhipu_key/llm_key/gitee_token 走下方专用分支
            if "remote_gpu" in body:
                SETTINGS["cloud_comfy_url" if remote_mode() else "local_comfy_url"] = SETTINGS["comfy_url"]
                SETTINGS["remote_gpu"] = bool(body["remote_gpu"]) or parsed.hostname not in ("localhost", "127.0.0.1", "::1")
                SETTINGS["cloud_comfy_url" if SETTINGS["remote_gpu"] else "local_comfy_url"] = url
            for k in ("port", "comfy_url", "output_dir", "vault_path",
                      "comfy_dir", "comfy_python", "comfy_launch_args",
                      "llm_provider", "llm_base_url", "llm_model",
                      "comfy_watchdog", "comfy_autorequeue", "batch_auto_retry", "lan_access"):
                if k in body:
                    SETTINGS[k] = body[k]
            if body.get("zhipu_key"):
                SETTINGS["zhipu_key"] = body["zhipu_key"]
            if body.get("gitee_token"):
                SETTINGS["gitee_token"] = body["gitee_token"]
            if body.get("llm_key"):
                SETTINGS["llm_key"] = body["llm_key"]
            save_settings(SETTINGS)
            if COMFY is None or COMFY.base != SETTINGS["comfy_url"].rstrip("/"):
                COMFY = ComfyClient(SETTINGS["comfy_url"])
            _gallery_cache["ts"] = 0
            return self.send_json({"ok": True, "msg": "已保存（端口改动需重启服务）"})

        if path == "/api/status":
            st = COMFY.probe()
            gal = scan_gallery()
            version = "3.1.0"
            try:
                version = open(os.path.join(BASE_DIR, "VERSION"), encoding="utf-8").read().strip() or version
            except Exception:
                pass
            return self.send_json({"ok": True, "comfy_online": st is not None, "system_stats": st,
                                   "media_count": len(gal), "latest_mtime": gal[0]["mtime"] if gal else 0,
                                   "ws_state": HUB.state, "ffmpeg": bool(FFMPEG), "version": f"v{version}"})
        if path == "/api/logs":
            try:
                logp = os.path.join(DATA_DIR, "app.log")
                with open(logp, encoding="utf-8", errors="replace") as f:
                    lines = f.readlines()[-200:]
                return self.send_json({"ok": True, "lines": "".join(lines) or "（暂无日志）"})
            except Exception:
                return self.send_json({"ok": True, "lines": "（暂无日志）"})

        if path == "/api/broadcast/reload" and method == "POST":
            HUB.publish({"type": "force_reload"})
            return self.send_json({"ok": True, "msg": "已广播刷新，所有打开的窗口将自动重载"})
        if path == "/api/hardware":
            return self.send_json({"ok": True, **get_hardware()})

        # ---- ComfyUI 代理
        if path == "/api/queue":
            qd = COMFY.http("/queue", timeout=8)
            return self.send_json({"ok": True, "queue": qd})
        if path == "/api/history":
            limit = q.get("limit", "30")
            h = COMFY.http(f"/history?max_items={urllib.parse.quote(str(limit))}", timeout=15)
            runs = {r["prompt_id"]: r for r in load_runs()}
            out = []
            for pid, item in list(h.items())[:int(limit)]:
                status = item.get("status", {})
                outputs = []
                for nid, o in (item.get("outputs") or {}).items():
                    for key in ("images", "gifs", "videos", "audio"):
                        for im in (o.get(key) or []):
                            outputs.append({"filename": im.get("filename"), "subfolder": im.get("subfolder", ""),
                                            "type": im.get("type", "output")})
                out.append({"prompt_id": pid, "status": status.get("status_str"),
                            "completed": status.get("completed"), "outputs": outputs,
                            "name": runs.get(pid, {}).get("name", "")})
            out.sort(key=lambda x: runs.get(x["prompt_id"], {}).get("submitted", ""), reverse=True)
            return self.send_json({"ok": True, "history": out, "remote_gpu": remote_mode()})
        if path == "/api/object_info":
            return self.send_json({"ok": True, "object_info": COMFY.object_info()})
        if path == "/api/comfyview":
            qs = urllib.parse.urlencode({k: q[k] for k in ("filename", "subfolder", "type") if k in q})
            req = urllib.request.Request(COMFY.base + "/view?" + qs)
            if self.headers.get("Range"):
                req.add_header("Range", self.headers["Range"])
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    self.send_response(r.status)
                    for key in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
                        if key in r.headers:
                            self.send_header(key, r.headers[key])
                    if "Content-Length" not in r.headers:
                        self.close_connection = True
                        self.send_header("Connection", "close")
                    if q.get("download"):
                        self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" +
                                         urllib.parse.quote(q.get("filename", "output"), safe=""))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    try:
                        shutil.copyfileobj(r, self.wfile, 256 * 1024)
                    except (OSError, EOFError):
                        self.close_connection = True
                    return
            except Exception as e:
                return self.send_json({"ok": False, "error": str(e)}, 502)

        # ---- 提交/控制
        if path == "/api/gpu/models":
            try:
                client = board_client(q.get("target"))
                info = client.object_info()
            except ValueError as exc:
                return self.send_json({"ok": False, "error": str(exc)}, 400)
            except OSError as exc:
                return self.send_json({"ok": False, "error": str(exc)}, 502)
            loaders = {}
            for name, node in (info or {}).items():
                for spec in node.get("input", {}).values():
                    if not isinstance(spec, dict):
                        continue
                    for key in ("ckpt_name", "unet_name", "model_name"):
                        field = spec.get(key)
                        if not isinstance(field, list) or not field:
                            continue
                        choices = field[0] if isinstance(field[0], list) else (
                            field[1].get("options") if len(field) > 1 and isinstance(field[1], dict) else None)
                        if isinstance(choices, list) and all(isinstance(x, str) for x in choices):
                            loaders.setdefault(name, {})[key] = choices
            return self.send_json({"ok": True, "target": client.base, "loaders": loaders})
        if path == "/api/prompt" and method == "POST":
            wf = {"name": body.get("name") or "未命名", "api": body.get("prompt") or body.get("api")}
            client = COMFY
            if "target" in body and body["target"] != client.base:
                return self.send_json({"ok": False, "error": "GPU changed, refresh and retry"}, 409)
            res = submit_workflow(wf, client=client, times=int(body.get("times", 1) or 1),
                                  seed=body.get("seed"), overrides=body.get("overrides"),
                                  params=body.get("params"))
            if body.get("reason") == "rerun" and res.get("ok"):
                record_feedback("rerun", body.get("path", ""), extra={"name": body.get("name", "")[:80]})
            return self.send_json(res)
        if path == "/api/runs":
            runs = [{k: v for k, v in r.items() if k != "graph"} | {"has_graph": bool(r.get("graph"))}
                    for r in load_runs()]
            return self.send_json({"ok": True, "runs": runs[:60]})
        if path == "/api/rerun" and method == "POST":
            pid = body.get("prompt_id", "")
            run = next((r for r in load_runs() if r.get("prompt_id") == pid), None)
            if not run or not run.get("graph"):
                return self.send_json({"ok": False, "msg": "找不到该任务的图快照（旧任务不支持一键重试）"})
            res = submit_workflow({"name": "重试·" + run.get("name", ""), "api": run["graph"]}, times=1, seed=None)
            if res.get("ok"):
                record_feedback("rerun", "", extra={"name": run.get("name", "")[:80], "prompt_id": pid})
            return self.send_json(res)
        if path == "/api/interrupt" and method == "POST":
            COMFY.http("/interrupt", payload={}, timeout=8)
            return self.send_json({"ok": True, "msg": "已中断当前任务"})
        if path == "/api/clear_queue" and method == "POST":
            COMFY.http("/queue", payload={"clear": True}, timeout=8)
            return self.send_json({"ok": True, "msg": "队列已清空"})

        # ---- 画廊
        if path == "/api/gallery":
            items = scan_gallery(force=q.get("force") == "1")
            return self.send_json({"ok": True, "items": items, "root": SETTINGS["output_dir"]})
        if path == "/api/media":
            rel = q.get("path", "")
            full = resolve_media(rel)
            if not full or not os.path.isfile(full):
                return self.send_json({"ok": False, "error": "bad path"}, 404)
            ext = os.path.splitext(full)[1].lower()
            mime = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if q.get("thumb") == "1":
                tp = thumb_path_for(rel, os.path.getmtime(full))
                if not os.path.exists(tp):
                    ok = (make_video_thumb if ext in VIDEO_EXTS else make_image_thumb)(full, tp)
                    if not ok:
                        return self.send_json({"ok": False, "error": "thumb failed"}, 500)
                return self.send_file(tp, "image/jpeg", ranges=self.headers.get("Range"))
            return self.send_file(full, mime, ranges=self.headers.get("Range"),
                                  download_name=os.path.basename(full) if q.get("download") == "1" else None)
        if path == "/api/media/meta":
            rel = q.get("path", "")
            full = resolve_media(rel)
            if not full or not os.path.isfile(full):
                return self.send_json({"ok": False, "error": "bad path"}, 404)
            it = next((i for i in scan_gallery() if i["path"] == rel), {})
            meta = {"item": it}
            if full.lower().endswith(".png"):
                pm = png_workflow_meta(full)
                meta["prompt"] = pm.get("prompt")
                meta["workflow_ui"] = pm.get("workflow")
                meta["summary"] = summarize_api_graph(pm.get("prompt")) if pm.get("prompt") else None
            return self.send_json({"ok": True, **meta})
        if path == "/api/media/trash" and method == "POST":
            dst_dir = os.path.join(TRASH_DIR, datetime.now().strftime("%Y%m%d_%H%M%S"))
            os.makedirs(dst_dir, exist_ok=True)
            n = 0
            failed = []
            trashed = []
            for rel in body.get("paths", []):
                full = resolve_media(rel)
                if not full or not os.path.isfile(full):
                    failed.append({"path": rel, "error": "文件不存在"})
                    continue
                try:
                    shutil.move(full, os.path.join(dst_dir, os.path.basename(full)))
                    n += 1
                    trashed.append(rel)
                except Exception as e:
                    # 常见：视频正被预览/播放器占用（Windows 文件锁）
                    failed.append({"path": rel, "error": str(e)[:120] or "文件被占用"})
            record_feedback_many("delete", trashed)  # 采纳信号：删除=不采纳
            _gallery_cache["ts"] = 0
            msg = f"已移入回收站 {n} 个文件"
            if failed:
                msg += f"，{len(failed)} 个失败（多为文件被预览占用，关闭预览后重试）"
            return self.send_json({"ok": True, "count": n, "failed": failed, "msg": msg})
        if path == "/api/media/reveal" and method == "POST":
            full = resolve_media(body.get("path", ""))
            if full and os.path.isfile(full):
                subprocess.Popen(["explorer", "/select,", full])
                return self.send_json({"ok": True})
            return self.send_json({"ok": False, "error": "bad path"}, 404)

        # ---- 工作流
        if path == "/api/workflows" and method == "GET":
            return self.send_json({"ok": True, "workflows": list_workflows()})
        if path == "/api/workflows" and method == "POST":
            name = safe_name(body.get("name") or "未命名工作流")
            wid = body.get("id") or uuid.uuid4().hex[:10]
            wf = {"id": wid, "name": name, "api": body.get("api") or {},
                  "layout": body.get("layout") or {},
                  "updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
                  "created": body.get("created") or datetime.now().strftime("%Y-%m-%d %H:%M")}
            if body.get("builtin_copy"):
                wf["created"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            write_json_file(workflow_path(wid), wf)
            return self.send_json({"ok": True, "workflow": wf, "msg": f"已保存「{name}」"})
        if path == "/api/workflows/delete" and method == "POST":
            wid = body.get("id", "")
            p = workflow_path(wid)
            if os.path.exists(p):
                os.remove(p)
                return self.send_json({"ok": True, "msg": "已删除"})
            return self.send_json({"ok": False, "error": "内置工作流不可删除（或不存在）"}, 400)

        # ---- 无限画布
        if path == "/api/canvas" and method == "GET":
            return self.send_json({"ok": True, **load_canvas()})
        if path == "/api/canvas/save" and method == "POST":
            saved = save_canvas(body)
            return self.send_json({"ok": True, "canvas": saved, "msg": "画布已保存"})
        if path in ("/api/canvas/generate", "/api/canvas/result") and method == "POST":
            try:
                return self.send_json(board_result(body) if path.endswith("result") else board_generate(body))
            except (ValueError, OSError, KeyError) as exc:
                return self.send_json({"ok": False, "error": str(exc)}, 400)
        if path == "/api/canvas/clear" and method == "POST":
            save_canvas({})
            return self.send_json({"ok": True, "msg": "画布已清空"})

        if path == "/api/convert" and method == "POST":
            try:
                oi = COMFY.object_info()
                api, warns = convert_ui_to_api(body.get("ui"), oi)
                return self.send_json({"ok": True, "api": api, "warnings": warns})
            except Exception as e:
                return self.send_json({"ok": False, "error": f"转换失败：{e}（需要 ComfyUI 在线）"})

        # ---- SSE
        if path == "/api/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            qsub = HUB.subscribe()
            try:
                hello = json.dumps({"type": "hello", "data": HUB.state}, ensure_ascii=False)
                self.wfile.write(f"data: {hello}\n\n".encode())
                self.wfile.flush()
                while True:
                    try:
                        ev = qsub.get(timeout=15)
                        self.wfile.write(b"data: " + json.dumps(ev, ensure_ascii=False).encode() + b"\n\n")
                        self.wfile.flush()
                    except queue_mod.Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
            except Exception:
                pass
            finally:
                HUB.unsubscribe(qsub)
            return

        # ---- Obsidian
        if path == "/api/obsidian/note":
            content = vault_note_content(q.get("path", ""))
            if content is None:
                return self.send_json({"ok": False, "error": "笔记不存在或路径非法"}, 404)
            return self.send_json({"ok": True, "content": content})
        if path == "/api/obsidian/vault":
            notes = vault_scan()
            week_ago = time.time() - 7 * 86400
            stats = {"count": len(notes),
                     "words": sum(n["words"] for n in notes),
                     "links": sum(len(n["links"]) for n in notes),
                     "recent7": sum(1 for n in notes if n["mtime"] >= week_ago)}
            return self.send_json({"ok": True, "notes": notes[:300], "stats": stats})
        if path == "/api/obsidian/status":
            return self.send_json({"ok": True, **obsidian_status()})
        if path == "/api/obsidian/archive" and method == "POST":
            r = archive_media(body.get("paths", []), title=body.get("title", ""),
                              note=body.get("note", ""), tags=body.get("tags"))
            if r.get("ok"):
                archived = body.get("paths", [])[:r.get("count", 0)] or body.get("paths", [])
                record_feedback_many("adopt_archive", archived)  # 采纳信号：归档=采纳
            return self.send_json(r)
        if path == "/api/obsidian/notes":
            _, notes_dir, _ = vault_dirs()
            notes = []
            if os.path.isdir(notes_dir):
                for fn in sorted(os.listdir(notes_dir), reverse=True):
                    if fn.endswith(".md"):
                        rel = os.path.relpath(os.path.join(notes_dir, fn), SETTINGS["vault_path"]).replace("\\", "/")
                        st = os.stat(os.path.join(notes_dir, fn))
                        notes.append({"file": rel, "mtime": int(st.st_mtime), "uri": obsidian_uri(rel)})
            return self.send_json({"ok": True, "notes": notes[:100]})
        if path == "/api/obsidian/archives":
            return self.send_json({"ok": True, "archives": read_json_file(ARCHIVE_LOG, [])})
        if path == "/api/obsidian/sync" and method == "POST":
            return self.send_json(sync_workflows_to_vault())
        if path == "/api/obsidian/open":
            rel = q.get("path", "")
            return self.send_json({"ok": True, "uri": obsidian_uri(rel)})

        if path == "/api/update/check":
            def _local_version():
                try:
                    return open(os.path.join(BASE_DIR, "VERSION"), encoding="utf-8").read().strip()
                except Exception:
                    return "0"
            local = _local_version()
            repo = SETTINGS.get("gitee_repo", "")
            token = SETTINGS.get("gitee_token", "")
            if not repo:
                return self.send_json({"ok": False, "error": "未配置 gitee_repo"})
            url = f"https://gitee.com/api/v5/repos/{repo}/releases/latest"
            if token:
                url += f"?access_token={token}"
            try:
                with urllib.request.urlopen(url, timeout=15) as r:
                    rel = json.loads(r.read())
                latest = (rel.get("tag_name") or "").lstrip("vV")
                newer = False
                try:
                    newer = tuple(int(x) for x in latest.split(".")) > tuple(int(x) for x in local.split("."))
                except Exception:
                    newer = latest != local
                return self.send_json({"ok": True, "local": local, "latest": latest, "newer": newer,
                                       "url": rel.get("html_url") or f"https://gitee.com/{repo}/releases",
                                       "notes": (rel.get("body") or "")[:500],
                                       "published": rel.get("published_at", "")})
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return self.send_json({"ok": False, "error": "仓库还没有 Release。发布方法：Gitee 仓库页 → 创建发行版 → 上传 ComfyAgent-win64.zip 附件，tag 填版本号（如 3.2.0）"})
                if e.code == 401:
                    return self.send_json({"ok": False, "error": "私有仓库需要在设置里配置 Gitee 私人令牌"})
                return self.send_json({"ok": False, "error": f"检查失败：HTTP {e.code}"})
            except Exception as e:
                return self.send_json({"ok": False, "error": f"检查失败：{e}"})

        # ---- 启动器
        if path == "/api/launcher/info":
            return self.send_json({"ok": True, **launcher_info()})
        if path == "/api/comfy/git":
            return self.send_json({"ok": True, **comfy_git_info()})
        if path == "/api/comfy/check_remote":
            return self.send_json(comfy_check_remote())
        if path == "/api/comfy/update" and method == "POST":
            return self.send_json(comfy_do_update())
        if path == "/api/comfy/launch" and method == "POST":
            return self.send_json(comfy_launch())
        if path == "/api/comfy/stop" and method == "POST":
            return self.send_json(comfy_stop())
        if path == "/api/comfy/restart" and method == "POST":
            stop = comfy_stop()
            if stop["ok"]:
                time.sleep(3)
            return self.send_json(comfy_launch())
        if path == "/api/comfy/log":
            try:
                logp = os.path.join(DATA_DIR, "comfy.log")
                with open(logp, encoding="utf-8", errors="replace") as f:
                    return self.send_json({"ok": True, "lines": "".join(f.readlines()[-300:]) or "（暂无日志）"})
            except Exception:
                return self.send_json({"ok": True, "lines": "（暂无日志：还没从创作台启动过 ComfyUI）"})

        if path == "/api/input_image" and method == "POST":
            name = copy_to_input(body.get("path", ""), tag=body.get("tag", "frame"))
            if name:
                return self.send_json({"ok": True, "input_name": name})
            return self.send_json({"ok": False, "error": "图片不存在或 ComfyUI input 目录无效"}, 400)
        # ---- 产线批次 / 角色库 / 拼接 / 备份
        if path == "/api/batches" and method == "GET":
            return self.send_json({"ok": True, "batches": _list_batches()})
        if path == "/api/batches/get" and method == "POST":
            b = _load_batch(body.get("id", ""))
            return self.send_json({"ok": bool(b), "batch": b}) if b else self.send_json({"ok": False, "error": "批次不存在"}, 404)
        if path == "/api/batches/save" and method == "POST":
            bid = body.get("id") or ("b" + datetime.now().strftime("%Y%m%d%H%M%S"))
            b = {"id": bid, "name": body.get("name") or bid,
                 "workflow_id": body.get("workflow_id") or "h3-t2v",
                 "created": body.get("created") or datetime.now().strftime("%Y-%m-%d %H:%M"),
                 "updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
                 "items": body.get("items") or []}
            _save_batch(b)
            return self.send_json({"ok": True, "id": bid, "msg": "批次已保存"})
        if path == "/api/batches/delete" and method == "POST":
            p = _batch_path(body.get("id", ""))
            if os.path.exists(p):
                os.remove(p)
                return self.send_json({"ok": True, "msg": "已删除"})
            return self.send_json({"ok": False, "error": "不存在"}, 404)
        if path == "/api/batches/parse" and method == "POST":
            return self.send_json({"ok": True, "items": parse_script_text(body.get("text", ""))})
        if path == "/api/batches/run" and method == "POST":
            return self.send_json(run_batch(body.get("id", ""), draft=bool(body.get("draft")),
                                            force=bool(body.get("force"))))
        if path == "/api/batches/retry" and method == "POST":
            b = _load_batch(body.get("id", ""))
            idx = int(body.get("index", -1))
            if not b or idx < 0 or idx >= len(b.get("items", [])):
                return self.send_json({"ok": False, "error": "参数错误"}, 400)
            item = b["items"][idx]
            item["status"] = None
            _save_batch(b)
            b2 = run_batch(body.get("id", ""), only_index=idx, force=bool(body.get("force")))
            b = _load_batch(body.get("id", "")) or b
            return self.send_json({"ok": b2.get("ok", False), "msg": b2.get("msg", "已重新排队"), "batch": b})
        # ---- 出片前门禁：预检 / 视觉审核 / 复盘
        if path == "/api/pipeline/precheck" and method == "POST":
            b = _load_batch(body.get("id", ""))
            if not b:
                return self.send_json({"ok": False, "error": "批次不存在"}, 404)
            wf_id = b.get("workflow_id")
            wf = next((w for w in list_workflows() if w.get("id") == wf_id), None)
            lock = next((c.get("lock") for c in list_characters()
                         if c.get("id") == b.get("character_id")), "") or ""
            idx = body.get("index")
            targets = [int(idx)] if idx is not None else list(range(len(b.get("items", []))))
            out = []
            for i in targets:
                if not (0 <= i < len(b.get("items", []))):
                    continue
                item = b["items"][i]
                wf_use, _ = resolve_shot_workflow(item, wf) if wf else (None, False)
                pre = precheck_shot(item, wf_use, lock, palette_of(b))
                item["precheck"] = {"ok": pre["ok"], "fails": pre["fails"], "warns": pre["warns"],
                                    "frames": pre.get("frames") or {},
                                    "ts": datetime.now().strftime("%Y-%m-%d %H:%M")}
                out.append({"index": i, "name": item.get("name", ""), **pre})
            _save_batch(b)
            return self.send_json({"ok": True, "results": out, "batch": b})
        if path == "/api/pipeline/audit" and method == "POST":
            b = _load_batch(body.get("id", ""))
            idx = int(body.get("index", -1))
            if not b or idx < 0 or idx >= len(b.get("items", [])):
                return self.send_json({"ok": False, "error": "参数错误"}, 400)
            lock = next((c.get("lock") for c in list_characters()
                         if c.get("id") == b.get("character_id")), "") or ""
            r = audit_shot(b["items"][idx], lock)
            b["items"][idx]["audit"] = {**{k: v for k, v in r.items() if k != "raw"},
                                        "ts": datetime.now().strftime("%Y-%m-%d %H:%M")}
            _save_batch(b)
            return self.send_json({"ok": r.get("ok", False), **r, "batch": b})
        if path == "/api/pipeline/retro" and method == "POST":
            b = _load_batch(body.get("id", ""))
            if not b:
                return self.send_json({"ok": False, "error": "批次不存在"}, 404)
            return self.send_json(retro_batch(b))
        if path == "/api/pipeline/srt":
            b = _load_batch(q.get("id", ""))
            if not b:
                return self.send_json({"ok": False, "error": "批次不存在"}, 404)
            srt = shots_to_srt(b.get("items", []))
            raw = srt.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/x-subrip; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="shots.srt"')
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if path == "/api/pipeline/editsheet":
            b = _load_batch(q.get("id", ""))
            if not b:
                return self.send_json({"ok": False, "error": "批次不存在"}, 404)
            return self.send_json({"ok": True, "markdown": edit_sheet_md(b)})
        if path == "/api/pipeline/aspect" and method == "POST":
            b = _load_batch(body.get("id", ""))
            if not b:
                return self.send_json({"ok": False, "error": "批次不存在"}, 404)
            b["aspect"] = body.get("aspect") if body.get("aspect") in ("9:16", "16:9") else ""
            _save_batch(b)
            return self.send_json({"ok": True, "batch": b})
        if path == "/api/pipeline/shot" and method == "POST":
            # 镜头属性：gen_secs / kind / refs / audio_refs / seed
            b = _load_batch(body.get("id", ""))
            idx = int(body.get("index", -1))
            if not b or idx < 0 or idx >= len(b.get("items", [])):
                return self.send_json({"ok": False, "error": "参数错误"}, 400)
            it = b["items"][idx]
            for k in ("gen_secs", "kind", "refs", "audio_refs", "seed", "voice_desc"):
                if k in body:
                    it[k] = body[k]
            _save_batch(b)
            return self.send_json({"ok": True, "batch": b})
        if path == "/api/pipeline/palette" and method == "POST":
            b = _load_batch(body.get("id", ""))
            if not b:
                return self.send_json({"ok": False, "error": "批次不存在"}, 404)
            pal = body.get("palette") or {}
            b["palette"] = {k: v for k, v in pal.items() if k in DEFAULT_PALETTE and isinstance(v, str)}
            _save_batch(b)
            return self.send_json({"ok": True, "palette": palette_of(b),
                                   "separation": value_separation(palette_of(b)), "batch": b})
        if path == "/api/pipeline/palette-sheet":
            b = _load_batch(q.get("id", ""))
            if not b:
                return self.send_json({"ok": False, "error": "批次不存在"}, 404)
            html = palette_sheet_html(b)
            raw = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)
            return
        if path == "/api/pipeline/beat-align" and method == "POST":
            b = _load_batch(body.get("id", ""))
            if not b:
                return self.send_json({"ok": False, "error": "批次不存在"}, 404)
            audio = (body.get("audio") or "").strip()
            if not audio or not os.path.isfile(audio):
                return self.send_json({"ok": False, "error": "音频文件不存在（填原曲完整路径，别用剪过的成片）"}, 400)
            r = beat_align(b, audio, int(body.get("beats_per_bar") or 4), body.get("bpm"))
            if r.get("ok"):
                _save_batch(b)
            return self.send_json(r)
        if path == "/api/pipeline/shot-template":
            # 七段式视频提示词模板（可直接贴进镜头提示词）
            tpl = ("【画风】<一句话画风，与首尾帧一致>\n"
                   "【镜头】整段 X 秒，<景别>，<机位>，<运镜；不动就写「不推不拉不摇，不切镜」>\n"
                   "【构图与配色】<人与物在画面位置，墙与光颜色>\n"
                   "【人物】<每人的长相、衣服、固定道具，写死>\n"
                   "【逐秒】0–0.2 秒：画面完全静止，与首帧一致。\n"
                   "<逐秒写谁做什么、表情怎么变、手放在哪、往画面哪边>。最后 0.3 秒：所有人停住，与尾帧一致。\n"
                   "【声音】只有 <看得见原因的声音>。人物不说话。\n"
                   "【约束】画面里一直只有首帧这几个人和这些东西，脸和身形全程不变，一镜到底，无文字、字幕、水印。")
            return self.send_json({"ok": True, "template": tpl})
        if path == "/api/batches/sync" and method == "POST":
            batch_sync_status()
            return self.send_json({"ok": True})
        if path == "/api/concat" and method == "POST":
            if not FFMPEG:
                return self.send_json({"ok": False, "error": "未找到 ffmpeg"})
            paths = [resolve_media(p) for p in (body.get("paths") or [])]
            paths = [p for p in paths if p and os.path.isfile(p)]
            if len(paths) < 2:
                return self.send_json({"ok": False, "error": "至少需要两段视频"})
            name = safe_name(body.get("name") or "成片") or "成片"
            outdir = os.path.join(SETTINGS.get("output_dir") or BASE_DIR, "成片")
            os.makedirs(outdir, exist_ok=True)
            out = os.path.join(outdir, f"{name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp4")
            lst = out + ".txt"
            with open(lst, "w", encoding="utf-8") as f:
                for p in paths:
                    f.write("file '" + p.replace("'", "'\\''") + "'\n")
            r = subprocess.run([FFMPEG, "-v", "error", "-f", "concat", "-safe", "0", "-i", lst,
                                "-c", "copy", "-y", out], capture_output=True, text=True,
                               timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode != 0 or not os.path.isfile(out):
                r = subprocess.run([FFMPEG, "-v", "error", "-f", "concat", "-safe", "0", "-i", lst,
                                    "-c:v", "libx264", "-preset", "fast", "-c:a", "aac", "-y", out],
                                   capture_output=True, text=True, timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            os.remove(lst)
            # BGM 混音（可选）：背景音乐循环铺底后混合
            bgm = (body.get("bgm") or "").strip()
            bgm_vol = float(body.get("bgm_volume", 0.25))
            if bgm and os.path.isfile(bgm) and os.path.isfile(out):
                final = out.replace(".mp4", "_bgm.mp4")
                r2 = subprocess.run([FFMPEG, "-v", "error", "-i", out, "-stream_loop", "-1", "-i", bgm,
                                     "-filter_complex", f"[1:a]volume={bgm_vol}[b];[0:a][b]amix=inputs=2:duration=first[aout]",
                                     "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-y", final],
                                    capture_output=True, text=True, timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if r2.returncode == 0 and os.path.isfile(final):
                    os.remove(out)
                    os.replace(final, out)
            if r.returncode == 0 and os.path.isfile(out):
                return self.send_json({"ok": True, "output": "成片/" + os.path.basename(out),
                                       "msg": f"已拼接 {len(paths)} 段 → {os.path.basename(out)}"})
            return self.send_json({"ok": False, "error": "拼接失败：" + (r.stderr or "")[-200:]})
        if path == "/api/video/last_frame" and method == "POST":
            # 镜头接龙：抽视频最后 1.5 秒内的末帧存入 output，供下一镜作 i2v 首帧
            if not FFMPEG:
                return self.send_json({"ok": False, "error": "未找到 ffmpeg"})
            rel = body.get("path", "")
            full = resolve_media(rel)
            if not full or not os.path.isfile(full):
                return self.send_json({"ok": False, "error": "视频不存在"})
            base = safe_name(os.path.splitext(os.path.basename(rel))[0])[:40] or "clip"
            out = os.path.join(SETTINGS.get("output_dir") or BASE_DIR, base + "_" + uuid.uuid4().hex[:8] + "_lastframe.png")
            r = subprocess.run([FFMPEG, "-y", "-v", "error", "-sseof", "-1.5", "-i", full,
                                "-update", "1", out],
                               capture_output=True, text=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if not os.path.isfile(out) or os.path.getsize(out) == 0:
                return self.send_json({"ok": False, "error": "抽帧失败：" + (r.stderr or "")[-120:]})
            return self.send_json({"ok": True, "frame": os.path.basename(out)})
        if path == "/api/characters" and method == "GET":
            return self.send_json({"ok": True, "characters": list_characters()})
        if path == "/api/characters/save" and method == "POST":
            cid = body.get("id") or ("c" + datetime.now().strftime("%Y%m%d%H%M%S"))
            refs = [r for r in (body.get("refs") or []) if r]
            c = {"id": cid, "name": body.get("name") or cid,
                 "lock": body.get("lock", ""), "ref": refs[0] if refs else body.get("ref", ""),
                 "refs": refs,
                 "lora": body.get("lora", ""), "lora_strength": float(body.get("lora_strength") or 0.8),
                 "cn_note": body.get("cn_note", ""),
                 "updated": datetime.now().strftime("%Y-%m-%d %H:%M")}
            write_text_atomic(_char_path(cid), json.dumps(c, ensure_ascii=False, indent=1))
            return self.send_json({"ok": True, "character": c, "msg": f"角色「{c['name']}」已保存"})
        if path == "/api/characters/delete" and method == "POST":
            p = _char_path(body.get("id", ""))
            if os.path.exists(p):
                os.remove(p)
                return self.send_json({"ok": True, "msg": "已删除"})
            return self.send_json({"ok": False, "error": "不存在"}, 404)
        if path == "/api/debug":
            import socket
            try:
                lan_ip = socket.gethostbyname(socket.gethostname())
            except Exception:
                lan_ip = ""
            return self.send_json({"ok": True, "DATA_DIR": DATA_DIR, "BASE_DIR": BASE_DIR,
                                   "STATIC_DIR": STATIC_DIR, "frozen": getattr(sys, "frozen", False),
                                   "cwd": os.getcwd(), "appdata_env": os.environ.get("APPDATA", ""),
                                   "lan_ip": lan_ip,
                                   "bind": "0.0.0.0" if SETTINGS.get("lan_access") else "127.0.0.1"})
        if path == "/api/backup" and method == "POST":
            return self.send_json({"ok": True, **backup_now(body.get("reason", "manual"))})
        if path == "/api/backups":
            bdir = os.path.join(DATA_DIR, "backups")
            files = sorted([f for f in os.listdir(bdir) if f.startswith("backup_")], reverse=True) if os.path.isdir(bdir) else []
            return self.send_json({"ok": True, "backups": files[:20]})
        # ---- 模板库
        if path == "/api/templates/preview":
            name = re.sub(r"[^A-Za-z0-9_.-]", "", q.get("name", ""))
            ext = "png" if q.get("ext", "webp") == "png" else "webp"
            rel = f"{name}-1.{ext}"
            data = None
            # 1) ComfyUI 本地 /templates/（模板包已下载时即时可用）
            try:
                with urllib.request.urlopen(COMFY.base + f"/templates/{rel}", timeout=15) as r:
                    data = r.read()
            except Exception:
                data = None
            # 2) 镜像链 + 24h 缓存
            if not data:
                try:
                    p = tpl_fetch(rel, timeout=25)
                    with open(p, "rb") as f:
                        data = f.read()
                except Exception:
                    data = None
            if data:
                self.send_response(200)
                self.send_header("Content-Type", "image/webp")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "max-age=86400")
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(404)
                self.end_headers()
            return
        if path == "/api/templates/index":
            idx = tpl_index()
            if idx is None:
                return self.send_json({"ok": False, "error": "模板索引不可用（所有镜像均被阻断，稍后重试）"}, 502)
            return self.send_json({"ok": True, "groups": idx})
        if path == "/api/templates/file":
            try:
                p = tpl_fetch(q.get("name", ""))
            except Exception as e:
                return self.send_json({"ok": False, "error": str(e)}, 502)
            mime = ("image/webp" if p.endswith(".webp") else "image/png" if p.endswith(".png")
                    else "video/mp4" if p.endswith(".mp4") else "application/json")
            self.send_file(p, mime, ranges=self.headers.get("Range"))
            return
        if path == "/api/templates/workflow" and method == "POST":
            name = body.get("name", "")
            if not re.match(r"^[A-Za-z0-9_.-]+$", name):
                return self.send_json({"ok": False, "error": "非法模板名"}, 400)
            data = None
            # 首选：ComfyUI 服务器本地 /templates/ 路由（离线可用、零延迟）
            try:
                with urllib.request.urlopen(COMFY.base + f"/templates/{name}.json", timeout=20) as r:
                    data = json.loads(r.read())
            except Exception:
                data = None
            if data is None:
                # 兜底：镜像链拉取
                try:
                    p = tpl_fetch(name if name.endswith(".json") else name + ".json")
                    data = read_json_file(p, None)
                except Exception as e:
                    return self.send_json({"ok": False, "error": f"拉取失败：{e}"}, 502)
            if data is None:
                return self.send_json({"ok": False, "error": "模板 JSON 解析失败"}, 500)
            if "nodes" in data and COMFY.probe() is not None:
                try:
                    api_g, warns = convert_ui_to_api(data, COMFY.object_info())
                    return self.send_json({"ok": True, "format": "api", "api": api_g, "warnings": warns,
                                           "missing_models": check_missing_models(api_g)})
                except Exception as e:
                    return self.send_json({"ok": True, "format": "ui", "ui": data,
                                           "warnings": [f"自动转换失败（{e}），已返回 UI 原格式，请手动转换"],
                                           "missing_models": []})
            return self.send_json({"ok": True, "format": "api", "api": data})

        if path == "/api/upload_media" and method == "POST":
            # 透传 multipart 到 ComfyUI /upload/image（视频/图片/音频上传统一入口）。
            # body 已在 route() 的 read_body 里读入 _raw_body；上限 1GB 防误用。
            raw = getattr(self, "_raw_body", b"")
            if not raw or len(raw) > 1024 ** 3:
                return self.send_json({"ok": False, "error": f"非法的请求体大小 {len(raw)}"}, 400)
            if COMFY.probe() is None:
                return self.send_json({"ok": False, "error": "ComfyUI 离线，无法上传"}, 502)
            try:
                req = urllib.request.Request(
                    COMFY.base + "/upload/image?type=input&overwrite=true", data=raw,
                    headers={"Content-Type": self.headers.get("Content-Type", "multipart/form-data")},
                    method="POST")
                with urllib.request.urlopen(req, timeout=600) as r:
                    return self.send_json(json.loads(r.read()))
            except urllib.error.HTTPError as e:
                return self.send_json({"ok": False, "error": f"上传被 ComfyUI 拒绝（{e.code}）"}, 502)
            except Exception as e:
                return self.send_json({"ok": False, "error": str(e)[:200]}, 502)

        # ---- 模型管理（扫描 / 预设套件 / 下载 / 打开目录）
        if path == "/api/models/scan":
            return self.send_json({"ok": True, "root": models_root(), "dirs": scan_models()})
        if path == "/api/loras":
            return self.send_json({"ok": True, "loras": [i["name"] for i in scan_models().get("loras", [])]})
        if path == "/api/models/presets":
            local = {f"{d}/{i['name']}" for d, items in scan_models().items() for i in items}
            suites = []
            for s in PRESET_SUITES:
                ms = [{**m, "installed": f"{m['dir']}/{m['name']}" in local} for m in s["models"]]
                suites.append({**s, "models": ms,
                               "installed_count": sum(1 for m in ms if m["installed"]),
                               "model_count": len(ms)})
            return self.send_json({"ok": True, "suites": suites, "downloads": MDL.list()})
        if path == "/api/models/download" and method == "POST":
            for s in PRESET_SUITES:
                if s["id"] != body.get("suite"):
                    continue
                for m in s["models"]:
                    if m["name"] == body.get("name"):
                        if not m.get("url"):
                            return self.send_json({"ok": False, "error": "该模型随环境提供，无公开下载通道"}, 400)
                        return self.send_json({"ok": True, "job": MDL.start(m["url"], m["dir"], m["name"])})
            return self.send_json({"ok": False, "error": "模型不在预设清单中"}, 404)
        if path == "/api/models/downloads":
            return self.send_json({"ok": True, "downloads": MDL.list()})
        if path == "/api/models/open_folder" and method == "POST":
            d = body.get("dir") or ""
            target = os.path.join(models_root(), d) if d in MODEL_SUBDIRS else models_root()
            os.makedirs(target, exist_ok=True)
            os.startfile(target)
            return self.send_json({"ok": True})

        if path == "/api/open_url" and method == "POST":
            # 用系统浏览器打开 URL（设置页「打开 ComfyUI 界面」等）。
            # os.startfile 走默认浏览器关联；关联损坏（精简系统常见）时回退探测常见浏览器。
            url = body.get("url") or ""
            if not re.match(r"^https?://[^\s]+$", url):
                return self.send_json({"ok": False, "error": "非法 URL"}, 400)
            try:
                os.startfile(url)
                return self.send_json({"ok": True, "how": "shell"})
            except Exception:
                pass
            for b in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                      r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                      os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Bin\chromex.exe"),
                      os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
                      r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                      r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
                if os.path.isfile(b):
                    subprocess.Popen([b, url], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    return self.send_json({"ok": True, "how": "browser"})
            return self.send_json({"ok": False, "error": "未找到可用浏览器，请设置系统默认浏览器后重试"}, 500)

        if path == "/api/image_to_prompt" and method == "POST":
            return self.send_json(image_to_prompt(body.get("path", "")))
        # ---- 场景库 / 集数聚合 / 音频 / 字幕 / 风格归纳
        if path == "/api/scenes" and method == "GET":
            return self.send_json({"ok": True, "scenes": list_scenes()})
        if path == "/api/scenes/save" and method == "POST":
            sid = body.get("id") or ("s" + datetime.now().strftime("%Y%m%d%H%M%S"))
            s = {"id": sid, "name": body.get("name") or sid,
                 "desc": body.get("desc", ""), "tokens": body.get("tokens", ""),
                 "updated": datetime.now().strftime("%Y-%m-%d %H:%M")}
            write_text_atomic(os.path.join(SCENE_DIR, safe_name(sid) + ".json"),
                              json.dumps(s, ensure_ascii=False, indent=1))
            return self.send_json({"ok": True, "scene": s, "msg": "saved"})
        if path == "/api/scenes/delete" and method == "POST":
            fp = os.path.join(SCENE_DIR, safe_name(body.get("id", "")) + ".json")
            if os.path.isfile(fp):
                os.remove(fp)
                return self.send_json({"ok": True, "msg": "deleted"})
            return self.send_json({"ok": False, "error": "not found"}, 404)
        if path == "/api/batches/episodes":
            return self.send_json({"ok": True, "episodes": batch_episodes()})
        if path == "/api/audio_assets":
            return self.send_json({"ok": True, "audio": scan_audio_assets()[:100]})
        if path == "/api/style_induce" and method == "POST":
            return self.send_json(induce_style_from_images(body.get("paths", [])))
        if path == "/api/subtitle_burn" and method == "POST":
            if not FFMPEG:
                return self.send_json({"ok": False, "error": "ffmpeg not found"})
            video = resolve_media(body.get("video", ""))
            srt = body.get("srt_path", "")
            if not video or not os.path.isfile(video):
                return self.send_json({"ok": False, "error": "video not found"})
            if not srt or not os.path.isfile(srt):
                return self.send_json({"ok": False, "error": "srt not found"})
            base_n = os.path.splitext(video)[0]
            out = base_n + "_sub.mp4"
            srt_esc = srt.replace("\\", "/").replace(":", r"\:").replace("'", "\'")
            r = subprocess.run([FFMPEG, "-v", "error", "-i", video,
                                "-vf", f"subtitles='{srt_esc}'",
                                "-c:a", "copy", "-y", out],
                               capture_output=True, text=True, timeout=600, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode == 0 and os.path.isfile(out):
                return self.send_json({"ok": True, "output": os.path.basename(out)})
            return self.send_json({"ok": False, "error": (r.stderr or "")[-200:]})
        # ---- LLM 厂商
        if path == "/api/llm/providers":
            return self.send_json({"ok": True, "presets": [
                {"id": k, "name": v["name"], "base": v["base"], "models": v["models"]}
                for k, v in LLM_PRESETS.items()]})
        if path == "/api/llm/models" and method == "POST":
            ids = llm_models_fetch(body.get("provider", ""), body.get("base_url"), body.get("key"))
            preset = LLM_PRESETS.get(body.get("provider", ""), {})
            return self.send_json({"ok": ids is not None, "models": ids or preset.get("models", []),
                                   "fetched": ids is not None})
        # ---- Agent
        if path == "/api/styles":
            return self.send_json({"ok": True, "styles": [
                {"id": k, **{kk: vv for kk, vv in v.items()}} for k, v in STYLE_SOPS.items()]})
        if path == "/api/enhance_prompt" and method == "POST":
            return self.send_json(enhance_prompt_tracked(body.get("text", ""),
                                                         style_id=body.get("style"),
                                                         mode=body.get("mode", "image")))
        if path == "/api/agent" and method == "POST":
            return self.send_json({"ok": True, **agent_execute(body.get("text", ""), body.get("entities"))})
        if path == "/api/agent/plans":
            return self.send_json({"ok": True, "plans": load_plans()})
        if path == "/api/agent/plans/resume" and method == "POST":
            return self.send_json({"ok": True, **resume_plan(body.get("id", ""))})
        if path == "/api/feedback/stats":
            return self.send_json({"ok": True, **feedback_stats()})
        if path == "/api/generate" and method == "POST":
            return self.send_json(generate_submit(body))

        return self.send_json({"ok": False, "error": "unknown endpoint " + path}, 404)


# ---------------------------------------------------------------- main

def _thumb_lru_cleanup(max_files=400):
    """缩略图缓存 LRU 清理：超过 max_files 删最旧的（迭代21）。"""
    try:
        files = [os.path.join(THUMB_DIR, f) for f in os.listdir(THUMB_DIR)]
        files = [f for f in files if os.path.isfile(f)]
        if len(files) > max_files:
            files.sort(key=os.path.getmtime)
            for f in files[:len(files) - max_files]:
                os.remove(f)
            print(f"* thumb LRU: cleaned {len(files) - max_files}")
    except Exception:
        pass


def create_server():
    """初始化配置/线程并返回 HTTPServer（供控制台模式和桌面壳共用）。"""
    global SETTINGS, COMFY
    ensure_dirs()
    # exe 旧版数据迁移：dist/ComfyAgent/data（随重建会被清空）→ APPDATA 永久数据目录
    if getattr(sys, "frozen", False):
        old = os.path.join(os.path.dirname(sys.executable), "data")
        if os.path.isdir(old):
            moved_marker = os.path.join(old, ".migrated")
            if not os.path.isfile(moved_marker):
                try:
                    for sub in ("workflows", "batches", "characters", "backups"):
                        src_d, dst_d = os.path.join(old, sub), os.path.join(DATA_DIR, sub)
                        if os.path.isdir(src_d):
                            os.makedirs(dst_d, exist_ok=True)
                            for f in os.listdir(src_d):
                                dp = os.path.join(dst_d, f)
                                if not os.path.exists(dp):
                                    shutil.copy2(os.path.join(src_d, f), dp)
                    for f in ("settings.json", "runs.json", "templates_index.json"):
                        sf, df = os.path.join(old, f), os.path.join(DATA_DIR, f)
                        if os.path.isfile(sf) and not os.path.exists(df):
                            shutil.copy2(sf, df)
                    open(moved_marker, "w").write("migrated")
                    print("* migrated old dist data ->", DATA_DIR)
                except Exception as e:
                    print("* migrate warn:", e)
        # 首次安装种子：exe 旁 seed/ 目录（构建时附带内置工作流/角色示例）
        seed_wf = os.path.join(BASE_DIR, "seed", "workflows")
        wf_dir = os.path.join(DATA_DIR, "workflows")
        os.makedirs(wf_dir, exist_ok=True)
        if os.path.isdir(seed_wf):
            for f in os.listdir(seed_wf):
                if f.endswith(".json") and not os.path.exists(os.path.join(wf_dir, f)):
                    shutil.copy2(os.path.join(seed_wf, f), os.path.join(wf_dir, f))
            print("* seeded builtin workflows")
    SETTINGS = load_settings()
    COMFY = ComfyClient(SETTINGS["comfy_url"])
    threading.Thread(target=ws_monitor_loop, daemon=True).start()
    threading.Thread(target=queue_poll_loop, daemon=True).start()
    threading.Thread(target=watchdog_loop, daemon=True).start()
    threading.Thread(target=lambda: (time.sleep(6), _thumb_lru_cleanup(), backup_now("startup")), daemon=True).start()
    port = int(SETTINGS.get("port", 8190))
    bind = "0.0.0.0" if SETTINGS.get("lan_access") else "127.0.0.1"
    httpd = ThreadingHTTPServer((bind, port), Handler)
    httpd.daemon_threads = True
    print(f"* ComfyAgent running at http://127.0.0.1:{port}  (ComfyUI: {SETTINGS['comfy_url']})")
    print(f"* gallery root: {SETTINGS['output_dir']}")
    print(f"* obsidian vault: {SETTINGS['vault_path']}")
    # exe 双击启动 / 带 --open 参数时自动打开浏览器（桌面壳模式不走这里）
    if not getattr(sys, "frozen", False) or "--open" in sys.argv:
        if "--open" in sys.argv:
            threading.Timer(1.2, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
    return httpd


def main():
    httpd = create_server()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
