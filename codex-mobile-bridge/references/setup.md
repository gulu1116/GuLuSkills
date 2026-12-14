# 从零搭建手机任务台

本指南供执行该技能的 Codex 使用：根据这里的模块约定生成可运行程序，启动并完成验收，不只输出一份计划。

本技能提供操作规范和只读诊断脚本，**没有附带完整任务台源码或安装包**。不要虚构 Git 仓库、下载地址，或声称复制技能后服务已经运行。若使用者另有代码，优先读实际实现再适配；否则按第 4 节生成真实文件。下述项目命令只有在对应文件生成后才可运行。

## 1. 确定范围和参数

用户没有指定时，先在当前工作区建议一个独立子目录，并明确默认只开放本机。公网访问、账号口令和可操作项目目录不能从创建者的机器复制。

| 参数 | 如何获得 | 保存位置 |
| --- | --- | --- |
| 项目根目录 | 用户指定，或当前工作区下独立子目录 | 安装时确定，不写死进技能 |
| 监听地址和端口 | 本机默认 loopback，端口检查空闲后选择 | 私有 settings 配置 |
| 允许操作的工作目录 | 用户选择，真实路径校验 | 私有 settings 配置 |
| 网页账号和密码 | 用户提供，或按用户授权生成 | 账号、随机盐、口令哈希；不保存明文口令 |
| Node 路径 | 当前可用 Node；子进程优先 `process.execPath` | 必要时保存在本机配置 |
| Codex 可执行文件 | 优先匹配当前桌面运行版本，自动发现或用户选择 | 私有配置 |
| 桌面适配器和连接 | 当前桌面插件清单和实际实例 | 私有 desktop 配置 |
| 来源控制会话 ID | 真实初始化的控制会话 | 私有 desktop 配置 |
| 公网地址和访问密钥 | 只有授权公网后才生成 | 私有 public 配置；服务端保存密钥哈希 |

端口 3091 只是示例，不是必须值。用户目录、磁盘盘符、网络地址、域名、会话 ID、口令、工具安装版本均不得成为共享技能的固定配置。

## 2. 检查环境

基线是 Windows 电脑、已登录且正常工作的官方 Codex 桌面、Node.js 24 或已验证兼容版本。Python 仅供技能的诊断脚本使用，不是网页服务的必需依赖。其他系统需要重新验证桌面连接方式，不能直接承诺兼容。

PowerShell 中检查：

```powershell
Get-Command node, codex, python -ErrorAction SilentlyContinue |
    Select-Object Name, Source
node --version
codex --version
codex app-server --help
```

找不到命令时先判断是否已随桌面安装、只是未加入 PATH。可让用户选择真实可执行文件，不擅改全局 PATH、不替换桌面随附程序。确需安装依赖时使用官方来源，安装后实际运行版本检查。

通过 `account/read` 确认本机 Codex 登录状态，只报告是否已登录和账号类型，不输出 token、邮箱或完整凭据文件。如果尚未登录，使用官方登录流程；不要求用户把 Codex 密码或 token 填进任务台。

## 3. 选择项目目录

下例只建立当前工作区中的新目录，不涉及固定盘符：

```powershell
$BridgeRoot = Join-Path (Get-Location) 'codex-mobile-console'
if (Test-Path -LiteralPath $BridgeRoot) {
    throw '该目录已存在，请检查后选择维护现有项目或换一个目录。'
}
New-Item -ItemType Directory -Path $BridgeRoot | Out-Null
```

若是维护已有项目，直接使用其实际目录，不执行上面的新建段落。不要覆盖用户已有文件。

## 4. 生成真正的项目代码

以下是需在项目中实现的文件，不是本技能已经提供的程序资产。使用 Node 内置库可完成核心服务，无需为了网页入口额外更换模型或接入付费 API。

```text
项目根目录/
  package.json
  .gitignore
  server.mjs
  desktop-client.mjs
  scripts/setup.mjs
  scripts/start.mjs
  scripts/stop-public.ps1
  public/index.html
  public/app.js
  public/style.css
  test.mjs
  .state/                  运行时生成，不随代码分发
```

### 4.1 配置初始化

实现 `scripts/setup.mjs`，通过交互输入网页账号、口令、端口和允许的项目目录。密码输入不回显，不通过命令行参数或日志输出。使用 Node `crypto.scrypt` 配随机盐保存口令哈希。若配置已存在，默认保留；修改账号或访问范围时按用户指令处理，不悄悄重置。

