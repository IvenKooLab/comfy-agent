# ComfyAgent · AI 创作台

[English](README.en.md) | 简体中文

[![Release](https://img.shields.io/github/v/release/IvenKooLab/comfy-agent)](https://github.com/IvenKooLab/comfy-agent/releases)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows-blue)](#快速开始)
[![comfy-agent](https://img.shields.io/badge/featured_in-awesome--alternative--uis--for--comfyui-8A2BE2?logo=githubsponsors&logoColor=white)](https://github.com/light-and-ray/awesome-alternative-uis-for-comfyui#-comfyagent)

本地优先的 AI 创作台：一个原生窗口管理你的 ComfyUI —— 中文提示词生图/生视频、成果画廊、无限画布、可视化工作流、600+ 模板库、模型管理、任务队列、产线批次、Obsidian 知识库、硬件监控。

**云端 GPU** · 在启动器选择「云端 / 远程 GPU」，测试并保存已启动的 ComfyUI 地址（HTTPS 或 SSH 隧道）。创作页可切换本机与云端、选择模型。切换对整个工作台生效，参考素材会上传到目标机器。请在任务页下载成片，云主机需在服务商控制台关机。

## 为什么是它

- 🖥️ **桌面产品**：双击 exe = 原生窗口 + 系统托盘，关窗最小化、再点托盘唤回；单实例；无控制台黑框
- 🔒 **本地优先**：生成全程在你的显卡上，数据不出机器
- 🪶 **零依赖技术栈**：纯 Python 标准库后端 + 原生 JS 前端，发布包仅 ~10MB
- 🌐 **中英双语**：全站界面一键切换，内置帮助同步双语

## 功能

- 🎨 **创作**：中文输入自动增强为英文提示词（GLM 精修，MyMemory 兜底）→ Flux / **MOSS-Image** / **FLUX 3 Klein**（2026-10 双新开源，已内置）生图 / H3 W4A8 生视频（640×352·5秒·4步·原生音频）；🎨 12 种风格 SOP、👤 角色锁定串、🖼️ 图/视频双模式
- 👤 **角色资产库**：锁定串 + 参考图 + **角色 LoRA 绑定**（生图工作流自动注入，强度可调）+ ControlNet 方案备注
- 🖼️ **画廊**：实时瀑布流、视频悬浮预览、批量归档/删除、PNG 内嵌参数解析、📁 文件夹筛选
- 📚 **模板库**：ComfyUI 官方 600+ 模板（9 大分类），真实实例图预览，一键载入编辑器；官方 subgraph 新模板（SCAIL-2 角色动画等）自动展开直连；打开缺模型的模板自动检测并引导下载
- 🔧 **工作流**：SVG 节点可视化编辑（拖拽连线/网格吸附/节点校验）；内置 Flux / MOSS-Image / FLUX 3 Klein / H3 工作流；导入 UI/API JSON 或 PNG 提取；文件参数旁「上传…」直传本地媒体
- 🧩 **无限画布**（快捷键 `0`）：对标 LibTV 的自由编排画布 —— 文本/图片/视频/音频/生成节点可无限平移缩放、拖拽连线、框选整理；画廊素材一键加入画布，生成节点出图后自动回填；状态保存在本地 `data/canvas.json`
- ⬢ **模型管理**：预设套件（SCAIL-2 / MiniMax H3 / MOSS-Image / FLUX 3 Klein）一键断点续传下载（实时进度）；本地模型按目录分类浏览/搜索/打开文件夹
- 📋 **任务**：队列/进度/ETA/失败一键重试/GPU 耗时账本
- 🎬 **产线**：分集脚本解析 → 镜头清单 → 批量排队 → 拼接成片（含 BGM 混音）；🖼️ 镜头关键帧锁脸（i2v）、↳ **镜头接龙**（抽上一镜尾帧续拍，长镜头无缝衔接）、⏫ **优先级排队**、🌐 场景库、🎵 音频资产、💬 字幕烧入、📊 集数聚合统计
  - **出片前门禁**：首尾帧双锚定（H3 FL2V，按镜头自动切换）、七段式提示词校验、可拍性 lint、首尾帧尺寸与相似度检查；fail 级拦下排队（可强制提交），另有可选视觉模型审核、色板总表（含黑白明暗对照）、原曲 BPM 节拍对齐、参考生视频（9 图 3 音）与 9:16 竖屏短剧、SRT/剪辑单导出、批次复盘
- 🚀 **启动器**：ComfyUI 启停/版本检查与一键更新/模型盘点/自定义节点/环境诊断（torch·triton·sage 版本探测）/日志；设置页一键直达原生 ComfyUI 网页
- 🗂️ **知识库**：Obsidian 归档/统计/双链关系图/全库搜索预览
- 🤖 **助手**：中文指令直达；本机实体确定性解析优先（打错字自动纠错，命不中才调 LLM）、输入 `@` 按显式 ID 绑定工作流/角色/风格跳过猜测、多步动作序列落盘并可断点续跑、画廊采纳信号自动记录用于风格/质量量化
- 📖 **内置帮助**：50+ 问答覆盖全部模块，可搜索，中英双语
- 📊 全局**硬件状态条**：GPU 利用率/温度/显存/内存/队列（nvidia-smi，2s 刷新）

## 安装使用

1. 从 [Releases](https://github.com/IvenKooLab/comfy-agent/releases/latest) 下载/解压 `ComfyAgent-win64.zip`
2. 双击 `ComfyAgent.exe` —— 原生窗口自动打开（首次有 30 秒设置向导）
3. 关窗最小化到托盘，托盘菜单可退出

前提：本机 ComfyUI（默认 127.0.0.1:8188）；ffmpeg 在 PATH（视频海报帧）；WebView2 运行时。

## MCP Server（外部 Agent 接入）

内置零依赖 MCP 服务器（stdio + JSON-RPC 2.0），把本机 ComfyAgent 暴露给任何 MCP host（ZCode / Claude Desktop / Cursor 等）：

| 工具 | 说明 |
|---|---|
| `query_status` | 查询 ComfyUI 在线状态、执行/排队数、显存 |
| `submit_generation` | 提交生成（image=Flux / video=H3，中文自动增强，count≤4） |
| `list_workflows` | 工作流列表（含草稿/成片档位与耗时） |
| `search_gallery` | 搜索本地画廊成果 |

配置（mcpServers 片段，需要 ComfyAgent 正在运行）：

```json
"comfyagent": {
  "command": "python",
  "args": ["<repo路径>/mcp_server.py"],
  "env": { "COMFYAGENT_URL": "http://127.0.0.1:8190" }
}
```

## 界面一览

截图由 `python tools/capture_shots.py` 生成（无头 Edge/Chrome，零额外依赖；脚本会起一个带演示数据的临时实例，不动你自己的 `data/`）。

**开屏向导**

![](docs/thumbs/screenshot-wizard.jpg)

**创作**

![](docs/thumbs/screenshot-create.jpg)

**模板库**

![](docs/thumbs/screenshot-templates.jpg)

**产线**

![](docs/thumbs/screenshot-pipeline.jpg)

**启动器**

![](docs/thumbs/screenshot-launcher.jpg)

**模型管理**

![](docs/thumbs/screenshot-models.jpg)

**知识库（Obsidian）**

![](docs/thumbs/screenshot-obsidian.jpg)

**助手**

![](docs/thumbs/screenshot-agent.jpg)

**帮助**

![](docs/thumbs/screenshot-help.jpg)

**设置**

![](docs/thumbs/screenshot-settings.jpg)

**关于**

![](docs/thumbs/screenshot-about.jpg)

## 开发

```bash
python server.py --open   # 源码模式（浏览器打开）
python app.py             # 桌面壳模式
bash build_exe.sh         # 构建产品 exe
```

架构与迭代史见 [CHANGELOG.md](CHANGELOG.md)。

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
