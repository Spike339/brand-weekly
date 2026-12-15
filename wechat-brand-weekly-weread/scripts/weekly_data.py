"""Local project records, conservative date handling and two-column XLSX output."""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import math
import re
import unicodedata
from pathlib import Path

from weekly_dates import BJ, date_bounds, instant, time_relation
from title_rules import invalid_name, title_key

DONE = {'complete', 'no_recent_data', 'invalid_project'}


def now() -> str:
    return dt.datetime.now(BJ).isoformat(timespec='seconds')


def normalized(value) -> str:
    return unicodedata.normalize('NFKC', str(value or '')).strip()


def identity(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:20]


def atomic(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def prepare(input_file, output, sheet='Sheet1', column='项目', limit=5, at=None, offset=0):
    from openpyxl import load_workbook
    output = Path(output).resolve()
    if output.exists():
        raise ValueError('Run already exists; resume it or choose a new output path')
    workbook = load_workbook(input_file, read_only=True, data_only=True)
    try:
        rows = workbook[sheet].iter_rows(values_only=True)
        headers = [normalized(v) for v in next(rows, ())]
        indices = [i for i, value in enumerate(headers) if value == column]
        if len(indices) != 1:
            raise ValueError(f'Expected exactly one column named {column!r}')
        index = indices[0]
        projects, names, encountered = [], {}, set()
        valid_count = selected_count = 0
        for row_number, row in enumerate(rows, 2):
            if not any(normalized(v) for v in row):
                continue
            name = normalized(row[index] if len(row) > index else '')
            invalid = invalid_name(name)
            key = title_key(name)
            if not invalid and key in names:
                names[key]['sourceRows'].append(row_number)
                continue
            if not invalid:
                if key in encountered:continue
                if limit is not None and selected_count >= limit:break
                encountered.add(key)
                valid_count += 1
                if valid_count <= offset:continue
            elif valid_count < offset:
                continue
            title = f'{name or "项目名缺失"}（第{row_number}行）' if invalid else name
            item = dict(id=identity([sheet, row_number, title]) if invalid else identity(title), project=title,
                        sourceRows=[row_number], status='invalid_project' if invalid else 'pending',
                        reason='项目名称缺失或未确定。' if invalid else '',
                        scan=dict(state='pending', candidateIds=[], coverageComplete=False, issues=[]), articles=[])
            projects.append(item)
            if not invalid:
                names[key] = item
                selected_count += 1
    finally:
        workbook.close()
    if not selected_count:
        raise ValueError('所选范围没有有效项目。请核对项目列、名称和起始位置。')
    end = instant(at) if at else instant(now())
    run = dict(schemaVersion=3, createdAt=now(), collectionStartedAt=None, collectionEndedAt=None,
               source=dict(file=str(Path(input_file).resolve()), sheet=sheet, column=column, columnIndex=index+1),
               sourceType='weread_visible_article_search',
               scope=dict(limit=limit, offset=offset, expectedProjectIds=[p['id'] for p in projects]),
               window=dict(**{'from': (end-dt.timedelta(hours=168)).isoformat(), 'to': end.isoformat()}, timeZone='Asia/Shanghai'),
               projects=projects, candidates={}, observations={}, decisions={}, events=[], timing=dict(workers=[]))
    run['scopeDigest'] = scope_digest(run)
    atomic(output, run)
    return run


def scope_digest(run):
    return identity([run['window'], run['scope'], [(p['id'], p['project'], p['sourceRows']) for p in run['projects']]])


def load_run(path):
    run = json.loads(Path(path).read_text(encoding='utf-8'))
    if run.get('schemaVersion') != 3 or run.get('sourceType') != 'weread_visible_article_search':
        raise ValueError('Use a fresh WeRead weekly record, not a desktop/old report')
    if run.get('scopeDigest') != scope_digest(run):
        raise ValueError('Prepared projects/window changed; create a new run instead')
    return run


def candidate_digest(run, project):
    return identity([(cid, run['candidates'][cid]) for cid in sorted(project['scan']['candidateIds'])
                     if run['candidates'][cid].get('needsReview')])


def import_decisions(run, filename):
    data = json.loads(Path(filename).read_text(encoding='utf-8'))
    items = data.get('projects', [])
    lookup = {p['id']:p for p in items}
    expected = {p['id'] for p in run['projects'] if p['status'] != 'invalid_project'}
    if len(lookup) != len(items) or set(lookup) != expected:
        raise ValueError('Decision file must cover exactly the prepared valid projects')
    for project in run['projects']:
        if project['status'] == 'invalid_project':
            continue
        item = lookup[project['id']]
        if item.get('candidateDigest') != candidate_digest(run, project):
            raise ValueError(f'{project["project"]}: stale decisions; use the current review queue')
        decisions = item.get('decisions', [])
        ids = [v['id'] for v in decisions]
        required = {cid for cid in project['scan']['candidateIds'] if run['candidates'][cid].get('needsReview')}
        if len(set(ids)) != len(ids) or set(ids) != required:
            raise ValueError(f'{project["project"]}: each potentially recent/unknown-date candidate needs one decision')
        for decision in decisions:
            if decision.get('action') not in ('include','exclude','needs_context') or not str(decision.get('reason','')).strip():
                raise ValueError('Each decision needs a valid action and a specific reason')
            other = decision.get('duplicateOf')
            if other and (decision['action'] != 'exclude' or other == decision['id'] or other not in required):
                raise ValueError('Duplicate exclusion must reference another candidate in this project')
        run['decisions'][project['id']] = dict(candidateDigest=item['candidateDigest'],
                                             items={v['id']:v for v in decisions}, reviewedAt=now())
    run['collectionEndedAt'] = None
    reconcile(run)


def reconcile(run):
    for project in run['projects']:
        if project['status'] == 'invalid_project':
            continue
        scan = project['scan']
        issues = list(scan.get('issues', []))
        if not scan.get('coverageComplete'):
            issues.append('当前搜索索引的近7天范围尚未查完：' + scan.get('stopReason','尚未搜索'))
        decision = run['decisions'].get(project['id'])
        valid_decision = decision and decision.get('candidateDigest') == candidate_digest(run, project)
        if not valid_decision:
            issues.append('候选文章尚未完成本次批量筛选。')
        articles, seen = [], set()
        blocked=scan.get('state') in ('login_required','verification_required','risk_control','browser_start_failed')
        if valid_decision:
            for cid, choice in decision['items'].items():
                if choice['action'] == 'exclude':
                    other = choice.get('duplicateOf')
                    if other and decision['items'][other]['action'] == 'exclude':
                        issues.append(f'{cid}的同稿去重指向了另一条排除项，需重新复核。')
                    continue
                observation = run['observations'].get(cid, {})
                if observation.get('state') in ('login_required','verification_required','risk_control'):blocked=True
                if choice['action'] == 'needs_context':
                    issues.append(f'{run["candidates"][cid]["title"]}：'+observation.get('reason','内容筛选待复核。'))
                    continue
                if observation.get('state') == 'outside_window':
                    continue
                if observation.get('state') != 'verified':
                    issues.append(f'{run["candidates"][cid]["title"]}：' + observation.get('reason','标题/实际发布时间/链接尚未核对。'))
                    continue
                article = dict(observation['article'], selectionReason=choice['reason'])
                if article['canonicalId'] not in seen:
                    articles.append(article)
                    seen.add(article['canonicalId'])
        project['articles'] = sorted(articles,key=lambda a:a['publishedAt'],reverse=True)
        project['issues'] = list(dict.fromkeys(issues))
        project['reason'] = '；'.join(project['issues'])
        project['status'] = ('blocked' if blocked else 'partial') if issues else ('complete' if articles else 'no_recent_data')
        project['checkedAt'] = now()


def finish(run, partial=False):
    if run.get('collectionEndedAt'):
        validate(run, partial)
        return
    reconcile(run)
    if not partial and any(p['status'] not in DONE for p in run['projects']):
        raise ValueError('Unresolved projects; resolve them or explicitly finish a partial run')
    if not run['collectionEndedAt']:
        run['collectionEndedAt'] = now()
    if run['collectionStartedAt']:
        run['timing']['collectionWallSeconds'] = (instant(run['collectionEndedAt'])-instant(run['collectionStartedAt'])).total_seconds()
    run['finishedAsPartial'] = any(p['status'] not in DONE for p in run['projects'])


def validate(run, partial=False):
    if run['scopeDigest'] != scope_digest(run):
        raise ValueError('Prepared scope/window changed')
    if not run.get('collectionEndedAt'):
        raise ValueError('Overall collection end time has not been recorded')
    if not partial and any(p['status'] not in DONE for p in run['projects']):
        raise ValueError('Use --partial for an unfinished report')
    if partial is False and run.get('finishedAsPartial'):
        raise ValueError('This run was finished as partial')
    end = instant(run['collectionEndedAt'])
    for p in run['projects']:
        if p.get('checkedAt') and instant(p['checkedAt']) > end:
            raise ValueError('End time precedes project review')
        if p['status'] == 'complete' and not p['articles']:
            raise ValueError('Complete project without articles')
        if p['status'] == 'no_recent_data' and (not p['scan']['coverageComplete'] or p['issues']):
            raise ValueError('No-data status without completed coverage')
        for article in p['articles']:
            if article.get('metadataVerified') is not True or time_relation(article.get('dateBounds'),run['window']) != 'inside':
                raise ValueError('Unverified or out-of-window article')
            if instant(article['collectedAt']) > end:
                raise ValueError('End time precedes article collection')


def export(run, filename, partial=False):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    validate(run, partial)
    filename = Path(filename).resolve()
    if run.get('finishedAsPartial') and '部分' not in filename.stem and 'partial' not in filename.stem.lower():
        raise ValueError('Partial report filename must contain 部分 or partial')
    if filename.exists():
        raise ValueError('Output exists; choose a new path')
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = '品牌周讯'
    sheet.sheet_view.showGridLines = False
    sheet.freeze_panes = 'A2'
    sheet.column_dimensions['A'].width = 88
    sheet.column_dimensions['B'].width = 67
    rows = [('header','文章标题','链接')]
    for project in run['projects']:
        rows.append(('project','项目：'+project['project'],''))
        for article in project['articles']:
            rows.append(('article',article['title'],article['url']))
        if project['status'] == 'no_recent_data':
            rows.append(('status','没有近7天数据：本次微信读书搜索索引已查完，按品牌及产业动态口径筛选后无符合条件文章。',''))
        elif project['status'] not in ('complete',):
            label = {'invalid_project':'项目名称待确认','blocked':'采集受阻'}.get(project['status'],'采集未完成')
            rows.append(('status',label+'：'+project.get('reason','尚未执行。'),''))
    rows += [('blank','',''),('footer','数据来源','微信读书公众号文章搜索索引；覆盖仅限本次可见检索结果'),
             ('footer','统计时间范围（北京时间）',f"{instant(run['window']['from']):%Y-%m-%d %H:%M:%S} 至 {instant(run['window']['to']):%Y-%m-%d %H:%M:%S}（UTC+08:00）"),
             ('footer','本次收集结束时间（北京时间）',f"{instant(run['collectionEndedAt']):%Y-%m-%d %H:%M:%S}（UTC+08:00）")]
    for row_number,(kind,title,url) in enumerate(rows,1):
        for col,value in enumerate((title,url),1):
            cell = sheet.cell(row_number,col,str(value))
            cell.data_type = 's'
            cell.font = Font(name='Microsoft YaHei',size=11,color='172B4D')
            cell.alignment = Alignment(vertical='top',wrap_text=True)
        units = sum(2 if unicodedata.east_asian_width(ch) in 'WF' else 1 for ch in title)
        link_units = sum(2 if unicodedata.east_asian_width(ch) in 'WF' else 1 for ch in url)
        sheet.row_dimensions[row_number].height = max(30,math.ceil(units/85)*17+8,
                                                    math.ceil(link_units/64)*14+8 if kind=='article' else 0)
        if kind == 'header':
            for cell in sheet[row_number]:
                cell.fill = PatternFill('solid',fgColor='254B70'); cell.font=Font(name='Microsoft YaHei',size=11,bold=True,color='FFFFFF')
        elif kind == 'project':
            for cell in sheet[row_number]:
                cell.fill=PatternFill('solid',fgColor='DCE8F4'); cell.font=Font(name='Microsoft YaHei',size=11,bold=True,color='254B70')
        elif kind == 'article':
            cell=sheet.cell(row_number,2);cell.hyperlink=url;cell.font=Font(name='Arial',size=10,color='145CA4',underline='single')
            if row_number%2:
                for cell in sheet[row_number]:cell.fill=PatternFill('solid',fgColor='F2F6FA')
        elif kind == 'status':
            for cell in sheet[row_number]:cell.fill=PatternFill('solid',fgColor='FFF2D8')
        elif kind == 'footer':
            for cell in sheet[row_number]:cell.font=Font(name='Microsoft YaHei',size=10,color='52657A')
            sheet.row_dimensions[row_number].height=34
    sheet.print_options.horizontalCentered = True
    sheet.print_title_rows = '1:1'
    sheet.print_area = f'A1:B{len(rows)}'
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = 'landscape'
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    filename.parent.mkdir(parents=True,exist_ok=True)
    workbook.save(filename)
    preview = filename.with_suffix('.preview.html')
    body=''.join(f'<tr class="{kind}"><td>{html.escape(title)}</td><td>'+
                 (f'<a href="{html.escape(url,quote=True)}">{html.escape(url)}</a>' if kind=='article' else html.escape(url))+'</td></tr>' for kind,title,url in rows)
    preview.write_text('<!doctype html><meta charset="utf-8"><title>品牌周讯预览</title><style>body{font:14px system-ui;margin:24px}table{border-collapse:collapse;width:100%;table-layout:fixed}td{padding:10px;vertical-align:top;overflow-wrap:anywhere}.header{background:#254b70;color:white;font-weight:bold}.project{background:#dce8f4;font-weight:bold}.status{background:#fff2d8}.footer{color:#52657a}tr:nth-child(2n){background-color:#f2f6fa}</style><table>'+body+'</table>',encoding='utf-8')
    return dict(output=str(filename),preview=str(preview),projects=len(run['projects']),articles=sum(len(p['articles']) for p in run['projects']),collectionEndedAt=run['collectionEndedAt'])
