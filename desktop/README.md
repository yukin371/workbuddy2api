# Windows 桌面版

支持 Windows 10（1809 及以后）/ Windows 11 x64。**推荐从 Releases 下载 `WorkBuddy2API-版本-windows-x64-setup.exe` 运行安装**：默认安装到 `%LOCALAPPDATA%\Programs\WorkBuddy2API`（可自定义目录），创建开始菜单/桌面快捷方式和卸载程序，安装后可立即启动；安装目录平铺版本命名 EXE 与 `_internal/`，用户数据仍保存在 `%LOCALAPPDATA%\WorkBuddy2API`，卸载不会删除。也可下载 `WorkBuddy2API-版本-windows-x64.zip`，解压后把版本命名 EXE 与 `_internal/` 放到同一安装目录（例如 `D:\workbuddy2api`）手动运行，双击 `WorkBuddy2API-版本-windows-x64.exe` 即可启动本地服务并打开工作台，无需安装 Python、pip、MySQL 或 Redis，也无需填写后台用户名和密码。关闭窗口后服务继续驻留托盘，可从托盘图标重新打开或停止；开机自启（`--tray`）同样会自动启动服务但保持后台驻留。可在“版本与更新”窗口、维护页“软件版本”或托盘菜单切换**开机自启**开关：开启后写入当前用户注册表 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`（值为当前 EXE 路径加 `--tray`），登录 Windows 后自动在托盘启动本地服务；升级后启动托盘会自动刷新该路径。

Python 运行时、项目全部 Python 依赖、网页、字体及图标都内置在安装目录的 `_internal/` 与主 EXE 中，采用 onedir 打包；安装目录始终只有当前版本命名的 EXE 和一份 `_internal/`，不会再按版本建子文件夹。桌面版自动使用 SQLite（WAL 模式）与内存限流，默认监听 `0.0.0.0:8790`，支持本机与局域网访问。后续优先使用 `config.json` 保存的端口；该端口被占用时先等待旧实例释放，仍被占用才临时改用空闲端口，且不会把临时端口写回配置，避免已绑定该端口的客户端（如 WorkBuddy 自定义模型）断连。API Keys 页可选择并复制检测到的局域网地址；本地应用自动进入工作台，远程管理页仍需要登录。

Node.js 22.14.0 第一次在后台自动准备：依次尝试 npmmirror、华为云镜像、Node 官方源，并校验固定 SHA256；只保留 Node 执行器与许可证，无需 npm 或安装管理员权限。下载不阻塞窗口与后台使用，失败可在版本窗口重试。设备风控 SDK 仍来自用户已安装的 WorkBuddy/CodeBuddy 客户端，项目不包含第三方账号或 SDK；使用网关需要添加自己的有效账号。

使用系统 WebView2，避免随 EXE 携带完整 Chromium。系统缺少 WebView2 时，自动从 Microsoft 官方地址下载签名验证过的安装引导程序并静默安装。首次启动需要联网，准备完后复用已安装环境，普通启动不下载运行时。上游 API 本身需要联网。窗口内下载（如「更新与备份」页的 SQLite 备份）已启用，点击后弹出系统保存对话框选择保存位置。

本地服务运行在客户端进程内的后台线程中，启动窗口时同时加载服务依赖；Turing 设备指纹预热改为后台执行（最坏等待数秒的 Node SDK 调用不会阻塞首屏）。onedir 不再在每次启动时解包，预热后的启动到 HTTP 就绪约 2–3 秒；新解压目录首次被系统安全软件扫描仍需十余秒，因此应用内更新会在下载阶段先预热新版本（反复启动 `--warmup` 直到一次启动变快），把扫描移出重启交接窗口。

## 数据与日志

手机号登录弹窗左下角的“授权页面”会在系统浏览器打开本机 `/join`，支持短信登录与官方授权页面接力。授权成功后自动入库，回到客户端刷新账号列表。授权期间保持客户端运行；本机地址只对当前电脑有效。

新版 WorkBuddy 的 `.info` 文件使用 `$wbEncrypted` 加密敏感字段。扫描本机、文件上传和手动添加会在 Windows 上调用已安装 WorkBuddy 的内置能力，在内存中解密后执行原有凭证校验；不修改客户端原文件、不弹出客户端窗口，也不在项目中携带密钥。入库后可从号池导出凭证，再导入手机或服务器。其它设备上的原始加密 `.info` 若没有匹配的客户端解密能力，会提示使用手机号/浏览器授权，不能把加密对象当作明文 token 使用。

默认目录：`%LOCALAPPDATA%\WorkBuddy2API`，与 EXE 存放位置独立。

- `workbuddy.db`：账号、API Key、调度与用量数据，升级保留。
- `config.json`：端口、随机本机鉴权信息、更新渠道、自动更新开关、便携数据备份开关 `portable_sync`（默认关闭）、可选独立 `/gw/v1` 网关密钥 `converter_api_key`。桌面界面直接打开，不要求密码；后台接口仍有鉴权。
- `runtime/`：缓存 Node，后续启动复用。
- `logs/desktop.log`：轮转日志；`logs/backend.log`：本次后台启动日志；`logs/update.log`：升级记录。
- `webview/`：本地 WebView2 缓存。

**便携数据备份（默认关闭）**：只有当你在“版本与更新”窗口或托盘菜单中主动开启“便携数据备份”开关后，程序才会把数据同步到 EXE 同目录的 `data/`（`data/workbuddy.db`、`data/config.json`、`data/data-info.json`），每 15 秒检测变更并自动同步，退出前再做一次最终同步。同步使用 SQLite 在线备份接口，WAL 模式下也能得到一致快照，不直接拷贝正在写入的数据库文件；日志、Node 缓存、更新包和 WebView2 缓存不会进入 `data/`。开关保存在本机 `config.json` 的 `portable_sync`，默认关闭，关闭时不会创建或写入 `data/`。该 `data/` 与 `%LOCALAPPDATA%\WorkBuddy2API` 分开存放，位于版本目录内，请勿上传或公开分享。

开启后，把整个版本目录复制到另一台电脑即可继承账号和配置：新电脑本机数据目录为空时，如果 `data/data-info.json` 记录着 `"portable_sync": true` 且 `data/workbuddy.db` 存在，启动时会先恢复便携数据再启动服务；同一台电脑上若便携数据时间更新也会恢复；覆盖前会将旧的本机数据库保存为 `workbuddy.db.before-portable`。关闭开关后立即停止镜像写入，并把 `data/data-info.json` 标记为 `"portable_sync": false`，这样后续即使复制文件夹到新电脑也不会再自动恢复；已有的 `data/` 文件不会被自动删除，如不再需要便携备份请手动删除该目录。`data/` 与 `workbuddy.db` 含账号凭据，请勿上传或公开分享；桌面升级只切换版本目录，不会清除这两处数据。若版本目录放在无写权限的位置（如 Program Files），开启时会提示无法写入并保持关闭；如需便携迁移和自更新，请把客户端放在有写权限的文件夹。

原部署 `.env`、数据库备份、账号 token、日志和本机虚拟环境不会进入安装包。桌面模式不读取项目 `.env`，避免误连部署数据库。

## 更新

每次打开窗口检查 [GitHub Releases](https://github.com/yukin371/workbuddy2api/releases)，发现新版本时弹出更新公告，可选择“稍后再说”或“暂不更新此版本”。在更新窗口或托盘菜单中开启**自动更新**开关后，启动时会自动检查、下载、校验并重启安装新版本（配置保存在 `config.json` 的 `auto_update`，默认关闭）。跳过某版本不影响后续新版本提醒。左下角版本号或顶部更新按钮随时可查看公告并下载最新版。网络失败仍能使用已缓存的历史记录，不强制更新。GitHub REST API 限流（HTTP 403/429，未登录每 IP 每小时 60 次）时，自动改用项目 `releases.atom` 发布源，按约定的资产名拼出下载地址并继续用 `.sha256` 校验。

点击“下载最新版”后无需再点安装：下载完成、SHA256 校验通过并解压预热后会自动退出旧进程、安装并重启。下载阶段在旧版本仍正常服务时解压到安装目录旁的临时 `_update/` 并预热新版本二进制与依赖；重启交接时更新脚本把旧 `_internal/` 改名备份、将新 `_internal/` 与版本命名的 EXE 原子换入，启动新版本完成服务启动并写入就绪标记后才视为更新成功，随后清理旧 EXE、旧校验文件、备份与 `_update/`，不留下按版本累积的目录或 `.previous` 备份。更新窗口还会列出本机保留的历史版本，可点击“回滚到此版本”在本机完成重新安装并重启，不依赖 GitHub；旧版本快照保存在用户数据目录的 `updates/history/`，默认最多保留 5 个版本。下载失败、文件校验不通过或输出目录没有写入权限时保留旧版本。若新版本立即退出、启动失败或 90 秒内未就绪，更新脚本会停止新进程、恢复旧 `_internal/` 与旧 EXE 并重新拉起旧版本，托盘提示回滚结果，无需手动恢复；记录写入用户目录 `logs/update.log` 和 `updates/last-update-result.json`。更新不清除 `%LOCALAPPDATA%\WorkBuddy2API` 和客户端目录的 `data/`。旧版按版本建文件夹的安装方式升级到平铺布局时也会迁移为单目录；本地部署脚本 `scripts/deploy_desktop_local.py` 同样调用这一份交接脚本完成启动、就绪校验与失败回滚。

更新渠道分为**稳定版**（默认）和**测试版**：在版本与更新窗口或托盘菜单的“测试版更新”中切换，选择保存在 `config.json` 的 `update_channel`。稳定版只推送正式版，忽略 GitHub 预发布版本和带 `-beta.N` 等预发布后缀的 tag；测试版会提前看到并接收预发布版本，更新频率可能更高。测试版只是可选渠道，默认不启用，避免日常用户被频繁测试更新打扰。

自动更新资产约定（大小写一致）：

```
tag: v1.0.1
WorkBuddy2API-1.0.1-windows-x64.zip
WorkBuddy2API-1.0.1-windows-x64.zip.sha256
```

正式版 Release 同时附带面向首次安装的 `WorkBuddy2API-<版本>-windows-x64-setup.exe` 与 `.sha256`；它不参与应用内自动更新，自动更新仍只使用上面的 zip 与校验文件。

zip 根目录为 `WorkBuddy2API-<版本>-windows-x64/`，包含主 EXE 与 `_internal/`。测试版本使用预发布版本号，例如 `desktop/version.json` 写 `1.16.0-beta.1`，推送 `v1.16.0-beta.1` tag，资产名为 `WorkBuddy2API-1.16.0-beta.1-windows-x64.zip`（及 `.sha256`）；发布工作流会将其标记为 prerelease，只有测试版渠道会接收。也支持 GitHub 返回的 `sha256:` asset digest。Release 没有 Windows 安装包或校验信息时仅展示说明和链接。草稿不参与更新，Release 正文按纯文本展示，不执行其中 HTML。

## 开发与发布

在 Windows x64 使用 Python 3.10（与当前验证版本一致）：

```powershell
python -m venv .desktop-build
.\.desktop-build\Scripts\python.exe -m pip install -r requirements-desktop-lock.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
.\.desktop-build\Scripts\python.exe -m unittest discover -s tests -p test_desktop.py -v
.\.desktop-build\Scripts\python.exe scripts/build_desktop.py
```

输出 `dist/WorkBuddy2API-<版本>-windows-x64/` 目录（主 EXE + `_internal/`），压成 `dist/WorkBuddy2API-<版本>-windows-x64.zip` 与 `.zip.sha256`，并同时生成 `dist/WorkBuddy2API-<版本>-windows-x64-setup.exe` 与 `.setup.exe.sha256`（需要本机或 PATH 中的 NSIS `makensis.exe`，可用 `MAKENSIS` 环境变量指定；`--no-installer` 可跳过安装包）。若旧版本正在运行，可用 `--dist-dir dist/final` 构建到不同目录。依赖使用锁定版本，可重现当前构建；`requirements-desktop.txt` 用于更新依赖后重新生成锁文件。

版本唯一来源：`desktop/version.json`，图标源：`desktop/assets/app.svg`。正式版为 `x.y.z`，测试版为 `x.y.z-beta.N`（也接受 `-alpha.N` / `-rc.N`），构建脚本由 SVG 生成七种尺寸 ICO，写入 EXE 图标及文件版本信息，不携带 SVG 转换工具。

修改版本号、提交代码并推送对应 tag（正式版 `vX.Y.Z`，测试版如 `vX.Y.Z-beta.N`）后，`.github/workflows/desktop-release.yml` 在 Windows 构建和验证，再上传 zip、setup.exe 及各自 `.sha256` 校验文件到 Releases；带 `-` 的 tag 会自动发布为 GitHub prerelease，仅测试渠道可见。工作流会拒绝 tag 与版本号不一致的发布。手动运行工作流只生成构建产物。Release 正文可补充面向用户的更新说明。

可验证真实 PyWebView 窗口、自动进入后台与版本入口，执行后自动退出：

```powershell
$env:WORKBUDDY_DESKTOP_DATA="$PWD\build\smoke-data"
.\dist\WorkBuddy2API-1.0.0-windows-x64\WorkBuddy2API-1.0.0-windows-x64.exe --smoke-test "$PWD\build\smoke-result.json"
```

`WORKBUDDY_DESKTOP_DATA` 仅供隔离测试或自定义数据目录，不需要普通用户配置。
