"""Read local article tables and legacy records without fetching any URL."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

from title_filter import TitleIndex, invalid_name, rejection, title_key
from weekly_inputs import Article, Origin, normalized, table

from weekly_dates import BJ, DATE_POLICY, as_time, classify_date, date_bounds, instant, time_relation


def identity(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:20]


def article_id(url):
    """Allow only familiar article URL shapes. Identity is separate from the original hyperlink."""
    if not isinstance(url, str) or len(url) > 32767 or re.search(r'[\s\x00-\x1f\\]', url):
        return None
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    sensitive = {'access_token','token','session','sessionid','openid','uin','key','pass_ticket',
                 'auth','authkey','cookie','code','password','ticket','api_key','wxtoken','appmsg_token'}
    if any(key.lower() in sensitive for key in parse_qs(parsed.query, keep_blank_values=True)):
        return None
    if parsed.scheme not in ('http', 'https'):
        return None
    host = parsed.netloc.lower()
    if host == 'example.invalid' and re.fullmatch(r'/articles/[a-z0-9-]+', parsed.path):
        return ('demo', parsed.path)
    if host != 'mp.weixin.qq.com':
        return None
    if re.fullmatch(r'/s/[A-Za-z0-9_-]+', parsed.path):
        return ('short', parsed.path)
    if parsed.path != '/s':
        return None
    query = parse_qs(parsed.query, keep_blank_values=True)
    for key in ('__biz', 'mid', 'idx', 'sn'):
        if len(query.get(key, [])) > 1:
            return None
    keys = tuple(query.get(k, [''])[0].strip() for k in ('__biz','mid','idx'))
    if all(keys) and keys[1].isdecimal() and keys[2].isdecimal():
        return ('long', *keys)
    token = query.get('sn', [''])[0]
    if re.fullmatch(r'[A-Za-z0-9_-]+', token):
        return ('sn', token)
    return None


WEEK = dt.timedelta(hours=168)
OUTSIDE = {'old': '早于统计开始时间', 'future': '晚于统计截止时间'}
TIME_CONFLICT = '精确发布时间晚于首次读取时间，请核实日期和时区。'


def validate_window(window, end, *, historical=False):
    start, stop = instant(window['from']), instant(window['to'])
    if start >= stop:
        raise ValueError('统计开始时间必须早于统计截止时间。')
    if stop > end:
        raise ValueError('统计截止时间（window.to）不能晚于实际收集结束时间（collectionEndedAt）。')
    if historical and stop - start != WEEK:
        raise ValueError('历史记录的原始窗口不是 168 小时，不能作为本周记录。')


def table_clock(value, option):
    try:
        if not re.search(r'[T ]\d{1,2}:\d\d', str(value)):
            raise ValueError()
        return as_time(value)
    except (ValueError, OverflowError) as exc:
        raise ValueError(f'{option} 需要有效日期和时间，例如 2025-05-14 18:00:00。') from exc


def legacy(data, source='历史记录.json', *, regroup=False):
    """Only use original project, title, link and time fields from a saved task."""
    raw = 'candidates' in data
    if regroup and not raw:
        raise ValueError('自动归类需要保留候选与逐条读取时间的 v3 采集记录。')
    if raw:
        if data.get('schemaVersion') != 3 or data.get('sourceType') != 'weread_visible_article_search':
            raise ValueError('无法识别历史任务格式。')
        digest = identity([data['window'], data['scope'],
                           [(p['id'], p['project'], p['sourceRows']) for p in data['projects']]])
        if digest != data.get('scopeDigest'):
            raise ValueError('历史记录的项目或时间范围已变化，无法确认来源。')
    elif data.get('mode') not in ('search_list', 'search_list_title_filtered', 'search_list_ad_filtered'):
        raise ValueError('仅支持 v3 任务或历史文章列表 JSON。')
    stop = data.get('collectionEndedAt')
    if not stop:
        workers = data.get('timing', {}).get('workers', [])
        times = [instant(w['endedAt']) for w in workers
                 if w.get('stage') in ('scan','run','resume') and w.get('endedAt')]
        if not times:
            raise ValueError('缺少本轮整体收集结束时间，无法用导出时间代替。')
        end = max(times)
    else:
        end = instant(stop)
    window = data['window']
    validate_window(window, end, historical=True)
    groups = []
    pool = {}
    for number, p in enumerate(data['projects'], 1):
        invalid = p['status'] == 'invalid_project' or invalid_name(p['project'])
        scan = p.get('scan', {}) if raw else {}
        blocked = p['status'] == 'blocked' or scan.get('state') in (
            'verification_required','login_required','risk_control','browser_start_failed','session_unknown')
        complete = (scan.get('coverageComplete') is True if raw else
                    p['status'] in ('complete','no_kept_titles','no_data','no_recent_data'))
        group = dict(project=normalized(p['project']) or f'未确定项目 {number}', invalid=invalid,
                     complete=complete, blocked=blocked, origin=Origin(source, 0, project_no=number),
                     formerlyEmpty=p['status']=='no_kept_titles' and not raw, rows=[])
        groups.append(group)
        if invalid:
            continue
        articles = ((data['candidates'][cid] for cid in scan['candidateIds']) if raw else p['articles'])
        for index, a in enumerate(articles, 1):
            url = None if raw and a.get('urlState') != 'ok' else a.get('url')
            origin = Origin(source, index, project_no=number)
            observed = a.get('observedAt')
            if raw and (regroup or a.get('datePolicy')) and not observed:
                raise ValueError(f'{origin.label()} 缺少卡片读取时间 observedAt，无法可靠归类。')
            raw_date = a.get('date_raw' if raw else 'dateRaw')
            relation = None
            if raw and (regroup or a.get('datePolicy')):
                if instant(observed) > end:
                    raise ValueError(f'{origin.label()} 卡片读取时间晚于收集结束时间。')
                bounds = date_bounds(raw_date, observed)
                relation = time_relation(bounds, window, observed)
                # Check v1 records against v1 semantics before applying the new
                # publication/observation consistency rule during processing.
                policy = a.get('datePolicy')
                if policy and policy not in (DATE_POLICY, 'weekly-observed-v1'):
                    raise ValueError(f'{origin.label()} 日期规则版本无法识别，请核对采集与整理版本。')
                expected = time_relation(bounds, window) if policy == 'weekly-observed-v1' else relation
                if policy and a.get('initialDateRelation') != expected:
                    raise ValueError(f'{origin.label()} 采集和归类的日期判定冲突，请核对本轮原始记录。')
            elif observed:
                try:
                    relation = classify_date(raw_date, observed, window, captured=True)
                except ValueError as exc:
                    raise ValueError(f'{origin.label()} 读取时间无效。') from exc
            item = Article(a.get('title'), url, raw_date, observed or window['to'], origin, relation)
            if not regroup:
                group['rows'].append(item)
                continue
            if relation in OUTSIDE:
                continue
            cid = scan['candidateIds'][index - 1]
            _, affected = pool.setdefault(cid, (item, set()))
            if relation in ('unknown', 'conflict') or not str(item.title or '').strip():
                # Retain this candidate for its original project(s) even if it
                # cannot be assigned by title. Do not count an issue twice.
                affected.add(number)
            else:
                group['sourceInside' if relation == 'inside' else 'sourceBoundary'] = True
    if regroup:
        destinations = [(title_key(g['project']), g) for g in groups if not g['invalid']]
        unmatched = []
        for item, affected in pool.values():
            title = TitleIndex(str(item.title or ''))
            found = False
            for project_key, target in destinations:
                matched = title.contains(project_key)
                if matched or target['origin'].project_no in affected:
                    target['rows'].append(item)
                found = found or matched
            if not found and not affected:
                unmatched.append(item)
        return groups, window, end, unmatched
    return groups, window, end


def from_tables(paths, projects, sheet, mapping, ended_at, at, since, project_sheet, auto_group):
    if auto_group and not projects:
        raise ValueError('--auto-group 需要同时提供 --projects 项目清单。')
    if not ended_at:
        raise ValueError('请用 --ended-at 指定整批实际收集结束时间。')
    end = table_clock(ended_at, '--ended-at')
    anchor = table_clock(at, '--at') if at is not None else end
    start = table_clock(since, '--since') if since is not None else anchor - WEEK
    window = {'from': start.isoformat(), 'to': anchor.isoformat()}
    validate_window(window, end)
    groups, index, unassigned = [], {}, []

    def add(name, location):
        if invalid_name(name):
            invalid = dict(project=f'项目名称未确定（第{location.row}行）', origin=location,
                           invalid=True, rows=[])
            groups.append(invalid)
            return invalid
        key = title_key(name)
        if key not in index:
            group = dict(project=name, origin=location, invalid=False, complete=True, blocked=False, rows=[])
            index[key] = group
            groups.append(group)
        return index[key]

    if projects:
        for origin, row in table(projects, project_sheet or sheet, project_list=True, mapping=mapping):
            add(normalized(row['项目']), origin)
        if not index:
            raise ValueError(f'{Path(projects).name} 没有可识别的项目名称。')
    # Compare each normalized title with the entire list before slicing.
    # A title belonging to a later batch must not count as unmatched.
    for number, path in enumerate(paths, 1):
        for origin, row in table(path, sheet, allow_auto=bool(projects), auto_only=auto_group,
                                 mapping=mapping, file_no=number):
            name = normalized(row.get('项目'))
            observed = window['to']
            if '读取时间' in row:
                try:
                    observed = table_clock(row['读取时间'], '读取时间').isoformat()
                except ValueError as exc:
                    raise ValueError(f'{origin.label()} {exc}') from exc
                if instant(observed) > end:
                    raise ValueError(f'{origin.label()} 读取时间晚于收集结束时间。')
            relation = classify_date(row['发布时间'], observed, window, captured='读取时间' in row)
            article = Article(row['文章标题'], row.get('链接'), row['发布时间'], observed, origin, relation)
            if projects and (auto_group or not name):
                if relation in OUTSIDE:
                    # Record an out-of-window row once, without requiring a title.
                    unassigned.append(article)
                    continue
                title = TitleIndex(str(article.title or ''))
                matches = [group for project, group in index.items() if title.contains(project)]
                if not matches:
                    unassigned.append(article)
                for group in matches:
                    group['rows'].append(article)
                continue
            if projects and title_key(name) not in index:
                raise ValueError(f'{origin.label()} 项目不在清单中，请核实或用 --auto-group 按标题重新归类。')
            add(name, origin)['rows'].append(article)
    return groups, window, end, unassigned


def select(groups, offset, limit):
    if offset < 0 or (limit is not None and limit < 1):
        raise ValueError('偏移量须为非负数，数量须为正数。')
    if not any(not group['invalid'] for group in groups):
        raise ValueError('没有有效项目。请填写项目列或用 --projects 提供有效项目清单，原始任务请核对项目来源。')
    selected, valid = [], 0
    for group in groups:
        if not group['invalid']:
            valid += 1
            if limit is not None and valid > offset + limit:
                break
        if offset and valid <= offset:
            continue
        selected.append(group)
    if not any(not group['invalid'] for group in selected):
        raise ValueError('指定范围没有项目，请核对清单或选择范围。')
    return selected


class Decisions:
    """Keep row diagnostics separate from opt-in detail titles and local paths."""
    def __init__(self, details):
        self.details = [] if details else None
        self.problems = []
        self._reported = set()

    def log(self, origin, name, title, result, reason, field=''):
        if field and (origin, field, reason) not in self._reported:
            self._reported.add((origin, field, reason))
            self.problems.append(dict(source=origin.label(), field=field, reason=reason))
        if self.details is not None:
            self.details.append(dict(source=origin.label(), project=name, title=title,
                                     result=result, reason=reason, field=field))


def screen_group(group, window, end, period, metrics, all_ids, decisions):
    name = group['project']
    out = dict(project=name, articles=[], reason='', status='complete')
    if group['invalid']:
        metrics['invalidGroups'] += 1
        out.update(status='invalid_project', reason='项目名称缺失或未确定。')
        if group['rows']:
            for article in group['rows']:
                decisions.log(article.origin, name, str(article.title or ''), '跳过', out['reason'], '项目')
        else:
            decisions.log(group['origin'], name, '', '跳过', out['reason'], '项目')
        return out
    inside = group.get('sourceInside', False) or (group.get('formerlyEmpty', False) and not group['rows'])
    issues, seen = [], set()
    missing_dates, boundaries = 0, int(group.get('sourceBoundary', False))
    if not group['complete'] or group['blocked']:
        issues.append('原记录未完成。')
        decisions.log(group['origin'], name, '', '未完成', issues[-1], '项目状态')
    for article in group['rows']:
        title = str(article.title or '').strip()

        def record(result, reason, field=''):
            decisions.log(article.origin, name, title, result, reason, field)

        try:
            stamp = instant(article.observed)
        except (AttributeError, TypeError, OverflowError, ValueError):
            stamp = None
        if stamp is None or stamp > end:
            reason = '记录时间无效。' if stamp is None else '记录时间晚于收集结束时间。'
            issues.append(reason)
            record('待修正', reason, '记录时间')
            continue
        relation = article.relation or classify_date(article.date, article.observed, window)
        if relation in OUTSIDE:
            record('排除', OUTSIDE[relation])
            continue
        if relation == 'conflict':
            metrics['timeConflicts'] += 1
            issues.append(TIME_CONFLICT)
            record('待修正', TIME_CONFLICT, '发布时间')
            continue
        if relation == 'unknown':
            missing_dates += 1
            metrics['uncertainDates'] += 1
            record('待修正', '日期格式无法识别。' if normalized(article.date) else '缺少发布时间。', '发布时间')
            continue
        if relation == 'inside':
            inside = True
        else:
            boundaries += 1
            metrics['boundaryDates'] += 1
        if not title:
            issues.append('缺少文章标题。')
            record('待修正', issues[-1], '文章标题')
            continue
        rejected = rejection(name, title)
        if rejected:
            metrics['mismatches' if rejected[0]=='title_mismatch' else 'rejectedAds'] += 1
            record('排除', rejected[1])
            continue
        address = str(article.url or '').strip()
        key = article_id(address)
        if not key:
            metrics['invalidLinks'] += 1
            issues.append('缺少有效的原文地址，或显示地址与超链接冲突。')
            record('待修正', issues[-1], '链接')
            continue
        if key in seen:
            metrics['duplicates'] += 1
            record('排除', '同项目重复链接')
            continue
        seen.add(key)
        all_ids.add(key)
        metrics['articleRows'] += 1
        out['articles'].append(dict(title=title, url=address))
        if relation == 'boundary':
            metrics['boundaryKept'] += 1
        record('保留', '标题含完整项目名，日期与统计边界相交' if relation == 'boundary' else '标题含完整项目名')
    if missing_dates:
        issues.append(f'{missing_dates} 条记录的发布时间无法确认，未计入结果。')
    if issues:
        metrics['incomplete'] += 1
        out.update(status='blocked' if group['blocked'] else 'partial', reason=' '.join(dict.fromkeys(issues)))
    elif not seen and (inside or boundaries):
        metrics['filteredEmpty'] += 1
        reason = (f'{period}有记录，按标题和广告规则筛选后无保留文章。' if inside
                  else '只有与时间边界相交的记录，筛选后无保留文章。')
        out.update(status='no_kept_titles', reason=reason)
    elif not seen and metrics['unassignable']:
        metrics['incomplete'] += 1
        out.update(status='partial', reason='暂无匹配记录，另有缺少标题的文章无法归类。')
    elif not seen:
        metrics['noRecentData'] += 1
        out.update(status='no_recent_data', reason=f'所提供的资料中没有{period}数据。')
    return out


def build_report(path, *, projects=None, ended_at=None, at=None, since=None, sheet='Sheet1',
                 column=None, offset=0, limit=None, project_sheet=None, auto_group=False,
                 title_column=None, date_column=None, link_column=None, observed_column=None, details=False):
    paths = [Path(p) for p in path] if isinstance(path, (list, tuple)) else [Path(path)]
    if not paths:
        raise ValueError('请提供至少一份文章表或单个历史 JSON。')
    mapping = {'项目': column, '文章标题': title_column, '发布时间': date_column, '链接': link_column, '读取时间': observed_column}
    checkpoint = any(p.suffix.lower() == '.json' for p in paths)
    if checkpoint:
        if len(paths) != 1 or any((projects, ended_at, at, since, project_sheet, *mapping.values())):
            raise ValueError('历史 JSON 请单独导入并保留原项目和时间信息。')
        source = paths[0]
        try:
            data = json.loads(source.read_text(encoding='utf-8-sig'))
            if auto_group:
                groups, window, end, unassigned = legacy(data, source.name, regroup=True)
            else:
                groups, window, end = legacy(data, source.name)
                unassigned = []
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) else '请检查项目、时间字段和文章记录。'
            raise ValueError(f'{source.name} 历史记录无效。{reason}') from exc
    else:
        groups, window, end, unassigned = from_tables(paths, projects, sheet, mapping, ended_at, at,
                                                      since, project_sheet, auto_group)
    selected = select(groups, offset, limit)
    total = sum(not g['invalid'] for g in groups)
    count = sum(not g['invalid'] for g in selected)
    period = '近7天' if instant(window['to']) - instant(window['from']) == WEEK else '统计期内'
    metrics = dict(articleRows=0, invalidGroups=0, noRecentData=0, filteredEmpty=0, incomplete=0,
                   rejectedAds=0, mismatches=0, duplicates=0, uncertainDates=0, timeConflicts=0, invalidLinks=0,
                   boundaryDates=0, boundaryKept=0, unmatched=0, unassignable=0, totalProjects=total,
                   processedProjects=count, remainingProjects=total-count, offset=offset)
    decisions = Decisions(details)
    for article in unassigned:
        relation = article.relation or classify_date(article.date, article.observed, window)
        title = str(article.title or '').strip()
        if relation in OUTSIDE:
            decisions.log(article.origin, '', title, '排除', OUTSIDE[relation])
            continue
        if relation == 'conflict':
            metrics['timeConflicts'] += 1
            decisions.log(article.origin, '', title, '待修正', TIME_CONFLICT, '发布时间')
            if title:
                continue
        if not title:
            metrics['unassignable'] += 1
            decisions.log(article.origin, '', '', '待修正', '缺少标题，无法归类。', '文章标题')
        else:
            metrics['unmatched'] += 1
            decisions.log(article.origin, '', title, '未匹配', '标题未包含清单中任何完整项目名')
    all_ids = set()
    output = [screen_group(g, window, end, period, metrics, all_ids, decisions) for g in selected]
    metrics.update(groups=len(output), uniqueArticles=len(all_ids))
    report = dict(projects=output, window=window, collectionEndedAt=end.isoformat(),
                  finishedAsPartial=bool(metrics['incomplete'] or metrics['unassignable'] or metrics['timeConflicts']),
                  stats=metrics, problems=decisions.problems, datePolicy=DATE_POLICY,
                  sourceSearch=checkpoint and auto_group)
    if details:
        report['details'] = decisions.details
    return report
