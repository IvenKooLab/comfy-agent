import { getLang } from "./i18n.js";
import { copyText } from "./gallery.js";

const pick = (zh, en) => getLang() === "en" ? en : zh;
const $ = selector => document.querySelector(selector);
const tunnel = "ssh -N -L 127.0.0.1:18188:127.0.0.1:8188 -p 12345 user@gpu.example.com";

function chapters() {
  const setup = pick("连接 ComfyUI", "Connect ComfyUI");
  const work = pick("开始创作", "Create");
  return {
    local: [setup, pick("使用本机显卡", "Use this computer"),
      pick("模型和 ComfyUI 都装在这台电脑上时，选择「本机」。", "Choose Local when ComfyUI and your models are installed here."),
      [pick("启动服务", "Start the server"), pick("已能打开 ComfyUI 的用户可跳过启动。否则先保存并切换到本机，在下方填入包含 main.py 的目录和安装了依赖的 Python 解释器，保存后点启动。", "Skip this if ComfyUI is already running. Otherwise save and switch to Local, enter the folder containing main.py and the Python interpreter with its dependencies below, save and start.")],
      [pick("填写地址", "Enter the URL"), pick("复制 ComfyUI 窗口的服务地址，通常是 http://127.0.0.1:8188。端口以启动日志为准。不要填 ComfyAgent 自己的网址。", "Use the ComfyUI server URL, usually http://127.0.0.1:8188. Check the port in the startup log. Avoid the ComfyAgent page URL.")],
      [pick("确认连接", "Verify"), pick("点「测试 ComfyUI 连接」，成功后点「保存并切换」。进入「创作」，选择已安装的模型。", "Test the connection, then save and switch. Open Create and select an installed model.")]],
    cloud: [setup, pick("使用云端 GPU", "Use a cloud GPU"),
      pick("ComfyAgent 留在本机，云端负责生成。参考素材会上传到所选服务器。", "ComfyAgent stays here. The selected server receives your reference files and runs generation."),
      [pick("在云端启动", "Start remotely"), pick("在租用平台开机，按镜像说明启动 ComfyUI，确认模型已下载。记下日志里的端口，例如 8188。", "Start the instance and ComfyUI using the image instructions. Verify model downloads and note the server port, e.g. 8188.")],
      [pick("获取服务地址", "Find the URL"), pick("填写受访问保护的 ComfyUI HTTPS 地址，或按「SSH 隧道」一节转发后填 http://127.0.0.1:18188。不要粘贴登录命令或密码。", "Enter a protected ComfyUI HTTPS URL, or follow SSH tunnel and use http://127.0.0.1:18188. Never paste a login command or password here.")],
      [pick("测试并切换", "Test and switch"), pick("测试连接成功后点「保存并切换」，核对显卡名称。到「创作」选云端模型，在「任务」下载成片。用完回租用平台关机。", "Test, save and switch. Verify the GPU name, choose a cloud model in Create and download from Runs. Stop the instance at the provider when done.")]],
    ssh: [setup, pick("SSH 隧道与端口", "SSH tunnel and ports"),
      pick("只有 SSH 登录信息时，用隧道让本机访问远端 ComfyUI。", "Use a tunnel when you only have SSH access."),
      [pick("替换示例", "Adapt the example"), pick("从平台的 SSH 登录指令取出端口、用户名和主机名，替换 12345 和 user@gpu.example.com。把 8188 改成远端 ComfyUI 实际端口。", "Replace 12345 and user@gpu.example.com using the provider’s SSH login command. Change 8188 to the remote ComfyUI port."), tunnel],
      [pick("在本机终端运行", "Run in a local terminal"), pick("核对主机指纹后登录，保持终端打开。登录后没有新输出属于正常现象。18188 是本机端口，若被占用，请同时修改命令和启动器地址。", "Verify the host fingerprint and sign in. Leave the terminal open even if silent. If local port 18188 is busy, change it in both the command and launcher.")],
      [pick("回到启动器", "Back in Launcher"), pick("选择云端，填 http://127.0.0.1:18188 并测试。这里的 127.0.0.1 指运行 ComfyAgent 的电脑，隧道会把请求转发给云端。关闭终端不会关闭计费实例。", "Choose Cloud and test http://127.0.0.1:18188. The tunnel forwards requests from the computer running ComfyAgent. Closing it does not power off the billed instance.")]],
    canvas: [work, pick("画布生成视频", "Generate a canvas video"),
      pick("从一句描述开始，先试一个短镜头。", "Start with a single short shot."),
      [pick("添加节点", "Add nodes"), pick("双击画布空白处，添加文本和视频生成节点。输入「雪夜，路灯下的雪花缓慢飘落」，将文本输出连到生成节点。", "Double-click empty space to add text and video generation nodes. Enter “Snow falling slowly under a street lamp” and connect the text output to the generator.")],
      [pick("选择模型", "Choose a model"), pick("核对生成节点的本机或云端目标，选该设备上可用的视频模型，再点生成。完成后在画布上预览视频。", "Verify the local or cloud target on the node, select a video model available there and generate. Preview the result on the canvas.")]],
    errors: [pick("排查问题", "Troubleshooting"), pick("连接失败或缺少模型", "Connection or model issues"),
      pick("先确认服务可访问，再检查工作流依赖。", "Check access first and workflow dependencies second."),
      [pick("连接失败", "Connection failed"), pick("在运行 ComfyAgent 的电脑上打开所填地址。如果出现登录页，检查访问权限或改用 SSH 隧道。连接被拒绝时核对端口、隧道和 ComfyUI 进程。", "Open the URL on the ComfyAgent host. For login pages check access or use SSH. For refused connections check ports, tunnel and ComfyUI process.")],
      [pick("在线但生成失败", "Online but generation fails"), pick("查看任务报错，在实际执行的机器上补齐模型和自定义节点，重启 ComfyUI 后重新测试。本机模型库和画廊不会自动同步到云端。", "Read the task error. Install missing models and nodes on the execution host, restart ComfyUI and retest. Local models and gallery do not sync to the cloud.")]]
  };
}

