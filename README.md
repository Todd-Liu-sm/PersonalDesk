# 个人工作台 · PersonalDesk

把人和智能体正在做的事放在同一张任务表里。电脑保存共享数据，手机可以独立记事，也可以接入电脑。你可以从一条任务追到执行它的智能体、子任务、模型和交接决定。

[Windows x64 便携版](https://github.com/Todd-Liu-sm/PersonalDesk/releases/download/v0.3.0/PersonalDesk-0.3.0-win-x64.zip) · [Android ARM64 安装包](https://github.com/Todd-Liu-sm/PersonalDesk/releases/download/v0.3.0/PersonalDesk-0.3.0-android-arm64.apk) · [校验值与版本说明](https://github.com/Todd-Liu-sm/PersonalDesk/releases/tag/v0.3.0)

![工作台的共享任务、调用关系与执行记录](docs/workbench.png)

*截图使用演示数据。模型名称、调用关系与用量取决于客户端能提供的信息。*

## 第一次使用

1. 在 Windows 上把 ZIP **完整解压**到固定位置，打开 `PersonalDesk.exe`。首次启动无需账号或模型密钥。此版本没有 Windows 代码签名，请先对照发布页的 `SHA256SUMS.txt` 核验 `Get-FileHash` 结果。
2. 在「协作台」新建一条任务。进入「连接与权限 → 访问控制」，为已安装的 Codex、OpenCode 或 DSH 勾选读取、创建、更新、发言、报告执行等所需权限，保存后在对应行登记连接。按提示备份配置并重新加载客户端。仅使用日历、任务和本机笔记可以跳过这一步。
3. 在一个客户端说「用 personal_desk 建一条名为『准备读书会』的任务，优先级 p1」。在另一个客户端说「找到『准备读书会』，改为进行中并留一条交接留言」。回到协作台查看来源、进度与留言。共享的是同一份任务，原生聊天侧栏仍由各客户端维护。
4. 需要直接派单时，先安装并登录 Codex CLI，开启「允许从协作台派给 Codex」。点击任务里的「派给 Codex」，检查目录、任务内容和允许的操作。模型服务的费用与数据处理由你自己的服务商决定。

### 手机接续

- 支持 Android 7.0 及以上的 ARM64 设备。安装 APK 后可以在手机本地管理任务和备注。本机任务由你选择是否复制到共享库，卸载前请先转存需要保留的内容。
- 将两端接入同一可信局域网。在电脑「连接与权限 → 手机接续」选择「同一 Wi-Fi」和电脑的私网地址，按需勾选「临时允许协作写入」，点击「开启 8 小时」。在手机「连接」里扫码并核对地址。局域网连接使用临时 HTTPS 证书，手机通过配对码核对证书。
- 手机在前台约每 3 秒检查一次变更。电脑需保持开机、工作台运行。连接初始为只读。二维码和链接等同临时访问凭证，请勿转发。可在电脑点击「停止并撤销链接」提前失效。退出手机应用后需要重新连接。
- 也可通过「本机与 USB」和 `adb reverse tcp:17866 tcp:17866` 测试，或自行配置 Tailscale 私网 HTTPS。请勿把服务映射到公网。整机远程操作需另装 RustDesk 并单独授权。

## 数据与权限

| 入口 | 用途 |
| --- | --- |
| 今日与计划、协作台 | 任务、日程、执行关系，按进展、求助、决定、交接分组的留言 |
| 资料与记忆、藏页资料库 | 整理本机资料，追踪版本与来源，按授权向外提供可读内容 |
| 信息订阅 | 按需订阅、查阅和整理信息 |
| 连接与权限 | 按客户端选择权限和动态来源，查看 MCP、插件和版本，编辑支持的用户技能 |
| DuoAgent | 按已有模型与执行器配置分工。需要另行配置可用的工具、账户和预算 |

工作台数据默认在 `%LOCALAPPDATA%\PersonalDesk`，藏页在 `%LOCALAPPDATA%\Cangye`。本机数据可能包含明文。更新前用「备份任务」保存任务库，另行备份藏页及需要保留的配置。已有同名数据目录会被沿用。关闭旧版，解压新版到新目录，重新核对客户端登记的程序路径。发布包不附个人资料、授权记录、服务凭据或签名私钥。

每个客户端首次连接需要授权。已获读取权限的客户端可能将正文传给模型服务。撤销权限作用于后续请求。客户端标签用来区分连接配置，不能隔离同一 Windows 账户下有文件访问权的其他进程。只接入信任的工具。

## 智能体接入

`personal_desk` 使用 MCP 标准输入输出。桌面端与 MCP 读写同一 SQLite 库。推荐由工作台登记，便携版入口为 `resources\Cangye\Cangye.exe --desk-mcp codex`，最后一个参数应匹配已授权客户端。工具定义见 [mcp.ts](client/desk/mcp.ts)。

| 工具 | 协作约定 |
| --- | --- |
| `task_list`、`task_get` | 按关键词、短号、时间或状态查找。写入前先读最新版本 |
| `task_create`、`task_update` | 重试沿用同一请求编号。更新携带 `revision`，冲突时重新读取 |
| `task_report` | 每个执行者使用独立 `run`，子执行引用上级 `parent`。未知的模型与用量可省略 |
| `task_post`、`task_changes` | 按任务和话题留言，使用返回的游标增量读取 |

只开启连接不会自动派单。智能体要主动调用工具或通过受支持的本机动态来源报告执行。没有报告的调用链不会被补造。读取到的资料和留言也不自动赋予操作权限。

## 从源代码构建

本版在 Windows x64、PowerShell 7.4+、Python 3.14、Node.js 24 环境验证。使用新的工作目录，避免覆盖已有产物。

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
npm.cmd ci --prefix client
npm.cmd ci --prefix client/desk
./scripts/windows.ps1
```

脚本下载并校验固定版本的 Electron x64，使用 PyInstaller 构建藏页和本地服务，输出至 `release/`。开发 DuoAgent 的可选集成时再运行 `npm.cmd ci --prefix duoagent --ignore-scripts`。

Android 使用 Flutter 3.50.4、JDK 17 与 Android SDK 36。将 Flutter、platform-tools 和 build-tools 36.0.0 加入 PATH。发布构建请通过进程环境提供自己的 `DESK_SIGN_STORE`、`DESK_SIGN_ALIAS` 和 `DESK_SIGN_PASSWORD`。若密钥密码不同，另设 `DESK_SIGN_KEY_PASSWORD`。请勿提交签名文件或密码。

```powershell
Push-Location mobile
flutter pub get
flutter analyze
flutter test
Pop-Location
./scripts/android.ps1
```

### 验证

```powershell
.venv/Scripts/python.exe -B -X utf8 -m pytest tests
$desk = "release/PersonalDesk-0.3.0-win-x64"
node --no-warnings client/desk/check-shared.cjs "$desk/resources/Cangye/Cangye.exe"
node --no-warnings client/desk/check-pair.cjs "$desk/resources/Cangye/Cangye.exe"
.venv/Scripts/python.exe -B -X utf8 -m tests.workbench "$desk/PersonalDesk.exe"
```

跨端证书测试需要 `FLUTTER_ROOT` 指向 Flutter SDK。桌面交互测试需要可用的桌面会话。建议在隔离环境中使用合成数据复验，提交问题时请去除任务正文、配对码、个人路径和账户信息。

## 开源与致谢

本项目采用 [AGPL-3.0-only](LICENSE)。我们直接复用了 [Codeg](https://github.com/spacering-net/codeg) 的任务搜索、时间和用量格式化，[DSH Go](https://github.com/ccch1mneyyy/dsh-Go) 的执行进度合并与移动端蜂巢布局，以及 [dsh-workbench](https://github.com/Guojing6/dsh-workbench) 的本机任务库等实现。具体版本、修改范围和第三方许可见 [NOTICE.md](NOTICE.md)。欢迎提交可复现的问题和改进。
