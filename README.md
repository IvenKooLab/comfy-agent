# ComfyAgent · AI 创作台

[English](README.en.md) | 简体中文

[![Release](https://img.shields.io/github/v/release/IvenKooLab/comfy-agent)](https://github.com/IvenKooLab/comfy-agent/releases)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-blue)](#快速开始)
[![comfy-agent](https://img.shields.io/badge/featured_in-awesome--alternative--uis--for--comfyui-8A2BE2?logo=githubsponsors&logoColor=white)](https://github.com/light-and-ray/awesome-alternative-uis-for-comfyui#-comfyagent)

ComfyAgent 是支持 Windows、macOS（含 Apple 芯片）、Linux 及 ARM 设备的 ComfyUI 创作台（提供浏览器版与 Windows 桌面版）。你可以在同一个窗口里写提示词、选择工作流、提交任务和查看成片。生成任务由你连接的 ComfyUI 执行，可以用本机显卡，也可以用云端 GPU。

[下载 Windows 版](https://github.com/IvenKooLab/comfy-agent/releases/latest/download/ComfyAgent-win64.zip) · [macOS / Linux / ARM 浏览器版](#快速开始) · [更新日志](CHANGELOG.md) · [报告问题](https://github.com/IvenKooLab/comfy-agent/issues)

[![创作页切换本机和云端 GPU](docs/thumbs/screenshot-create.jpg)](docs/screenshot-create.png)

## 快速开始

**先选一种方式打开 ComfyAgent。** 用云端 GPU 时，只需在云端安装 ComfyUI、模型权重和自定义节点。本机没有独立显卡也能创作。

- **Windows x64 桌面版** · 完整解压 [Windows 压缩包](https://github.com/IvenKooLab/comfy-agent/releases/latest/download/ComfyAgent-win64.zip)，运行 `ComfyAgent.exe`。桌面窗口需要 WebView2。
- **浏览器版** · 适用于 macOS（含 Apple 芯片）、Linux 和其他能运行 Python 的 ARM 设备。安装 Python 3.13，解压[源码包](https://github.com/IvenKooLab/comfy-agent/archive/refs/heads/main.zip)，在包含 `server.py` 的目录打开终端，运行 `python3 server.py --open`，使用期间保持终端开启。若浏览器没有自动打开，访问[本机创作台](http://127.0.0.1:8190)，端口以终端输出为准。

**连接 ComfyUI，生成第一份作品**

1. 打开**启动器**，按下表选择本机或云端，填写 ComfyUI 地址，测试成功后点**保存并切换**。只有 SSH 登录信息时，打开**文档 → SSH 隧道与端口**查看示例。
2. 在**创作**页选择图片或视频，选一个已在目标机器上跑通的工作流和对应模型，输入提示词并生成。
3. 在**任务**页查看进度并下载远程成片。**画廊**只扫描设置中的本机输出目录。

| 运行位置 | 如何连接 | 如何停止 |
| --- | --- | --- |
| 本机 | 默认地址为 `http://127.0.0.1:8188`。如需从启动器启动，先填好 ComfyUI 目录和 Python 路径。 | 在启动器停止本机服务。 |
| 云端 / 远程 GPU | 先在远端启动 ComfyUI，填写可访问的 HTTPS 地址或 SSH 隧道的本机地址。 | 在云平台控制台关机并确认计费状态。 |

启动器设置默认运行位置，画布生成节点可单独选择。切换前先等当前任务完成并保存结果。切回本机或关闭桌面窗口不会关闭云主机。远程模式会把任务和选中的参考素材发送到目标机器。

如果远端 ComfyUI 监听 `127.0.0.1:8188`，可在本机终端建立隧道。替换 SSH 端口、用户名和主机名，保持终端开启，在启动器选择云端并填写 `http://127.0.0.1:18188`。

```bash
ssh -N -L 127.0.0.1:18188:127.0.0.1:8188 -p 22 user@gpu.example.com
```

## 功能

### 创作与素材

- 🎨 **图片与视频**可选 Flux、MOSS-Image、FLUX 3 Klein 和 MiniMax H3 等工作流，搭配风格预设、角色和随机种子。视频时长、分辨率和音频由工作流决定。
- **提示词增强**可选用你配置的语言模型，把中文描述改写成英文提示词。未配置密钥或调用失败时，程序会尝试在线翻译。如果不希望提示词交给翻译服务，请关闭创作页的中译英开关。
- 👤 **角色资产库**：锁定串 + 参考图 + **角色 LoRA 绑定**（生图工作流自动注入，强度可调）+ ControlNet 方案备注
- 🖼️ **画廊**：实时瀑布流、视频悬浮预览、批量归档/删除、PNG 内嵌参数解析、📁 文件夹筛选
- 🧩 **无限画布**（快捷键 `0`）把画廊素材、文字、图片、视频、音频和生成节点放在同一块画布上。双击空白添加节点，连入文本、参考图或视频尾帧，每个生成节点可独立选择本机/云端 GPU 与模型，出图后自动回填并连线。画布保存在本地 `data/canvas.json`。

### 工作流、模型与任务

- 📚 **模板库**可预览 ComfyUI 官方模板并载入编辑器。支持展开 SCAIL-2 等模板中的单层子图，打开模板时可检查本机缺少的模型。
- 🔧 **工作流编辑器**支持拖拽连线、网格吸附和节点校验。可导入 UI 或 API 格式的 JSON、从 PNG 提取工作流，或在文件参数旁上传素材。
- ⬢ **模型管理**：预设套件（SCAIL-2 / MiniMax H3 / MOSS-Image / FLUX 3 Klein）一键断点续传下载（实时进度）；本地模型按目录分类浏览/搜索/打开文件夹
- 📋 **任务**：队列/进度/ETA/失败一键重试/GPU 耗时账本
- ☁️ **云端 GPU**可从创作页切换。模型管理页下载到本机，远端权重需另行安装。任务页支持预览和下载远程结果。

### 分镜与短剧产线

- 🎬 **分镜排队**将分集脚本拆成镜头清单，设置优先级并批量提交。可以指定关键帧、用上一镜尾帧续拍，或用 H3 FL2V 指定首尾帧。参考生视频支持最多 9 张图片和 3 段音频。
- 🔍 **出片前检查**覆盖七段式提示词、镜头可拍性、首尾帧尺寸与相似度。可选视觉模型审核，用色板和黑白对照检查明暗，按原曲 BPM 对齐节拍。
- 🎞️ **成片与复盘**支持 9:16 竖屏短剧、场景和音频素材管理、镜头拼接、背景音乐混音、字幕烧入、SRT 和剪辑单导出、分集统计与批次复盘。视频缩略图和本地音视频处理需要 FFmpeg。

### 桌面工具与自动化

- 🚀 **启动器**保存本机和远端地址，支持连接测试。本机模式还可启停和更新 ComfyUI、查看模型与自定义节点、诊断环境和读取日志。
- 🗂️ **知识库**：Obsidian 归档/统计/双链关系图/全库搜索预览
- 🤖 **助手**：中文指令直达；本机实体确定性解析优先（打错字自动纠错，命不中才调 LLM）、输入 `@` 按显式 ID 绑定工作流/角色/风格跳过猜测、多步动作序列落盘并可断点续跑、画廊采纳信号自动记录用于风格/质量量化
- 🖥️ **桌面、文档与帮助**支持系统托盘、中英文界面、内置离线**文档中心**（本机/云端连接、SSH 隧道、画布生视频与排障，可搜索并一键复制 Markdown）和双语帮助。底部状态栏显示队列和可用的硬件指标。外部客户端可通过下方 MCP 接口查询任务和提交生成。

## 界面一览

点击缩略图查看原图。

**开屏向导**

[![wizard](docs/thumbs/screenshot-wizard.jpg)](docs/screenshot-wizard.png)

**无限画布**

[![canvas](docs/thumbs/screenshot-canvas.jpg)](docs/screenshot-canvas.png)

**模板库**

[![templates](docs/thumbs/screenshot-templates.jpg)](docs/screenshot-templates.png)

**产线**

[![pipeline](docs/thumbs/screenshot-pipeline.jpg)](docs/screenshot-pipeline.png)

**启动器**

[![launcher](docs/thumbs/screenshot-launcher-demo.jpg)](docs/screenshot-launcher-demo.png)

**文档中心**

[![docs](docs/thumbs/screenshot-docs-demo.jpg)](docs/screenshot-docs-demo.png)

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
