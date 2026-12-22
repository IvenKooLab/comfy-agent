#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一键重拍 README 截图（Windows / 零第三方依赖）。

用系统自带的 Edge（或 Chrome）无头模式给每个页面截图，再用 ffmpeg 压成 720px 宽的 jpg 缩略图，
写入 docs/screenshot-<view>.png 与 docs/thumbs/screenshot-<view>.jpg（就是 README 里引用的那批图）。

用法（在仓库根目录）：
    python tools/capture_shots.py                # 全部重拍
    python tools/capture_shots.py --only pipeline,create,models
    python tools/capture_shots.py --browser "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"

说明：
- 不会碰你本机的 data/ 与 settings.json：脚本在临时目录里跑一个独立实例（含演示批次与占位图）。
- 向导（wizard）是盖在创作页上的首启弹层：每次都用全新的浏览器配置目录，所以它自然会出现。
- 需要 Edge/Chrome（Windows 自带 Edge 即可；Edge 卸载后残留的 EdgeCore 也能用）；缩略图需要 ffmpeg，没有则只更新 png 并给出提示。
"""
import argparse
import glob
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

VIEWS = ["wizard", "create", "canvas", "templates", "pipeline", "launcher", "docs", "models",
         "obsidian", "agent", "help", "settings", "about"]
DEFAULT_SIZE = (1600, 1000)
# 页面特例：向导只在没有 nowizard 参数的全新 localStorage 下出现，背景页用创作页；
# 弹层本身只有 560px 宽，窗口再大缩略图里的字就看不清了，所以画幅比其它页小一档
SPECIAL = {"wizard": {"hash": "create", "nowizard": False, "size": (1280, 830)}}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8793

DEMO_SHOTS = [
    ("S01", "开场·山门", "【画风】明亮午后硬光，国漫 3D\n【镜头】整段 4 秒，大全景，平视，缓慢推近\n"
                        "【构图与配色】山门在画面左侧，人物偏右 62% 处\n【人物】白衣少年，背负长剑\n"
                        "【逐秒】0–0.2 秒静止，与首帧一致。少年拾级而上，衣角被风吹起。最后 0.3 秒停住\n"
                        "【声音】只有山风声。人物不说话\n【约束】画面里只有少年与山门，一镜到底，无文字", 4, "establishing"),
    ("S02", "对白·自报家门", "【画风】同上\n【镜头】整段 4 秒，近景，平视，不推不拉\n"
                            "【构图与配色】少年居中偏左，背景虚化的山门\n【人物】白衣少年\n"
                            "【逐秒】0–0.2 秒静止。少年抬头，缓缓开口说：「其实，我是诗仙。」最后 0.3 秒停住\n"
                            "【声音】只有人声与远处鸟鸣\n【约束】画面里只有少年一人，无字幕", 4, "dialogue"),
    ("S03", "反应·众人一愣", "【画风】同上\n【镜头】整段 3 秒，全景，平视，固定机位\n"
                            "【构图与配色】三名书生前中后错落站位\n【人物】三名书生，青衫\n"
                            "【逐秒】0–0.2 秒静止。三人先后面露错愕，随后哄笑，动作有先后。最后 0.3 秒停住\n"
                            "【声音】只有笑声\n【约束】三人不同时做同一动作，无文字", 3, "reaction"),
    ("S04", "对白·出言嘲讽", "【画风】同上\n【镜头】整段 4 秒，近景，过肩，轻微手持\n"
                            "【构图与配色】李秀才在画面右侧 38% 处\n【人物】李秀才，灰袍，留须\n"
                            "【逐秒】0–0.2 秒静止。李秀才眯眼，慢慢捋须说：「还诗仙呢？无知者无畏。」最后 0.3 秒停住\n"
                            "【声音】只有人声\n【约束】画面里只有李秀才，无文字", 4, "dialogue"),
    ("S05", "特写·不动声色", "【画风】同上\n【镜头】整段 3 秒，脸部特写，平视，缓慢推近\n"
                            "【构图与配色】眼睛落在 62% 线附近\n【人物】白衣少年\n"
                            "【逐秒】0–0.2 秒静止。少年眼神平静，嘴角极轻地动了一下。最后 0.3 秒停住\n"
                            "【声音】只有环境底噪，人物不说话\n【约束】画面里只有少年的脸，无文字", 3, "reaction"),
]


def find_browser(explicit=None):
    cands = [explicit] if explicit else []
    cands += [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        *sorted(glob.glob(r"C:\Program Files (x86)\Microsoft\EdgeCore\*\msedge.exe"), reverse=True),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        shutil.which("chromium"), shutil.which("google-chrome"), shutil.which("msedge"),
    ]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def build_instance(tmp, output_dir=None):
    """临时实例：复制 server.py/static/VERSION + 演示批次；output_dir 默认用占位图，绝不碰本机 data。"""
    for item in ("server.py", "VERSION"):
        shutil.copy2(os.path.join(ROOT, item), os.path.join(tmp, item))
    shutil.copytree(os.path.join(ROOT, "static"), os.path.join(tmp, "static"))
    data = os.path.join(tmp, "data")
    os.makedirs(os.path.join(data, "workflows"), exist_ok=True)
    os.makedirs(os.path.join(data, "batches"), exist_ok=True)
    os.makedirs(os.path.join(data, "characters"), exist_ok=True)
    src_wf = os.path.join(ROOT, "data", "workflows")
    if os.path.isdir(src_wf):
        for fn in os.listdir(src_wf):
            if fn.endswith(".json") and ".bak" not in fn and ".crashed." not in fn:
                shutil.copy2(os.path.join(src_wf, fn), os.path.join(data, "workflows", fn))

    out_dir = output_dir or os.path.join(tmp, "outputs")
    os.makedirs(out_dir, exist_ok=True)
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg and not output_dir:  # 没给真实出片目录时，用渐变占位图避免空态截图
        palettes = [
            ("0x1b2430", "0x6f8fbf"),
            ("0x2a1f3d", "0xd47a5a"),
            ("0x162b2d", "0x4da89b"),
            ("0x2e231f", "0xc89b54"),
            ("0x1f2538", "0x7c6fd4"),
            ("0x1e2c24", "0x6ea87f"),
        ]
        for i, (c0, c1) in enumerate(palettes, 1):
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi",
                            "-i", f"gradients=s=832x1216:c0={c0}:c1={c1}:duration=1",
                            "-frames:v", "1", os.path.join(out_dir, f"demo_{i:02d}.png")],
                           capture_output=True, timeout=60)

    items = [{"name": n, "prompt": p, "gen_secs": g, "kind": k,
              "status": "success" if idx < 3 else None} for idx, (n, _, p, g, k) in enumerate(DEMO_SHOTS)]
    batch = {"id": "demo-shortdrama", "name": "E01 诗仙（演示）", "workflow_id": "h3-i2v",
             "aspect": "9:16", "created": "2026-11-09 10:00", "updated": "2026-11-09 10:30",
             "items": items, "palette": {"bg": "#1b2430", "subject": "#e8dfd2",
                                         "accent": "#c8553d", "light": "#f0d9a8"}}
    with open(os.path.join(data, "batches", "demo-shortdrama.json"), "w", encoding="utf-8") as f:
        json.dump(batch, f, ensure_ascii=False, indent=2)
    with open(os.path.join(data, "characters", "yangyang.json"), "w", encoding="utf-8") as f:
        json.dump({"id": "yangyang", "name": "羊羊", "lock": "白衣少年，黑色长发束起，背负长剑",
                   "lora": "", "lora_strength": 0.8}, f, ensure_ascii=False, indent=2)
    demo_canvas = {
        "version": 1,
        "view": {"x": 80, "y": 35, "k": 0.9},
        "nodes": [
            {"id": "n_txt", "type": "text", "x": 40, "y": 30, "w": 280, "title": "分镜提示词",
             "text": "雪夜，路灯下的雪花缓慢飘落，白衣少年驻足回望，电影冷暖光对比。"},
            {"id": "n_ref1", "type": "image", "x": 40, "y": 240, "w": 280, "title": "角色参考 · 羊羊",
             "path": "demo_01.png"},
            {"id": "n_ref2", "type": "image", "x": 40, "y": 560, "w": 280, "title": "场景参考 · 山门夜雪",
             "path": "demo_02.png"},
            {"id": "n_gen", "type": "gen", "x": 430, "y": 230, "w": 320, "title": "视频生成 · 云端 GPU",
             "mode": "video", "target": "cloud", "count": 1, "status": "done",
             "model": "minimax_h3_fl2va_pruned_fp8_scaled.safetensors",
             "prompt": "缓慢推镜，雪花飘过前景，保持人物衣饰与光影一致。"},
            {"id": "n_out", "type": "image", "x": 860, "y": 230, "w": 300, "title": "生成结果 · S01_output",
             "path": "demo_03.png"},
        ],
        "edges": [
            {"id": "e1", "source": "n_txt", "target": "n_gen"},
            {"id": "e2", "source": "n_ref1", "target": "n_gen"},
            {"id": "e3", "source": "n_ref2", "target": "n_gen"},
            {"id": "e4", "source": "n_gen", "target": "n_out"},
        ],
    }
    with open(os.path.join(data, "canvas.json"), "w", encoding="utf-8") as f:
        json.dump(demo_canvas, f, ensure_ascii=False, indent=2)

    settings = {"port": PORT, "comfy_url": "http://127.0.0.1:8188", "output_dir": output_dir or "outputs",
                "vault_path": "DemoVault", "comfy_dir": "ComfyUI", "comfy_python": "python.exe",
                "llm_provider": "custom", "llm_base_url": "https://api.example.com/v1",
                "llm_model": "demo-model", "client_id": "shots"}
    with open(os.path.join(data, "settings.json"), "w", encoding="utf-8") as f:
        json.dump(settings, f, ensure_ascii=False, indent=2)
    return out_dir


def wait_up(url, timeout=40):
    """先探 TCP 端口（bind 即通），再用宽超时探 HTTP——/api/status 离线时 probe 要等
    数秒（COMFY.probe 4s 超时），2 秒 HTTP 超时会永远误判实例没起来。"""
    import socket
    from urllib.parse import urlparse
    u = urlparse(url)
    deadline = time.time() + timeout
    tcp_ok = False
    while time.time() < deadline:
        try:
            socket.create_connection((u.hostname, u.port), timeout=1).close()
            tcp_ok = True
            break
        except OSError:
            time.sleep(0.4)
    if not tcp_ok:
        return False
    while time.time() < deadline + 20:
        try:
            urllib.request.urlopen(url + "/api/status", timeout=15)
            return True
        except Exception:
            time.sleep(0.6)
    return False


def capture(browser, tmp, view, png_path):
    sp = SPECIAL.get(view, {})
    w, h = sp.get("size", DEFAULT_SIZE)
    nowizard = "" if sp.get("nowizard") is False else "&nowizard=1"
    profile = os.path.join(tmp, "profile-" + view)
    # 先写临时文件、成功后再替换：Chrome 没写出来时不能拿旧图冒充成功
    tmp_png = png_path + ".new.png"
    if os.path.exists(tmp_png):
        os.remove(tmp_png)
    cmd = [browser, "--headless=new", "--disable-gpu", "--hide-scrollbars",
           "--force-device-scale-factor=1", f"--window-size={w},{h}",
           # 虚拟时间会停在未完成的请求上：浏览器自己的后台请求（同步/组件更新）一慢，截图就跟着卡
           "--no-first-run", "--disable-sync", "--disable-background-networking",
           "--disable-component-update", "--no-proxy-server",
           f"--user-data-dir={profile}", "--virtual-time-budget=12000", "--run-all-compositor-stages-before-draw",
           f"--screenshot={tmp_png}",
           f"http://127.0.0.1:{PORT}/?nosse=1{nowizard}&noffline=1#{sp.get('hash', view)}"]
    if sys.platform != "win32":
        # macOS 无头 Chrome 默认沙箱下写不出截图文件（返回 0 但文件不存在）
        cmd.insert(1, "--no-sandbox")
    # 页面在虚拟时间里发的请求（离线探测、nvidia-smi）都是真实耗时：一张图常见 20-30 秒，机器忙时要一两分钟
    try:
        subprocess.run(cmd, capture_output=True, timeout=300)
    except subprocess.TimeoutExpired:
        return False
    ok = os.path.isfile(tmp_png) and os.path.getsize(tmp_png) > 2000
    if ok:
        os.replace(tmp_png, png_path)
    else:
        if os.path.exists(tmp_png):
            os.remove(tmp_png)
    return ok


def to_thumb(png, jpg):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    r = subprocess.run([ffmpeg, "-v", "error", "-i", png, "-vf", "scale=720:-2", "-q:v", "5", "-y", jpg],
                       capture_output=True, timeout=120)
    return os.path.isfile(jpg)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="逗号分隔的页面名，如 pipeline,create")
    ap.add_argument("--browser", default=None, help="浏览器可执行文件路径（默认自动探测 Edge/Chrome）")
    ap.add_argument("--keep", action="store_true", help="保留临时目录（排错用）")
    ap.add_argument("--output-dir", default=None,
                    help="用你真实的出片目录当画廊素材（截图画廊/创作页会好看得多；默认用渐变占位图）")
    args = ap.parse_args()

    browser = find_browser(args.browser)
    if not browser:
        print("找不到 Edge/Chrome。用 --browser 指定路径，或装一个 Chromium 内核浏览器。")
        return 2
    views = [v.strip() for v in args.only.split(",") if v.strip()] or VIEWS
    bad = [v for v in views if v not in VIEWS]
    if bad:
        print("未知页面:", bad, "| 可选:", VIEWS)
        return 2

    tmp = tempfile.mkdtemp(prefix="comfyagent-shots-")
    if args.output_dir and {"settings", "launcher"}.intersection(views):
        ap.error("Use demo data for settings and launcher screenshots")
    out_dir = build_instance(tmp, args.output_dir)
    srv_log = open(os.path.join(tmp, "srv_boot.log"), "wb")
    srv = subprocess.Popen([sys.executable, "-u", "server.py"], cwd=tmp,
                           stdout=srv_log, stderr=subprocess.STDOUT)
    print(f"[diag] srv pid={srv.pid}")
    time.sleep(2)
    print(f"[diag] alive after 2s: {srv.poll() is None}")
    if srv.poll() is not None:
        srv_log.close()
        print("[diag] BOOT LOG:\n" + io.open(os.path.join(tmp, "srv_boot.log"), encoding="utf-8", errors="replace").read()[:800])
    ok_all = True
    try:
        if not wait_up(f"http://127.0.0.1:{PORT}"):
            print("临时实例没起来（端口被占？改脚本里的 PORT）")
            return 1
        print("浏览器:", browser)
        for v in views:
            name = v + "-demo" if v in ("settings", "launcher", "docs") else v
            png = os.path.join(ROOT, "docs", f"screenshot-{name}.png")
            jpg = os.path.join(ROOT, "docs", "thumbs", f"screenshot-{name}.jpg")
            if capture(browser, tmp, v, png):
                thumb = to_thumb(png, jpg)
                print(f"  {v:10s} png ✓{'  thumb ✓' if thumb else '  thumb ✗(缺 ffmpeg)'}")
            else:
                ok_all = False
                print(f"  {v:10s} 失败")
        print("\n完成。检查 git diff 后提交 docs/ 即可。演示实例的数据在", out_dir)
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=10)
        except Exception:
            srv.kill()
        if not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
