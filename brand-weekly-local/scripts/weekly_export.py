"""Create the local two-column XLSX report."""
from __future__ import annotations

import math
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
import unicodedata

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from weekly_data import instant, article_id


def scope_text(run):
    stats = run['stats']
    count, total = stats['processedProjects'], stats['totalProjects']
    batch = ''
    if count and stats['remainingProjects']:
        batch = f"（第 {stats['offset'] + 1} 至 {stats['offset'] + count} 个）"
    return f"已处理 {count}/{total} 个有效项目{batch}，本次未处理 {stats['remainingProjects']} 个，保留 {stats['articleRows']} 条。"


def rows_for(run):
    yield 'header', '文章标题', '链接'
    for group in run['projects']:
        yield 'project', group['project'], ''
        status = group['status']
        reason = group.get('reason', '')
        if status in ('partial', 'blocked', 'pending'):
            reason = ('原资料受阻，' if status == 'blocked' else '资料不完整，') + reason
        if reason:
            yield 'status', reason, ''
        for article in group['articles']:
            yield 'article', article['title'], article['url']
    yield 'blank', '', ''
    stats = run['stats']
    yield 'footer', '处理范围', scope_text(run)
    if stats['invalidGroups']:
        yield 'footer', '无效项目', f"有 {stats['invalidGroups']} 项缺少有效名称，未计入有效项目数。"
    if stats['unmatched']:
        yield 'footer', '自动归类', f"有 {stats['unmatched']} 条标题未命中任何项目，未收录。"
    if stats['boundaryKept']:
        yield 'footer', '边界日期', f"保留 {stats['boundaryKept']} 条日期精度有限、与统计边界相交的记录，实际发布时间可能在范围外。"
    if stats.get('timeConflicts'):
        yield 'footer', '时间待核实', '存在发布时间晚于首次读取时间的记录，未计入文章列表。'
    if run['finishedAsPartial']:
        yield 'footer', '部分报告', f"未完成项目 {stats['incomplete']} 个，另有 {stats['unassignable']} 条记录缺少标题，无法归类。"
    yield 'footer', '来源', ('微信读书网页文章索引，仅统计所提供采集记录中的可见文章。'
                             if run.get('sourceSearch') else '本地导入的文章记录，仅统计所提供的数据')
    window = run['window']
    yield 'footer', '统计时间范围（北京时间）', (
        f"{instant(window['from']):%Y-%m-%d %H:%M:%S} 至 {instant(window['to']):%Y-%m-%d %H:%M:%S}")
    basis = ('按网页列表日期及卡片首次读取时间筛选，未逐篇核查正文。'
             if run.get('sourceSearch') else '仅按资料中的日期筛选，保留与统计边界相交的记录。未联网核查。')
    yield 'footer', '整理口径', '标题须含完整项目名，剔除明显广告，项目内按链接去重。' + basis
    yield 'footer', '本次收集结束时间（北京时间）', f"{instant(run['collectionEndedAt']):%Y-%m-%d %H:%M:%S}（UTC+08:00）"


def length(value):
    return sum(2 if unicodedata.east_asian_width(ch) in 'WF' else 1 for ch in value)


def check_workbook(path, rows):
    book = load_workbook(path)
    try:
        sheet = book.active
        if sheet.max_column != 2 or sheet.max_row != len(rows) or sheet.freeze_panes != 'A2':
            raise ValueError('Unexpected Excel layout')
        for i, (kind, title, url) in enumerate(rows, 1):
            a, b = sheet[i]
            actual = b.hyperlink.target if b.hyperlink else ''
            if (a.value or '', b.value or '') != (title, url) or actual != (url if kind == 'article' else ''):
                raise ValueError(f'Excel row or hyperlink mismatch at row {i}')
            if a.data_type in ('f','e') or b.data_type in ('f','e'):
                raise ValueError(f'Unexpected formula/error at row {i}')
    finally:
        book.close()


