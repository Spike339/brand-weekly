"""Build a two-column local report and, on request, an independent audit workbook."""
import argparse
import json
from pathlib import Path
import sys

from doctor import ROOT, environment

VERSION = (ROOT/'VERSION').read_text(encoding='utf-8').strip()


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--version', action='version', version=VERSION)
    commands = cli.add_subparsers(dest='command', required=True)
    doctor = commands.add_parser('doctor', help='离线检查环境和目标路径')
    doctor.add_argument('--output')
    run = commands.add_parser('run', help='按项目整理本地文章表')
    run.add_argument('input', nargs='+', type=Path, help='一份或多份 CSV、XLSX，或单份历史 JSON')
    run.add_argument('--output', type=Path, required=True, help='双列周讯，新 .xlsx 文件')
    run.add_argument('--details', type=Path, help='另外保存筛选明细和未匹配标题，新 .xlsx 文件')
    run.add_argument('--projects', type=Path, help='项目清单，提供后可按标题自动归类')
    run.add_argument('--auto-group', action='store_true', help='根据项目清单或 v3 原始采集记录按标题重新归类')
    run.add_argument('--ended-at', help='整批收集结束时间，导入表格时必填')
    run.add_argument('--at', help='统计截止时间，默认采用收集结束时间')
    run.add_argument('--since', '--from', dest='since', help='统计开始时间，默认从截止时间往前 168 小时')
    run.add_argument('--sheet', default='Sheet1')
    run.add_argument('--projects-sheet', help='项目清单工作表，默认与 --sheet 相同')
    run.add_argument('--column', help='自定义项目列名')
    run.add_argument('--title-column', help='自定义标题列名')
    run.add_argument('--date-column', help='自定义发布时间列名')
    run.add_argument('--observed-column', help='自定义逐条卡片读取时间列名')
    run.add_argument('--link-column', help='自定义链接列名')
    run.add_argument('--offset', type=int, default=0, help='跳过前几个有效项目')
    scope = run.add_mutually_exclusive_group()
    scope.add_argument('--limit', type=int, help='限制本次处理的有效项目数量，默认全部')
    scope.add_argument('--all', action='store_true', help='明确处理全部项目')
    run.add_argument('--partial', action='store_true', help='允许生成文件名含“部分”或 partial 的未完成报告')
    args = cli.parse_args(argv)
    if args.command == 'run' and args.all and args.offset:
        cli.error('--all 不能与非零 --offset 同时使用。')
    state = environment(args.output)
    if args.command == 'doctor' or not state['ready']:
        print(json.dumps(dict(state, version=VERSION), ensure_ascii=False))
        return 0 if state['ready'] else 2

    from weekly_data import build_report
    from weekly_export import check_output, export, export_details, scope_text
    check_output(args.output)
    if args.details:
        check_output(args.details)
        if str(args.output.resolve()).casefold() == str(args.details.resolve()).casefold():
            raise ValueError('明细和正式报告需要不同的新文件名。')
    report = build_report(args.input, projects=args.projects, ended_at=args.ended_at, at=args.at,
                          since=args.since, offset=args.offset, limit=args.limit, sheet=args.sheet,
                          column=args.column, project_sheet=args.projects_sheet, auto_group=args.auto_group,
                          title_column=args.title_column, date_column=args.date_column,
                          link_column=args.link_column, observed_column=args.observed_column, details=bool(args.details))
    result = dict(version=VERSION, datePolicy=report['datePolicy'], stats=report['stats'], scope=scope_text(report),
                  collectionEndedAt=report['collectionEndedAt'], window=report['window'])
    if report['problems']:
        result['problems'] = report['problems']
    if report['finishedAsPartial'] and not args.partial:
        result['message'] = '资料不完整，未导出正式报告。请按来源位置和字段修正，或明确选择部分报告。'
    else:
        result['output'] = str(export(report, args.output, args.partial))
    if args.details:
        try:
            result['details'] = str(export_details(report, args.details))
        except (OSError, ValueError) as exc:
            result['detailsError'] = f'明细导出失败。{exc}'
            print(json.dumps(result, ensure_ascii=False))
            return 2
    print(json.dumps(result, ensure_ascii=False))
    return 2 if report['finishedAsPartial'] else 0


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='backslashreplace')
    try:
        sys.exit(main())
    except (KeyError, IndexError, TypeError, AttributeError):
        print('记录结构不完整，请检查输入文件的格式。', file=sys.stderr)
        sys.exit(2)
    except (ValueError, OSError, ImportError, OverflowError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
