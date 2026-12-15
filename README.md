# 品牌周讯 · Brand Weekly

把一批文章整理成按项目分组的 Excel。每篇只列**文章标题和原文链接**，末行记录整批收集结束时间。默认统计近 7 天，标题须包含完整项目名，自动过滤明显广告，并在项目内按链接去重。

[下载两个组件](https://github.com/Spike339/brand-weekly/releases/download/v0.3.0-rc.4/brand-weekly-0.3.0-rc.4.zip) · [只下载本地整理版](https://github.com/Spike339/brand-weekly/releases/download/v0.3.0-rc.4/brand-weekly-local-0.3.0-rc.4.zip) · [查看示例](brand-weekly-local/examples/expected.md)

> **使用范围**　这是独立项目。在线组件使用浏览器自动化。[《微信读书用户协议》](https://cdn.weread.qq.com/app/weread_user_agreement_ios.html)第 6.1.2 条及第 6.1.2.6 项对第三方自动化操作及相关工具的制作、发布和传播设有限制。MIT 许可仅涉及项目代码和文档。使用或再分发在线组件前，请先确认适用的授权或其他合法依据。已有文章表时，可单独使用本地版。

![虚构文章按标题自动归类后生成的双列周讯](brand-weekly-local/examples/grouping.svg)

## 选哪个组件

| 你手上有什么 | 安装和使用 |
| --- | --- |
| 项目清单和文章表，或已填项目的文章表 | 用 [brand-weekly-local](brand-weekly-local/README.md) 整理 Excel 或 CSV。无需浏览器 |
| 已完成的 v3 任务文件 | 用[本地版自动归类](brand-weekly-local/references/usage.md#handoff)，保留原始时间窗口 |
| 项目清单和相应在线检索授权 | 安装两个组件。用 [wechat-brand-weekly-weread](wechat-brand-weekly-weread/references/usage.md) 检索，再交给本地版导出 |

## 快速开始

准备 Python 3.11 或更新版本。解压后，在能看到 `brand-weekly-local` 文件夹的目录打开终端。下面的命令使用随包的虚构数据，可直接生成示例周讯。

**macOS**

```sh
sh brand-weekly-local/scripts/setup.sh
sh brand-weekly-local/scripts/weekly.sh run brand-weekly-local/examples/unassigned.csv --projects brand-weekly-local/examples/brands.csv --ended-at "2025-05-14 18:00:00" --output "示例周讯.xlsx"
```

**Windows PowerShell**

```powershell
.\brand-weekly-local\scripts\setup.ps1
.\brand-weekly-local\scripts\weekly.ps1 run brand-weekly-local\examples\unassigned.csv --projects brand-weekly-local\examples\brands.csv --ended-at "2025-05-14 18:00:00" --output "示例周讯.xlsx"
```

换用自己的[文章表](brand-weekly-local/examples/unassigned.csv)和[项目清单](brand-weekly-local/examples/brands.csv)时，把 `--ended-at` 换成本批实际收集结束时间，输出文件用新名字。标题规则可能误判，使用 `--details "明细.xlsx"` 可查看筛选原因。

## 在 Codex 中使用

把需要的组件目录放进[个人技能目录](https://developers.openai.com/codex/skills/) `~/.agents/skills/`，每个组件保留自己的 `SKILL.md`。先移动再安装依赖。已有同名目录时请先备份。交给 Codex 两份表后，可以这样说。

> 用 $brand-weekly-local 整理附件里的文章表和项目清单。本批收集结束时间为北京时间 2025 年 5 月 14 日 18 点。按完整项目名归类，给我近七天的标题和链接。

在线组件另需 Chrome 或 Edge，首次使用需在专用浏览器中登录微信读书网页版，无需安装电脑微信读书客户端。按[安装与登录说明](wechat-brand-weekly-weread/references/usage.md)安装依赖。默认后台运行，遇到验证或访问限制会暂停。具备相应授权后，可用下面的指令。

> 用 $wechat-brand-weekly-weread 处理附件 Sheet1“项目”列前 5 个有效项目，查近 7 天，交给 $brand-weekly-local 自动归类并导出双列周讯。需要扫码时先提示我。

## 版本与许可

**v0.3.0-rc.4 为预发布版。** macOS 已完成一次 5 项试跑，网页未确认最新排序。Windows 提供 PowerShell 入口，实机验证与完整自动化回归待完成。[版本记录](brand-weekly-local/references/release.md) · [登录及故障排查](wechat-brand-weekly-weread/references/usage.md#troubleshoot)

项目采用 [MIT 许可](LICENSE)。感谢 [jayhigh425/wechat-article-search-skill](https://github.com/jayhigh425/wechat-article-search-skill)。保留了[上游许可](wechat-brand-weekly-weread/scripts/vendor/LICENSE)与[来源记录](wechat-brand-weekly-weread/UPSTREAM.json)。请勿在公开反馈中上传真实清单、文章记录、登录信息、二维码或浏览器资料。
