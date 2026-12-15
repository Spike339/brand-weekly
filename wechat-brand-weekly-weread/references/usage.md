# 安装、运行与恢复

## 新电脑使用前

本组件通过浏览器操作[微信读书网页版](https://weread.qq.com/)。[《微信读书用户协议》](https://cdn.weread.qq.com/app/weread_user_agreement_ios.html)第 6.1.2 条及第 6.1.2.6 项对第三方自动化操作、工具制作与传播设有限制。请先核实适用的协议和授权范围。项目的 [MIT 许可](../LICENSE) 和登录账号均不能代替平台授权。若没有适用的授权或其他合法依据，请仅使用本地整理组件处理有权使用的资料。

电脑无需安装微信读书客户端或桌面微信。在线功能需要 Python 3.11+、Chrome 或 Edge，以及能正常登录微信读书网页的账号。运行环境须允许启动浏览器子进程和连接本机回环调试端口。专用浏览器单独保存登录状态。首次登录时使用下方独立的 `login` 入口，按网页提示扫码或确认。日常扫描默认在后台执行。

## 版本说明

RC4 于 2026 年 12 月 15 日在 macOS 完成 5 个项目的后台试跑，完成本地归类及导出。未确认网页的最新排序。Windows 已提供 PowerShell 入口，尚待实机验证。浏览器在启动阶段退出时，还无法判断是否需要登录，请先查看[分阶段排错说明](#troubleshoot)。

## 本机依赖

Python 3.11+，Edge或Chrome。Windows自动寻找Edge/Chrome；Mac自动寻找`/Applications`和用户Applications目录中的浏览器。找不到时显式传`--browser-path`，不会自动修改系统默认浏览器。

已安装的本机入口：

```text
<skill>/.venv/bin/python <skill>/scripts/weekly.py <command> ...
```

在每台电脑上分别安装依赖。请勿分享 `.venv`、浏览器资料、任务文件、二维码或诊断日志。以下安装命令在本组件目录内执行。

**Windows PowerShell**

```powershell
powershell -NoProfile -File .\scripts\setup.ps1
```

**macOS**

```sh
sh ./scripts/setup.sh
```

已安装uv时，也可直接`uv run <skill>/scripts/weekly.py ...`，入口脚本声明固定依赖。无需额外浏览器扩展或微信插件。本版写入XLSX使用Python，无需配置 Node.js 或 Excel 插件。

## 新建一轮任务

所有命令都使用本版`weekly.py`，不要直接调用vendor里的上游CLI。为输入、运行目录和输出路径保留引号。

```text
<python> <skill>/scripts/weekly.py prepare "项目清单.xlsx" "work/run.json" --sheet Sheet1 --column 项目 --limit 5
```

默认前5个有效项目。只有用户明确要求全量时，替换为`--all`。`--at 2026-11-25T09:09:34+08:00`可指定带时区的参考时刻；否则prepare时固定当前北京时间向前168小时。原文件不改动，运行文件存在则拒绝覆盖。

指定第6–10个有效项目时使用`--offset 5 --limit 5`。offset按去重后的有效项目计数，初始准备时即固定范围，不修改已建立运行记录的项目清单。

## 搜索与候选筛选

```text
<python> <skill>/scripts/weekly.py scan "work/run.json"
```

程序建立专用浏览器profile。默认位置：

- Windows：`%LOCALAPPDATA%/Codex/wechat-brand-weekly-weread-profile`
- macOS：`~/Library/Application Support/Codex/wechat-brand-weekly-weread-profile`

scan和verify默认启用无界面模式，不显示Chrome窗口。scan只检查已有正常登录态，不自动打开二维码。缺失登录态时保存检查点、返回login_required和退出码3；先提示用户需要登录，等待用户准备好，不自动追加--headed重试。

需要首次登录或重新登录，且用户明确表示可以处理扫码时，执行独立入口：

```text
<python> <skill>/scripts/weekly.py login --browser chrome
```

login会临时显示浏览器，复用相同专用profile并保存登录态，正常退出后恢复原scan命令。若原任务用了--profile，login必须传同一个路径。--output-dir可指定二维码和诊断目录，默认是当前工作目录的work/weread-login。呈现工具实际返回的二维码或登录窗口，不要求用户上传截图，也不分享登录目录或二维码。

若是具体文章或搜索页面要求人工验证，先停止后台任务并提示原因。用户准备好后，可显式用对应原命令加--headed --keep-browser打开该任务页面供用户正常处理；不自动解验证码。完成验证后关闭这次专用可见浏览器，再恢复默认后台命令，避免同一profile同时被占用。真实验证码流程尚未实测。

参数：`--browser auto|edge|chrome`、`--browser-path PATH`、`--profile PATH`。--headless保留为兼容参数，现在省略也默认后台运行。只有用户明确要查看页面或排查问题时才使用--headed。login命令本身是明确的可见登录入口，不属于日常采集。后台阶段关闭本阶段启动的浏览器并复用磁盘上的登录态；不会为了继续下一阶段保留可见窗口。

--keep-browser仅供明确调试时保留进程。采集命令用--cdp-port连接既有浏览器需要显式--headed，防止后台任务误连到用户可见的Chrome；默认后台使用自己的动态端口。连接既有浏览器时只操作新建任务标签，不关闭其他标签。

<a id="handoff"></a>
## 默认交接给本地整理版

先确认 `scan` 成功退出且所有有效项目的 `scan.coverageComplete` 均为 true。上游为可选内容复核保留的待审核状态不代表检索未完成。未查完时保留任务说明原因，不将未完成项目写成无数据。

只需标题和链接时，直接把同一份 v3 任务交给同级的 `brand-weekly-local`。下面的命令在两个组件的共同上级目录执行，路径换成本轮的实际路径。准备、扫描和整理应使用同一份任务文件，采集范围不要二次截取。

**macOS**

```sh
sh brand-weekly-local/scripts/weekly.sh run "work/run.json" --auto-group --output "outputs/品牌周讯.xlsx"
```

**Windows PowerShell**

```powershell
.\brand-weekly-local\scripts\weekly.ps1 run "work\run.json" --auto-group --output "outputs\品牌周讯.xlsx"
```

保留首次读取时间、原始时间窗口和收集结束时间。整理返回 2 时查阅字段和来源，不要覆盖旧文件。默认流程至此结束。只在用户明确要求正文复核时才继续下节。

<a id="review"></a>
## 可选的逐篇复核

scan保存`<run-stem>-weread/review-queue.json`，包含每项目candidateDigest、覆盖状态、筛选截图和完整已观察候选。Agent应批量读取并筛选，每条needsReview候选恰好给一个决定：

```json
{
  "projects": [{
    "id": "prepare生成的项目id",
    "candidateDigest": "当前队列中的摘要",
    "decisions": [
      {"id": "候选id1", "action": "include", "reason": "企业参展及渠道拓展动态"},
      {"id": "候选id2", "action": "exclude", "reason": "只有价格和购买引导，属于纯促销"},
      {"id": "候选id3", "action": "needs_context", "reason": "摘要不足以区分产业新闻与产品广告"}
    ]
  }]
}
```

必须覆盖本轮全部有效项目；无候选项目也保留空decisions。include/exclude/needs_context均需具体理由。不同公众号同稿转载需Agent判断，不能只按标题相同就删；明确同稿排除可加`duplicateOf`指向本项目另一保留项。队列变化后旧candidateDigest会被拒绝，防止沿用旧筛选。

```text
<python> <skill>/scripts/weekly.py decisions "work/run.json" "work/decisions.json"
<python> <skill>/scripts/weekly.py verify "work/run.json"
```

verify跳过已排除项，对include和needs_context读取正常可见文章头部。只为needs_context另存最多1800字必要片段。Agent复核这些片段后更新决策文件，再导入decisions；无需重新读取同轮已核对的文章。尚未解决的日期/链接/上下文问题会保留为partial。

## 仅在逐篇复核后结束与导出

```text
<python> <skill>/scripts/weekly.py finish "work/run.json"
<python> <skill>/scripts/weekly.py export "work/run.json" "outputs/品牌周讯.xlsx"
```

全部采集及内容复核完成时立刻finish，保存实际整体结束时刻。重复finish和export不刷新结束时间。若用户明确停止并交付部分结果，用`finish --partial`及`export --partial`，文件名含“部分”或partial。未完成项目仍在文件中显示原因。

导出XLSX同时生成`.preview.html`供核对；检查实际文件的标题、分组、超链接和最后一行时间。Mac前5项目已完成实际导出、值/超链接检查和渲染；新任务仍核对其实际输出，不把既往验证当成当前任务成功。

## 恢复与预算

<a id="troubleshoot"></a>
### 按失败阶段处理

| 状态或现象 | 能确认的情况 | 下一步 |
| --- | --- | --- |
| browser_start_failed，或浏览器退出且本机调试端口未就绪 | 浏览器启动/连接受阻，尚未检查网页登录 | 保存进度，检查原始浏览器错误、浏览器路径、专用目录写入和执行环境的进程/本机连接权限；不要先让用户安装微信读书 |
| login_required | 网页已打开，当前专用浏览器未登录 | 用户准备好后运行独立login，按网页实际提示完成扫码，再恢复同一任务 |
| verification_required | 实际网页提示人工验证 | 暂停并说明需正常人工处理，完成后恢复 |
| session_unknown或连接超时 | 尚不能确认网页状态 | 报告具体阶段与现象；不冒称未登录，不写无数据 |

对截图中的“后台Edge GPU子进程因访问被拒绝而退出”：这是对方Agent的故障描述，不能从转述单独确定Windows权限、驱动、浏览器策略或安全软件中的哪一项是根因。没有该电脑原始日志时，明确原因待确认。可见Edge只是一种显式排查方式，不保证解除进程权限问题，也不再具备完全后台运行的体验。

启动阶段失败后停止本轮自动重试，保留已准备的项目、运行文件和168小时窗口。不要反复换端口、切渲染后端、换账号、要求关闭安全软件或添加--no-sandbox来尝试绕过限制。排查清楚环境是否允许正常浏览器自动化后再恢复；不能宣称“有界面能开，所以后台必定能跑”。

相同run再次scan跳过已确认查完的项目，继续未完成项目；verify只重试未核对/失败项。取链接失败需要重新搜索该项目时，使用`scan --retry-project 项目id`；随后按新队列刷新筛选。不要以修改时间窗口或删项目的方式恢复。

Ctrl+C、或在`<run-stem>-weread/`创建`STOP`文件，可在下一检查点停止。恢复前确认正常访问并移除STOP。每项目、每轮新结果及每篇核对均写检查点；同一运行文件加操作系统文件锁，避免两个worker同时写入。

默认worker预算900秒、每项目120秒、滚动保护1000轮。`--max-seconds`、`--query-seconds`、`--max-scrolls`只控制本次执行预算；达到预算仍未确认结束就记录未完成，不当成“没有数据”。不存在上游的全局60条截断或固定每词50条成功口径。

`--batch-size`默认20，控制正常页面链接采集批量，不表示最终文章数量。保留查询/文章间正常等待，遇限流立即停后续请求；不能为抢速度反复重启或无间隔重试。

退出码0表示当前阶段完成，2表示一般错误或未完成，3表示登录、人工验证或限流导致停止。错误JSON提供state、requiresUserAction与nextAction；只在需要人工正常登录/验证时提示用户，限流时停止后续访问。登录状态无法确认记为session_unknown，不当作无数据，也不自动打开窗口。events和timing记录实际headless/headed模式及浏览器版本。仅逐篇复核流程需要 decisions、verify、finish 和 export。status 只读记录，不启动浏览器。

## 标题列表模式的时间传递

从本轮完整 scan 保存的 v3 记录直接交接候选项。每条候选保存 date_raw、observedAt、datePolicy 和 initialDateRelation。自动归类使用原始统计窗口与卡片首次读取时间，导出时间不参与筛选。按单一项目清单整理时不用逐篇复核。两组件同步使用 scripts/title_rules.py、scripts/product_specs.py、scripts/weekly_dates.py 和 config/filter_rules.json。更新时从同一候选版同步四个文件。重复卡片保留首次读取时的原始日期和时刻。明确超出统计范围的记录先排除，精确发布时间晚于真实首次读取时标为 conflict，不能误报无数据。