let current = "local";
function openChapter(key) {
  current = key;
  $("#manual-search").value = "";
  render();
  location.hash = "docs";
}

export function showGuide(cloud) {
  const key = cloud ? "cloud" : "local";
  const [, title, intro, ...steps] = chapters()[key];
  const guide = $("#gpu-guide");
  guide.innerHTML = `<div class="row"><h3>${title}</h3><button class="btn sm">${pick("查看文档", "Read guide")} →</button></div>
    <p>${intro}</p><ol>${steps.map(([name, body]) => `<li><strong>${name}</strong><p>${body}</p></li>`).join("")}</ol>
    ${cloud ? '<button class="btn sm">SSH '+pick("隧道示例", "tunnel example")+' →</button>' : ""}`;
  guide.querySelector("button").onclick = () => openChapter(key);
  if (cloud) guide.lastElementChild.onclick = () => openChapter("ssh");
}

function render() {
  const search = $("#manual-search");
  search.placeholder = pick("搜索文档或端口", "Search guides or ports");
  search.setAttribute("aria-label", search.placeholder);
  $(".manual-index h2").textContent = pick("文档中心", "Documentation");
  const pages = chapters();
  const matches = Object.keys(pages).filter(key =>
    pages[key].flat().join(" ").toLowerCase().includes(search.value.trim().toLowerCase()));
  const nav = $(".manual-index nav");
  const article = $(".manual article");
  nav.replaceChildren();
  article.scrollTop = 0;
  if (!matches.length) {
    article.textContent = pick("没有匹配的文档，请换个关键词。", "No matching guides. Try another keyword.");
    return;
  }
  if (!matches.includes(current)) current = matches[0];
  let previous;
  for (const key of matches) {
    const [group, name] = pages[key];
    if (group !== previous) nav.appendChild(document.createElement("h3")).textContent = group;
    previous = group;
    const button = document.createElement("button");
    button.textContent = name;
    if (key === current) button.setAttribute("aria-current", "page");
    button.onclick = () => { current = key; render(); article.focus(); };
    nav.append(button);
  }
  const [group, title, intro, ...steps] = pages[current];
  article.innerHTML = `<div class="row"><span class="muted">${pick("使用指南", "Guide")} / ${group}</span>
    <button class="btn sm">${pick("复制 Markdown", "Copy Markdown")}</button></div>
    <h1>${title}</h1><p>${intro}</p><hr>
    ${steps.map(([name, body, code], i) => `<h2>${i+1}. ${name}</h2><p>${body}</p>${code ? "<pre>"+code+"</pre>" : ""}`).join("")}
    <footer><a class="btn primary" href="#launcher">${pick("打开启动器", "Open Launcher")} →</a>
    ${current === "cloud" ? '<button class="btn">'+pages.ssh[1]+'</button>' : ""}
    ${current === "canvas" ? '<a class="btn" href="#canvas">'+pick("打开画布","Open canvas")+'</a>' : ""}</footer>`;
  if (current === "cloud") article.querySelector("footer button").onclick = () => openChapter("ssh");
  article.querySelector("button").onclick = async e => {
    const btn = e.currentTarget;
    const markdown = ["# "+title, intro, ...steps.flatMap(([name, body, code]) =>
      ["## "+name, body, ...(code ? ["    "+code] : [])])].join("\n\n");
    btn.textContent = await copyText(markdown) ? pick("已复制", "Copied") : pick("复制失败", "Copy failed");
  };
}

export function initDocs() {
  $("#manual-search").oninput = render;
  const refresh = () => {
    render();
    showGuide($("#view-launcher .gpu-choice").value === "cloud");
  };
  window.addEventListener("langchange", refresh);
  refresh();
}
