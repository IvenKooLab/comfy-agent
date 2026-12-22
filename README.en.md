# ComfyAgent

English | [简体中文](README.md)

[![Release](https://img.shields.io/github/v/release/IvenKooLab/comfy-agent)](https://github.com/IvenKooLab/comfy-agent/releases)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-blue)](#quick-start)
[![comfy-agent](https://img.shields.io/badge/featured_in-awesome--alternative--uis--for--comfyui-8A2BE2?logo=githubsponsors&logoColor=white)](https://github.com/light-and-ray/awesome-alternative-uis-for-comfyui#-comfyagent)

ComfyAgent is a ComfyUI workspace for Windows, macOS (Apple silicon), Linux and ARM devices — available in a browser or as a Windows desktop app. Write prompts, choose workflows, queue jobs and review outputs in one window. Generation runs on the ComfyUI server you select, on your computer or on a remote GPU.

[Download for Windows](https://github.com/IvenKooLab/comfy-agent/releases/latest/download/ComfyAgent-win64.zip) · [macOS / Linux / ARM (Browser)](#quick-start) · [Changelog](CHANGELOG.md) · [Report an issue](https://github.com/IvenKooLab/comfy-agent/issues)

[![Select a GPU in Create](docs/thumbs/screenshot-create.jpg)](docs/screenshot-create.png)

## Quick Start

**Choose how to open ComfyAgent.** With a remote GPU, only the server needs ComfyUI, model weights and custom nodes. Your computer does not need a dedicated GPU.

- **Windows x64 desktop** — Extract the entire [Windows ZIP](https://github.com/IvenKooLab/comfy-agent/releases/latest/download/ComfyAgent-win64.zip) and run `ComfyAgent.exe`. The desktop window requires WebView2.
- **Browser on macOS (including Apple silicon), Linux or other ARM devices with Python** — Install Python 3.13 and extract the [source ZIP](https://github.com/IvenKooLab/comfy-agent/archive/refs/heads/main.zip). In the folder containing `server.py`, run `python3 server.py --open` and keep the terminal open. If the browser does not open, visit [ComfyAgent](http://127.0.0.1:8190) or use the URL printed in the terminal.

**Connect and generate your first result**

1. Open **Launcher**, choose Local or Cloud, enter the ComfyUI URL, test and save. See **Docs** for SSH tunnel instructions.
2. In **Create**, choose image or video, a workflow and a model available on that machine. Enter a prompt and generate.
3. Track progress in **Runs** and download remote outputs there. Gallery scans the configured local output folder.

| Target | Connect | Stop |
| --- | --- | --- |
| Local | The default is `http://127.0.0.1:8188`. Set the ComfyUI directory and Python executable to start it from Launcher. | Stop the local service in Launcher. |
| Cloud / remote GPU | Start ComfyUI on the server first. Use its HTTPS URL or a local SSH tunnel. | Shut down the instance in the provider console and check billing. |

Launcher sets the default target. Canvas nodes can override it. Finish current jobs and save results before switching. Closing the window or switching back to local leaves cloud billing active while the instance runs. Remote jobs send your workflow and selected inputs to that server.

For a remote ComfyUI listening on `127.0.0.1:8188`, replace the SSH port, user and hostname below. Keep the terminal open and use `http://127.0.0.1:18188` in cloud mode.

```bash
ssh -N -L 127.0.0.1:18188:127.0.0.1:8188 -p 22 user@gpu.example.com
```

## Features

### Create and organize assets

- 🎨 **Images and video** — choose a Flux, MOSS-Image, FLUX 3 Klein or MiniMax H3 workflow, style preset, character and seed. The workflow determines duration, resolution and audio.
- **Optional prompt enhancement** uses your configured language model to rewrite Chinese descriptions in English. Without a key or if the model call fails, the app tries an online translation service. Disable Chinese-to-English translation in Create to skip that service.
- 👤 **Characters** — lock strings, reference images and **character LoRA binding** (auto-injected into image workflows, strength adjustable); ControlNet plan notes per character
- 🖼️ **Gallery** — live masonry, hover video preview, batch archive/delete, PNG parameter parsing, folder filters
- 🧩 **Infinite Canvas** (`0`) — arrange gallery assets, text, images, video, audio and generation nodes. Double-click empty space to add nodes, link text, reference images or a video’s last frame, choose local/cloud GPU and model per generation node, and receive outputs back on the board automatically. Boards are saved locally in `data/canvas.json`.

### Workflows, models and jobs

- 📚 **Templates** — preview official ComfyUI templates, load them into the editor, expand supported single-level subgraphs such as SCAIL-2 and check for missing local models.
- 🔧 **Workflow editor** — drag, link, snap and validate nodes. Import UI or API JSON, extract workflows from PNGs or upload media next to file inputs.
- ⬢ **Models** — preset suites (SCAIL-2, MiniMax H3, MOSS-Image, FLUX 3 Klein) with **one-click resumable downloads** and live progress; browse local model dirs by category with search; opening a template that needs missing models offers a one-jump download
- 📋 **Runs** — queue, progress, ETA, one-click retry, GPU time ledger
- ☁️ **Cloud GPU** — switch targets in Create and download remote results in Runs. Model downloads go to the local machine. Install remote weights separately.

### Storyboards and video production

- 🎬 **Shot queue** — split episodes into shots, set priorities and submit batches. Continue from a previous shot’s last frame, anchor both ends with H3 FL2V or use up to nine image and three audio references.
- 🔍 **Preflight** — check prompt structure, shot feasibility, frame dimensions and similarity. Review shots with an optional vision model, compare color and grayscale palettes and align edits to the soundtrack BPM.
- 🎞️ **Finishing** — manage scenes and audio, assemble vertical 9:16 episodes, mix music, burn subtitles, export SRT files and edit lists, and review batch and episode statistics. Local media processing and video thumbnails require FFmpeg.

### Desktop tools and automation

- 🚀 **Launcher** — save and test local and remote endpoints. Local mode adds start, stop, updates, model and custom node inventories, diagnostics and logs.
- 🗂️ **Knowledge** — Obsidian archiving, stats, graph view, full-text search
- 🤖 **Assistant** — natural-language control with multi-step actions; deterministic local entity resolution (typo-tolerant) runs before the LLM, `@` binds a workflow / character / style by explicit ID, multi-step plans resume from a breakpoint, and gallery adoption signals are recorded for style/quality analytics
- 🖥️ **Desktop, docs and help** — use the system tray, switch between Chinese and English, browse the built-in offline **Docs** center (local/cloud setup, SSH tunnels, canvas video generation and troubleshooting, searchable with one-click Markdown copy) alongside bilingual help, and check queue and hardware readings in the status bar. The MCP integration below supports status checks and generation.

## Screenshots

Select a thumbnail for the full image.

**Setup Wizard**

[![wizard](docs/thumbs/screenshot-wizard.jpg)](docs/screenshot-wizard.png)

**Infinite Canvas**

[![canvas](docs/thumbs/screenshot-canvas.jpg)](docs/screenshot-canvas.png)

**Templates**

[![templates](docs/thumbs/screenshot-templates.jpg)](docs/screenshot-templates.png)

**Pipeline**

[![pipeline](docs/thumbs/screenshot-pipeline.jpg)](docs/screenshot-pipeline.png)

**Launcher**

[![launcher](docs/thumbs/screenshot-launcher-demo.jpg)](docs/screenshot-launcher-demo.png)

**Documentation**

[![docs](docs/thumbs/screenshot-docs-demo.jpg)](docs/screenshot-docs-demo.png)

**Models**

[![models](docs/thumbs/screenshot-models.jpg)](docs/screenshot-models.png)

**Knowledge (Obsidian)**

[![obsidian](docs/thumbs/screenshot-obsidian.jpg)](docs/screenshot-obsidian.png)

**Assistant**

[![agent](docs/thumbs/screenshot-agent.jpg)](docs/screenshot-agent.png)

**Help**

[![help](docs/thumbs/screenshot-help.jpg)](docs/screenshot-help.png)

**Settings**

[![settings](docs/thumbs/screenshot-settings-demo.jpg)](docs/screenshot-settings-demo.png)

**About**

[![about](docs/thumbs/screenshot-about.jpg)](docs/screenshot-about.png)

## MCP Server

Start ComfyAgent, then add this configuration to your MCP client. Replace the script path with your checkout location. The script requires Python.

`query_status` · `list_workflows` · `search_gallery` · `submit_generation`

```json
{
  "mcpServers": {
    "comfyagent": {
      "command": "python",
      "args": [
        "C:/path/to/comfy-agent/mcp_server.py"
      ],
      "env": {
        "COMFYAGENT_URL": "http://127.0.0.1:8190"
      }
    }
  }
}
```

## Development

Use Python 3.13. Browser mode uses the standard library. Desktop mode also requires pywebview, pystray and Pillow.

```bash
python server.py --open
python -m unittest discover
python app.py
```

## Credits

The local H3 short-drama pipeline (v1.9.0: reference-to-video, dialogue tagging rules,
reaction-shot checks, SRT/edit-sheet export) was inspired by **Miller ([@TuyetloanP81840](https://x.com/TuyetloanP81840))**'s
hands-on guide *"Making an AI short drama alone with Claude + H3"* -
[read the original article](https://x.com/TuyetloanP81840/status/2119326884505043274).
Thank you for publishing the full workflow and the pitfall list.

## Contributing

Issues and PRs welcome (English or Chinese):

1. Fork → branch → commit → PR
2. Describe the problem you solve and how to verify it
3. Backend changes must stay on the zero-third-party-dependency principle (Python stdlib only)

## License

[MIT](LICENSE) © 2026 IvenKooLab