- `settings.json`：监听地址、端口、允许项目根目录、Codex 路径等。
- `credentials.json`：用户名、盐、口令哈希。
- `desktop-config.json`：当前适配器路径、来源控制会话绑定等。
- `public-config.json`：当前允许的 HTTPS origin、访问密钥哈希，仅公网模式生成。
- 会话归属、网页提交记录与进程状态按需保存，不复制创建者的运行数据。

`.gitignore` 至少忽略 `.state/`、私有 `.env`、运行日志和本机下载的二进制文件。

### 4.2 服务端

实现 `server.mjs`，从私有配置读取所有环境参数，以程序文件位置定位资源，不能依赖启动时的工作目录。缺少初始化配置时打印明确提示并退出，不自动生成通用弱密码。

建议接口约定：

| 接口 | 行为 |
| --- | --- |
| `POST /api/login` | 校验口令，公网模式还校验访问密钥，创建服务端会话 |
| `POST /api/logout` | 撤销登录会话并关闭对应连接 |
| `GET /api/status` | 仅返回连接、登录、活动任务及可选工作目录等状态 |
| `GET /api/threads` | 分页返回 ID、名称、所属路径、可发送能力 |
| `GET /api/threads/:id` | 返回消息、游标、执行状态，桌面路径从桌面读取 |
| `POST /api/threads` | 在用户允许目录内创建独立任务 |
| `POST /api/threads/:id/turn` | 将用户输入路由到对应执行环境 |
| `POST /api/threads/:id/stop` | 仅中断本服务拥有的独立任务 |
| `POST /api/approval` | 处理本服务收到的独立任务确认请求 |
| `GET /api/updates` | 通过游标返回增量显示事件，支持检测过期游标 |

除登录与静态页面，接口先验证登录。校验来源、请求体大小、目录真实路径和操作归属；对登录失败限速。不要把 app-server RPC 或 MCP 工具名直接作为网页可提交参数。

### 4.3 独立任务运行环境

启动本机 `codex app-server --stdio`，握手后调用 `thread/list`、`thread/read`、`thread/turns/list`、`thread/start`、`thread/resume`、`turn/start`、`turn/interrupt`。方法与参数以当前版本为准，必要时用 `generate-json-schema --help` 找到 schema 导出方法并在项目的临时目录生成。

处理消息增量、工具开始/结束、命令输出和 `turn/completed`。模型完成、失败、中断或服务断开时都应解除错误的忙碌状态。审批请求转交用户；未支持的交互明确拒绝，不自动放行。

仅对本服务创建的独立会话使用这条写入路径。读取桌面历史不能顺便 `resume` 桌面会话。

### 4.4 桌面原会话续聊

实现 `desktop-client.mjs`，按 [desktop-bridge.md](desktop-bridge.md) 发现、启动当前桌面附带的 MCP 适配器，完成握手并读取实际工具 schema。该连接只允许读会话和转发用户消息。

动态定位 Codex 根目录的例子：

```powershell
$CodexRoot = if ($env:CODEX_HOME) {
    $env:CODEX_HOME
} else {
    Join-Path ([Environment]::GetFolderPath('UserProfile')) '.codex'
}
$PluginRoot = Join-Path $CodexRoot 'plugins/cache/openai-bundled/codex-app-tools'
Get-ChildItem -LiteralPath $PluginRoot -Directory -ErrorAction SilentlyContinue
```

该目录只是发现候选的位置；以当前桌面实际使用的版本和清单为准，不盲取最新文件夹。命名管道地址属于本机运行数据；多实例时匹配实例，不能取第一个碰运气。

初始化一个真实、用途明确的本机控制会话，或绑定已经由使用者授权作为来源的控制会话。使用当前返回的 ID 写入私有配置，不复制示例 ID，不借用无关会话，不编造来源身份。

桌面消息使用 `send_message_to_thread`，状态和回复使用 `read_thread`。保持目标原 ID。后台桌面忙碌时提示等待；不要改成新建分支，也不要删除 writer lock。没有可靠来源绑定或适配器不允许调用时，说明阻塞，不能偷偷绕过审批。

### 4.5 手机页面

实现登录、会话列表、聊天、新建任务、工作目录选择、执行状态和错误提示，适配手机键盘与窄屏。

