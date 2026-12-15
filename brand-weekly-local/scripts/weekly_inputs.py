"""Read article tables and project lists. Never evaluate formulas or open a URL."""
from __future__ import annotations

import csv
from dataclasses import dataclass
import datetime as dt
from pathlib import Path
import re
import unicodedata


def normalized(value) -> str:
    return unicodedata.normalize('NFKC', str(value if value is not None else '')).strip()


def header_key(value):
    return re.sub(r'[\s_-]+', '', normalized(value).casefold())


ALIASES = {
    '项目': ('项目', '项目名', '项目名称', '品牌', '品牌名', '品牌名称', 'project', 'project_name', 'brand'),
    '文章标题': ('文章标题', '标题', '文章名称', 'title', 'article_title', 'headline'),
    '发布时间': ('发布时间', '发布日期', '发表时间', '发表日期', '文章发布时间', '日期',
                 'published_at', 'published_date', 'publish_time', 'publish_date', 'date'),
    '读取时间': ('读取时间', '观察时间', '卡片读取时间', 'observed_at'),
    '链接': ('链接', '文章链接', '文章地址', '文章URL', '原文链接', '原文地址', '网址',
             'link', 'url', 'article_url', 'original_url'),
}
OPTIONS = {'项目': '--column', '文章标题': '--title-column',
           '发布时间': '--date-column', '链接': '--link-column', '读取时间': '--observed-column'}


@dataclass(frozen=True)
class Origin:
    file: str
    row: int
    sheet: str = ''
    project_no: int | None = None
    file_no: int | None = None

    @property
    def display_file(self):
        return f'文件{self.file_no:02d} · {self.file}' if self.file_no is not None else self.file

    def label(self):
        if self.project_no is not None:
            suffix = f' 第{self.row}条' if self.row else ''
            return f'{self.file} 第{self.project_no}个项目{suffix}'
        panel = f' / {self.sheet}' if self.sheet else ''
        return f'{self.display_file}{panel} 第{self.row}行'


@dataclass(frozen=True)
class Article:
    title: object
    url: object
    date: object
    observed: str
    origin: Origin
    relation: str | None = None


def excel_value(cell):
    value = cell.value
    # Excel serials have no separate date type. Interpret a midnight serial as
    # a whole day only if the displayed format explicitly omits the clock.
    if isinstance(value, dt.datetime) and value.time() == dt.time.min:
        fmt = cell.number_format or ''
        fmt = re.sub(r'"(?:[^"]|"")*"|\\.|_.|\*.|\[(?![hms]+\])[^\]]*\]', '', fmt, flags=re.I)
        positive = fmt.split(';', 1)[0].lower()
        if re.search('[yd]', positive) and not re.search(r'[hs]|am/pm|a/p|:', positive):
            return value.date()
    return value


def source_rows(path, sheet, file_no=None):
    path = Path(path)
    display = Origin(path.name, 0, file_no=file_no).display_file
    if path.suffix.lower() == '.csv':
        with path.open(encoding='utf-8-sig', newline='') as stream:
            reader = csv.reader(stream, strict=True)
            try:
                while True:
                    number = reader.line_num + 1
                    row = next(reader, None)
                    if row is None:
                        break
                    yield Origin(path.name, number, file_no=file_no), row, {}
            except (csv.Error, UnicodeDecodeError) as exc:
                raise ValueError(f'{display} 第{number}行附近无法读取，请检查 UTF-8 编码和 CSV 引号。') from exc
        return
    if path.suffix.lower() != '.xlsx':
        raise ValueError(f'{display} 需要 .xlsx 或 UTF-8 .csv 文件。')
    from openpyxl import load_workbook
    from openpyxl.utils.exceptions import InvalidFileException
    from zipfile import BadZipFile
    try:
        # Normal mode exposes hyperlink relationships. Formula text is never executed.
        book = load_workbook(path, read_only=False, data_only=False, keep_links=False)
    except (InvalidFileException, BadZipFile, OSError, ValueError) as exc:
        raise ValueError(f'{display} 无法作为 Excel 读取，请检查文件格式、加密状态和读权限。') from exc
    try:
        if sheet not in book.sheetnames:
            raise ValueError(f'{display} 找不到工作表“{sheet}”。')
        for number, row in enumerate(book[sheet].iter_rows(), 1):
            origin = Origin(path.name, number, sheet, file_no=file_no)
            values, links = [], {}
            for i, cell in enumerate(row):
                if cell.data_type in ('f', 'e'):
                    raise ValueError(f'{origin.label()} {cell.coordinate} 含公式或错误值，请改为普通文本、日期或插入的超链接。')
                values.append(excel_value(cell))
                if cell.hyperlink:
                    # Do not fall back to a displayed URL for internal/file links.
                    links[i] = cell.hyperlink.target or ''
            yield origin, values, links
    finally:
        book.close()


def resolve_header(header, required, optional, mapping, where):
    found = {}
    for field in (*required, *optional):
        override = mapping.get(field)
        names = (override,) if override else ALIASES[field]
        keys = {header_key(n) for n in names}
        matches = [i for i, v in enumerate(header) if header_key(v) in keys]
        if len(matches) > 1:
            raise ValueError(f'{where} 有多列可作“{field}”，请用 {OPTIONS[field]} 指定唯一列名或重命名重复列。')
        if not matches:
            if field in required or (override and field != '项目'):
                hint = '，或另附 --projects 项目清单以自动归类' if field == '项目' else ''
                raise ValueError(f'{where} 缺少“{override or field}”列，请检查表头{hint}。')
            continue
        if matches[0] in found.values():
            raise ValueError(f'{where} 同一列不能同时用于两个字段，请检查“{field}”映射。')
        found[field] = matches[0]
    return found


def table(path, sheet, *, project_list=False, allow_auto=False, auto_only=False, mapping=None, file_no=None):
    rows = source_rows(path, sheet, file_no)
    try:
        first = next(rows, None)
        if first is None:
            raise ValueError(f'{Origin(Path(path).name, 0, file_no=file_no).display_file} 未找到首行表头。')
        origin, header, _ = first
        required, optional = ['项目'], []
        if not project_list:
            required = ['文章标题', '发布时间']
            optional = ['链接', '读取时间']
            if not auto_only:
                (optional if allow_auto else required).append('项目')
        columns = resolve_header(header, required, optional, mapping or {}, origin.label())
        if not project_list and '链接' not in columns and Path(path).suffix.lower() == '.csv':
            raise ValueError(f'{origin.label()} 请提供“链接”列或用 --link-column 指定。')
        for location, cells, links in rows:
            if not any(normalized(value) for value in cells) and not links:
                continue
            row = {key: cells[i] if i < len(cells) else None for key, i in columns.items()}
            for field in ('项目', '文章标题'):
                text = str(row.get(field) or '')
                if len(text) > 32767 or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]', text):
                    raise ValueError(f'{location.label()} {field} 含不支持的控制字符或长度超过 Excel 上限。')
            if not project_list:
                link_index = columns.get('链接')
                title_index = columns['文章标题']
                display = str(row.get('链接') or '').strip()
                if link_index in links:
                    target = links[link_index]
                    # Conflicting URL text and link targets need a human decision.
                    row['链接'] = (None if re.match(r'https?://', display, re.I) and display != target
                                 else target)
                elif not display and title_index in links:
                    row['链接'] = links[title_index]
            yield location, row
    except OSError as exc:
        display = Origin(Path(path).name, 0, file_no=file_no).display_file
        raise ValueError(f'{display} 无法读取，请检查文件位置与读取权限。') from exc
    finally:
        rows.close()
