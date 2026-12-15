# 品牌周讯 · 本地整理版

将已有文章按标题中的完整项目名分组，过滤明显广告和重复链接，输出一份只有**文章标题和链接**的 Excel。默认覆盖全部有效项目、近 7 天。表尾显示处理范围和整批实际收集结束时间。

**0.3.0-rc.4 · 候选版，已完成 macOS 配套试跑**　[操作说明](references/usage.md) · [预期结果](examples/expected.md) · [版本说明](references/release.md)

## 准备两份表

| 文件 | 需要哪些列 |
| --- | --- |
| [项目清单](examples/brands.csv) | 项目。可以是 Sheet1 的 D 列 |
| [文章表](examples/unassigned.csv) | 标题、发布时间、链接。可合并多份表 |

支持 Excel 和 UTF-8 CSV。标题包含两个项目时，两组分别保留。已填项目的文章表可以单独使用。只有项目清单时还需要取得文章数据，本版不登录微信读书、不联网搜索。

![虚构文章表与归类后的双列周讯示意](examples/grouping.svg)

标题中的“品牌10”不会单独匹配“品牌1”。明确的购买邀请会被过滤，获奖、参展、抽检等报道即使提到包装规格也可保留。标题筛选仍可能误判。

没有有效项目时会提示修正。合并多表时可按文件编号和行号定位异常。仅有相对日期时按时间区间估算，表尾会提示与统计边界相交的记录。

## 用 Codex 整理

将 `brand-weekly-local` 文件夹放到个人技能目录，例如 `~/.agents/skills/`。确保 `brand-weekly-local/SKILL.md` 可见。已有同名版本时可保留原目录，直接在新目录用命令行操作。首次使用先按下方步骤安装依赖。随后把两份表交给 Codex，并告诉它实际收集结束时间。

> 用 $brand-weekly-local 整理附件里的项目清单和文章表。收集结束时间是北京时间 2025 年 5 月 14 日 18 点，按标题归类，给我所有项目近七天的标题和链接。

## 用命令行整理

需要 Python 3.11 或更高版本。解压后在含 `SKILL.md` 的目录打开终端。第一行仅在首次安装时执行，第二行使用虚构数据。

**macOS**

```sh
sh scripts/setup.sh
sh scripts/weekly.sh run examples/unassigned.csv --projects examples/brands.csv --ended-at "2025-05-14 18:00:00" --output "示例周讯.xlsx"
```

**Windows PowerShell**

```powershell
.\scripts\setup.ps1
.\scripts\weekly.ps1 run examples\unassigned.csv --projects examples\brands.csv --ended-at "2025-05-14 18:00:00" --output "示例周讯.xlsx"
```

只看前 5 个项目加 `--limit 5`。另存筛选原因和未匹配标题加 `--details "筛选明细.xlsx"`。每次使用新的输出文件名。

已有完整 v3 任务时，用本组件的 `run "本轮.json" --auto-group --output "周讯.xlsx"`。保留原始读取时间和窗口，无需再次指定项目范围。详见[交接步骤](references/usage.md#handoff)。

macOS 已完成一次 5 项配套试跑，Windows 实机和完整自动化回归尚待验证。请使用有权处理的资料。本组件采用 [MIT 许可](LICENSE)，保留[上游项目许可声明](references/upstream-MIT.txt)。