- 初次进入能直接输入第一条任务，或有清晰新建入口。
- 桌面与独立会话分别显示能力：`canSend`、`canStop`、`canApprove`，不能只凭名字决定。
- 桌面会话发送后读取桌面状态，不等待独立 app-server 的完成事件。
- 公网模式可每约 1–2 秒增量轮询；本机可使用 SSE。切换会话、退出登录、页面隐藏时管理好连接和定时器。
- 记住最近选择的会话与工作目录。用户查看更早记录时避免强制滚到底部。
- 回复和命令输出用文本渲染，不能执行模型返回的 HTML。

## 5. 初始化和本机启动

确认第 4 节文件已真实生成后执行：

```powershell
Set-Location -LiteralPath $BridgeRoot
node --check server.mjs
node --check desktop-client.mjs
node --check public/app.js
node scripts/setup.mjs
npm start
```

`package.json` 的 start 应调用生成的 `scripts/start.mjs`。首次以前台启动排错；需要后台运行时用项目启动脚本，Windows 窗口保持隐藏，并保存本项目 PID。不要让脚本重启或结束官方桌面 Codex。

以启动输出的实际本机地址访问。诊断脚本的路径从已安装技能定位：

```powershell
$SkillRoot = Join-Path $CodexRoot 'skills/codex-mobile-bridge'
python (Join-Path $SkillRoot 'scripts/diagnose.py') --project $BridgeRoot --port 3091
```

把示例端口替换成初始化时选择的值。Python 不可用时用同等的只读 HTTP 检查，不为此阻塞网页运行。

## 6. 先做本机验收

1. 未登录请求聊天接口应返回 401，错误密码不能进入，退出后旧 Cookie 不能继续使用。
2. 新建一个无敏感数据的独立任务，发送“只回复一个测试标记，不使用工具”，确认收到最终结果。
3. 在使用者允许用于测试的桌面会话中，通过网页发送无文件修改的验证消息。记录原 ID，确认回复仍在该 ID，且记得此前测试上下文。
4. 在官方桌面看到新增回复，再通过网页继续一轮；不能只凭发送工具返回成功就验收。
5. 检查超时、重复发送、忙碌和错误状态，不让错误导致按钮永久禁用。

新电脑第一次只达到独立任务验收、桌面接入失败时，分别报告，不能声称已实现全部互通。

## 7. 按需开放手机访问

### 同一局域网

用户要求后才将监听地址从 loopback 调整为可供手机访问的地址，重启前检查活动任务。读取当前有效网卡地址，不使用历史 IP。若需要防火墙规则，限制到实际端口、本项目进程和所需网段；企业 Wi-Fi 可能禁止设备互访。

### 公网 HTTPS

公网是独立部署步骤，只在当次请求授权后执行。先完成本机验收，再安装官方来源的 `cloudflared` 或使用用户已有的 HTTPS 入口；不改系统代理、出口或公司组网。

使用临时隧道时，在另一个终端启动（示例端口需替换）：

```powershell
cloudflared tunnel --url http://127.0.0.1:3091
```

后台执行时保留项目内 PID 和私有日志。根据实际输出得到地址，在服务端注册这个准确的 HTTPS origin。入口未配置好前应拒绝未知 Host，不能为了调通开放任意来源。

若使用链接密钥，由程序用密码学随机数生成，服务端保存其哈希。完整访问链接只交给使用者，不写入共享说明或源代码。确认 HTTPS Cookie、口令和来源校验正常。

Quick Tunnel 不支持 SSE，使用轮询或另选支持的入口；临时隧道没有稳定地址和持续可用保证。参见 [Cloudflare 官方说明](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)。

在真实公网地址验证未登录拦截、缺密钥拦截、登录、消息发送和最终回复，再由使用者用手机流量测试其实际网络。不能声称已代替用户验证所有地区和运营商。

## 8. 交付与后续启动

交付实际访问地址、网页账号使用方式、启动/停止命令和验收结果。说明电脑及桌面 Codex 必须保持可用、权限确认和停止桌面任务是否已实现、桌面升级可能需要重新发现适配器。

明确关闭公网和关闭本机服务是两回事。停止脚本只结束核实属于本项目的进程；临时地址重建后更新 origin 与密钥并重新验收。开机自启、固定域名、长期托管和飞书嵌入属于额外部署需求，不因安装 Skill 自动启用。
