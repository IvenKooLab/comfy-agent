# ComfyAgent · AI 创作台

[English](README.en.md) | 简体中文

[![Release](https://img.shields.io/github/v/release/IvenKooLab/comfy-agent)](https://github.com/IvenKooLab/comfy-agent/releases)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows-blue)](#快速开始)
[![comfy-agent](https://img.shields.io/badge/featured_in-awesome--alternative--uis--for--comfyui-8A2BE2?logo=githubsponsors&logoColor=white)](https://github.com/light-and-ray/awesome-alternative-uis-for-comfyui#-comfyagent)

ComfyAgent 是 Windows 上的 ComfyUI 创作台。你可以在同一个窗口里写提示词、选择工作流、提交任务和查看成片。生成任务由你连接的 ComfyUI 执行，可以用本机显卡，也可以用云端 GPU。

[下载 Windows 版](https://github.com/IvenKooLab/comfy-agent/releases/latest/download/ComfyAgent-win64.zip) · [更新日志](CHANGELOG.md) · [报告问题](https://github.com/IvenKooLab/comfy-agent/issues)

[![创作页切换本机和云端 GPU](docs/thumbs/screenshot-create.jpg)](docs/screenshot-create.png)

## 快速开始

1. 完整解压 Windows 压缩包，运行 `ComfyAgent.exe`。桌面窗口依赖 WebView2。压缩包附带工作流示例，ComfyUI、模型权重和自定义节点需另行安装在执行任务的机器上。
2. 打开**启动器**，按下表选择运行位置，测试连接后保存。
3. 在**创作**页选择图片或视频、工作流和模型，输入提示词并生成。先用目标机器上已经跑通过的工作流试一次。
4. 在**任务**页查看进度和结果。远程成片需要手动下载，本机画廊只扫描设置中的输出目录。

| 运行位置 | 如何连接 | 如何停止 |
| --- | --- | --- |
| 本机 | 默认地址为 `http://127.0.0.1:8188`。如需从启动器启动，先填好 ComfyUI 目录和 Python 路径。 | 在启动器停止本机服务。 |
| 云端 / 远程 GPU | 先在远端启动 ComfyUI，填写可访问的 HTTPS 地址或 SSH 隧道的本机地址。 | 在云平台控制台关机并确认计费状态。 |

运行位置对整个工作台生效。切换前先等当前任务完成并保存结果。切回本机或关闭桌面窗口不会关闭云主机。远程模式会把任务和选中的参考素材发送到目标机器。

如果远端 ComfyUI 监听 `127.0.0.1:8188`，可在本机终端建立隧道。替换 SSH 端口、用户名和主机名，保持终端开启，在启动器选择云端并填写 `http://127.0.0.1:18188`。

```bash
ssh -N -L 127.0.0.1:18188:127.0.0.1:8188 -p 22 user@gpu.example.com
```

## 功能

- **图片和视频创作**可搭配风格预设、角色描述、参考素材和随机种子。分辨率、时长、音频与显存需求取决于工作流和模型。
- **提示词增强**可选用你配置的语言模型，把中文描述改写成英文提示词。未配置密钥或调用失败时，程序会尝试在线翻译。如果不希望提示词交给翻译服务，请关闭创作页的中译英开关。
- **工作流与模型**支持导入 JSON、读取 PNG 中的工作流、编辑节点和浏览模板。模型管理页用于本机文件。云端模型需在远端安装，创作页可选择加载节点列出的模型。
- **无限画布和画廊**可整理素材、连接生成节点、查看本地作品和归档到 Obsidian。视频缩略图和字幕处理需要在本机安装 FFmpeg 并加入 PATH。
- **分镜产线**支持拆解脚本、批量排队、检查镜头提示词，以及导出字幕和剪辑单。

## 界面一览

点击缩略图查看原图。

**开屏向导**

[![wizard](docs/thumbs/screenshot-wizard.jpg)](docs/screenshot-wizard.png)

**模板库**

[![templates](docs/thumbs/screenshot-templates.jpg)](docs/screenshot-templates.png)

**产线**

[![pipeline](docs/thumbs/screenshot-pipeline.jpg)](docs/screenshot-pipeline.png)

**启动器**

[![launcher](docs/thumbs/screenshot-launcher-demo.jpg)](docs/screenshot-launcher-demo.png)

**模型管理**

[![models](docs/thumbs/screenshot-models.jpg)](docs/screenshot-models.png)

**知识库（Obsidian）**

[![obsidian](docs/thumbs/screenshot-obsidian.jpg)](docs/screenshot-obsidian.png)

**助手**

[![agent](docs/thumbs/screenshot-agent.jpg)](docs/screenshot-agent.png)

**帮助**

[![help](docs/thumbs/screenshot-help.jpg)](docs/screenshot-help.png)

**设置**

[![settings](docs/thumbs/screenshot-settings-demo.jpg)](docs/screenshot-settings-demo.png)

**关于**

[![about](docs/thumbs/screenshot-about.jpg)](docs/screenshot-about.png)

## MCP 接入

先运行 ComfyAgent，再将以下配置加入 MCP 客户端，替换脚本路径。脚本随源码提供，需要 Python。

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

## 开发

推荐 Python 3.13。浏览器模式只需标准库，桌面模式另需 pywebview、pystray 和 Pillow。

```bash
python server.py --open
python -m unittest discover
python app.py
```

## 致谢

本项目的本地 H3 短剧链路（v1.9.0：参考生视频、台词规范预检、反应镜头检查、SRT/剪辑单导出）
灵感来自 **Miller（[@TuyetloanP81840](https://x.com/TuyetloanP81840)）** 的实操教程
《用 Claude + H3 一个人拍 AI 短剧》——[原帖地址](https://x.com/TuyetloanP81840/status/2119326884505043274)。
感谢作者公开完整流程与踩坑清单。

## 贡献

欢迎 Issue 与 PR（中英文均可）：

1. Fork 本仓库 → 新建分支 → 提交改动 → 发起 PR
2. 描述清楚「解决什么问题 / 怎么验证」即可
3. 改动涉及后端时请保持零第三方依赖原则（Python 标准库）

## License

[MIT](LICENSE) © 2026 IvenKooLab
