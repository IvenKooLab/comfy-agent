# ComfyAgent

English | [简体中文](README.md)

[![Release](https://img.shields.io/github/v/release/IvenKooLab/comfy-agent)](https://github.com/IvenKooLab/comfy-agent/releases)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows-blue)](#quick-start)
[![comfy-agent](https://img.shields.io/badge/featured_in-awesome--alternative--uis--for--comfyui-8A2BE2?logo=githubsponsors&logoColor=white)](https://github.com/light-and-ray/awesome-alternative-uis-for-comfyui#-comfyagent)

ComfyAgent is a Windows desktop app for ComfyUI. Write prompts, choose workflows, queue jobs and review outputs in one window. Generation runs on the ComfyUI server you select, on your computer or on a remote GPU.

[Download for Windows](https://github.com/IvenKooLab/comfy-agent/releases/latest/download/ComfyAgent-win64.zip) · [Changelog](CHANGELOG.md) · [Report an issue](https://github.com/IvenKooLab/comfy-agent/issues)

[![Select a GPU in Create](docs/thumbs/screenshot-create.jpg)](docs/screenshot-create.png)

## Quick Start

1. Extract the entire ZIP and run `ComfyAgent.exe`. The desktop app requires WebView2. The ZIP includes example workflows. Install ComfyUI, weights and custom nodes on the machine that will run the jobs.
2. Open **Launcher**, select a target, test the connection and save it.
3. In **Create**, choose image or video, a workflow and a model. Start with a workflow you have already tested on that machine.
4. Check **Runs** for progress and download remote outputs. Gallery scans the configured local output folder.

| Target | Connect | Stop |
| --- | --- | --- |
| Local | The default is `http://127.0.0.1:8188`. Set the ComfyUI directory and Python executable to start it from Launcher. | Stop the local service in Launcher. |
| Cloud / remote GPU | Start ComfyUI on the server first. Use its HTTPS URL or a local SSH tunnel. | Shut down the instance in the provider console and check billing. |

Switching targets affects the entire app. Finish current jobs and save results before switching. Closing the window or switching back to local leaves cloud billing active while the instance runs. Remote jobs send your workflow and selected inputs to that server.

For a remote ComfyUI listening on `127.0.0.1:8188`, replace the SSH port, user and hostname below. Keep the terminal open and use `http://127.0.0.1:18188` in cloud mode.

```bash
ssh -N -L 127.0.0.1:18188:127.0.0.1:8188 -p 22 user@gpu.example.com
```

## Features

- **Image and video generation** supports style presets, character descriptions, references and seeds. Resolution, duration, audio and memory requirements depend on the workflow and model.
- **Optional prompt enhancement** uses your configured language model to rewrite Chinese descriptions in English. Without a key or if the model call fails, the app tries an online translation service. Disable Chinese-to-English translation in Create to skip that service.
- **Workflows and models** can be explored through templates, JSON imports, embedded PNG workflows and the node editor. Model management handles local files. Install remote weights on the server and select available loader options in Create.
- **Canvas and Gallery** organize assets, link generation nodes and archive local outputs to Obsidian. Video thumbnails and subtitle processing require FFmpeg on your local PATH.
- **Production tools** split scripts into shots, queue batches, check prompts and export subtitles and edit lists.

## Screenshots

Select a thumbnail for the full image.

**Setup Wizard**

[![wizard](docs/thumbs/screenshot-wizard.jpg)](docs/screenshot-wizard.png)

**Templates**

[![templates](docs/thumbs/screenshot-templates.jpg)](docs/screenshot-templates.png)

**Pipeline**

[![pipeline](docs/thumbs/screenshot-pipeline.jpg)](docs/screenshot-pipeline.png)

**Launcher**

[![launcher](docs/thumbs/screenshot-launcher-demo.jpg)](docs/screenshot-launcher-demo.png)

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