def export(run, filename, partial=False):
    if run['finishedAsPartial'] and not partial:
        raise ValueError('请补齐数据或指明 --partial。')
    for group in run['projects']:
        for article in group['articles']:
            if not article_id(article['url']):
                raise ValueError('存在不支持的链接。')
    filename = Path(filename).absolute()
    if run.get('finishedAsPartial') and '部分' not in filename.stem and 'partial' not in filename.stem.lower():
        raise ValueError('部分报告文件名须包含“部分”或 partial')
    check_output(filename)
    rows = list(rows_for(run))
    book = Workbook()
    sheet = book.active
    sheet.title = '品牌周讯'
    sheet.sheet_view.showGridLines = False
    sheet.freeze_panes = 'A2'
    sheet.column_dimensions['A'].width = 90
    sheet.column_dimensions['B'].width = 78
    fills = {'header':'294F73', 'project':'E9EFF5', 'footer':'F3F5F7', 'status':'FFF8E8'}
    colors = {'header':'FFFFFF', 'project':'244766', 'footer':'4B5563', 'status':'8B5E13'}
    heights = {'header':28, 'project':26, 'article':54, 'blank':12, 'footer':42}
    for i, (kind, title, url) in enumerate(rows, 1):
        for j, value in enumerate((title, url), 1):
            cell = sheet.cell(i, j, value)
            cell.data_type = 's'  # User and webpage text are never formulas.
            cell.alignment = Alignment(horizontal='center' if kind=='header' else 'left',
                                       vertical='center', wrap_text=True)
            cell.font = Font(name='Arial', size=10 if kind=='footer' else 11,
                             color=colors.get(kind,'222222'), bold=kind in ('header','project'))
            if kind in fills:
                cell.fill = PatternFill('solid', fgColor=fills[kind])
        if kind == 'article':
            link = sheet.cell(i, 2)
            link.hyperlink = url
            link.font = Font(name='Arial', size=10, color='1761A0', underline='single')
        sheet.row_dimensions[i].height = min(409, max(heights.get(kind,32),
            8+17*math.ceil(length(title)/80), 8+15*math.ceil(length(url)/70)))
    sheet.print_title_rows = '1:1'
    sheet.print_area = f'A1:B{len(rows)}'
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = 'landscape'
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    return save_book(book, filename, lambda path: check_workbook(path, rows))


def check_output(path):
    path = Path(path)
    if path.suffix.lower() != '.xlsx' or path.exists() or path.is_symlink():
        raise ValueError(f'{path.name} 请提供尚不存在的 .xlsx 输出路径。')


def save_book(book, filename, validate=None):
    filename = Path(filename).absolute()
    check_output(filename)
    filename.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=filename.parent) as temp:
        staged = Path(temp) / filename.name
        try:
            book.save(staged)
        finally:
            book.close()
        if validate:
            validate(staged)
        with staged.open('rb') as source, filename.open('xb') as target:
            try:
                shutil.copyfileobj(source, target)
                target.flush()
            except OSError:
                target.close()
                filename.unlink(missing_ok=True)
                raise
    return filename


def export_details(run, filename):
    """Optional separate local decisions ledger. No URLs, active formulas or absolute paths."""
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    book = Workbook()
    sheet = book.active
    sheet.title = '筛选明细'
    headers = ('来源位置', '项目', '文章标题', '处理结果', '涉及字段', '判断原因')
    fields = ('source', 'project', 'title', 'result', 'field', 'reason')

    def populate(ws, records):
        ws.freeze_panes = 'A2'
        ws.sheet_view.showGridLines = False
        for letter, width in zip('ABCDEF', (38, 22, 62, 15, 17, 50)):
            ws.column_dimensions[letter].width = width
        def line(number, values):
            for col, value in enumerate(values, 1):
                text = ILLEGAL_CHARACTERS_RE.sub(' ', str(value))
                cell = ws.cell(number, col, text)
                cell.data_type = 's'
                cell.alignment = Alignment(wrap_text=True, vertical='center')
                cell.font = Font(name='Arial', size=11, bold=number == 1,
                                 color='FFFFFF' if number == 1 else '23374A')
                cell.fill = PatternFill('solid', fgColor='294F73' if number == 1 else
                                        ('F0F5F8' if number % 2 == 0 else 'FFFFFF'))
            ws.row_dimensions[number].height = 28 if number == 1 else 46
        line(1, headers)
        for i, row in enumerate(records, 2):
            line(i, (row[key] for key in fields))
        ws.auto_filter.ref = f'A1:F{ws.max_row}'

    populate(sheet, run['details'])
    if run['stats']['unmatched']:
        populate(book.create_sheet('未匹配'), (r for r in run['details'] if r['result']=='未匹配'))
    return save_book(book, filename)
