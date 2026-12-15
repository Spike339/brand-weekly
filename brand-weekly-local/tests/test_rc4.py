"""Additional RC4 regressions. Use only in an explicitly requested offline run."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from title_filter import advertisement_reason, project_in_title, rejection
from weekly_data import build_report, identity
from weekly_dates import DATE_POLICY
from weekly_export import rows_for

END = '2025-05-14T18:00:00+08:00'
OBS = '2025-05-14T10:00:00+08:00'
DATE = '2025-05-12'
URL = 'https://example.invalid/articles/demo'
HEAD = ['标题', '日期', '链接']
BRAND = '示例香米'


class TitleRules(unittest.TestCase):
    def test_region_or_generic_name_alone_is_not_the_project(self):
        for title in ('云禾镇中心学校校庆', '示例县香米上市', '一粒香米的品牌之路'):
            self.assertEqual(rejection('云禾香米', title)[0], 'title_mismatch')
        self.assertIsNone(rejection('云禾香米', '【云禾·香米】产业发展大会召开'))

    def test_boundaries_and_multiple_occurrences(self):
        for title in ('TEAL新品', 'iTea获奖', 'TEA10号', 'BTEA9'):
            self.assertFalse(project_in_title('Tea', title), title)
        for title in ('Ｔｅａ产业大会', 'Green TEA Expo', 'TEA10 与 Tea 共同参展',
                      'iTea、Tea亮相', 'T.E.A. 展会'):
            self.assertTrue(project_in_title('Tea', title), title)
        self.assertTrue(project_in_title('品牌1', '品牌10和品牌1亮相'))
        self.assertTrue(project_in_title('品牌1', '品牌１ 2026年大事记'))
        self.assertFalse(project_in_title('品牌1', '品牌１０获奖'))

    def test_protected_news_still_rejects_independent_sales(self):
        prefix = '示例春茶500克礼盒装 茶号2013 '
        for report in ('摘得金奖', '斩获大奖', '销量翻倍', '交易额突破亿元', '参加国际展会',
                       '抽检通报', '产业升级', '出口增长', '包装标准发布'):
            with self.subTest(report=report):
                self.assertIsNone(advertisement_reason(prefix + report))
                for call in ('立即下单', '扫码购买', '限时抢购', '仅售99元', '厂家直销'):
                    self.assertIsNotNone(advertisement_reason(prefix + report + '，' + call))
        self.assertIsNotNone(advertisement_reason(prefix + '附检测报告'))
        self.assertIsNotNone(advertisement_reason('示例春茶 盒装500克特级新茶年货礼盒'))
        self.assertIsNone(advertisement_reason('示例春茶抽检通报：盒装500克特级新茶年货礼盒'))


class ImportRules(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket', side_effect=AssertionError('Unexpected network access')))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.projects = self.csv('项目.csv', [['项目'], [BRAND]])

    def csv(self, name, rows):
        path = self.folder/name
        path.parent.mkdir(exist_ok=True, parents=True)
        with path.open('w', encoding='utf-8-sig', newline='') as stream:
            csv.writer(stream).writerows(rows)
        return path

    def test_outside_rows_go_to_details_only(self):
        path = self.csv('记录.csv', [HEAD, ['', '2025-01-01', URL],
                                    ['无关新闻', '2025-06-01', URL], ['', '2025-06-01', URL]])
        report = build_report(path, projects=self.projects, ended_at=END, details=True)
        self.assertFalse(report['finishedAsPartial'])
        self.assertEqual(report['stats']['unmatched'], 0)
        self.assertEqual(report['stats']['unassignable'], 0)
        self.assertEqual([item['result'] for item in report['details']], ['排除'] * 3)
        self.assertEqual(report['projects'][0]['status'], 'no_recent_data')

    def test_unknown_date_empty_title_still_blocks(self):
        path = self.csv('缺失.csv', [HEAD, ['', '日期不明', URL]])
        report = build_report(path, projects=self.projects, ended_at=END)
        self.assertTrue(report['finishedAsPartial'])
        self.assertEqual(report['stats']['noRecentData'], 0)

    def test_zero_valid_projects_vs_zero_articles(self):
        for label in ('', '（未确定）', '待定', '!!!'):
            path = self.csv('无项目.csv', [['项目', *HEAD], [label, BRAND, DATE, URL]])
            with self.assertRaisesRegex(ValueError, '有效项目'):
                build_report(path, ended_at=END)
        path = self.csv('混合.csv', [['项目', *HEAD], ['待定', BRAND, DATE, URL],
                                    [BRAND, BRAND, '2025-01-01', URL]])
        report = build_report(path, ended_at=END)
        self.assertFalse(report['finishedAsPartial'])
        self.assertEqual(report['stats']['invalidGroups'], 1)
        self.assertEqual(report['stats']['noRecentData'], 1)

    def test_same_file_names_distinct_but_one_row_diagnosed_once(self):
        projects = self.csv('双项目.csv', [['项目'], ['示例春茶'], [BRAND]])
        paths = [self.csv(name + '/文章.csv', [HEAD, [BRAND + '与示例春茶', '', URL]])
                 for name in ('东区', '西区')]
        result = build_report(paths, projects=projects, ended_at=END, details=True)
        self.assertEqual(len(result['problems']), 2)
        sources = {p['source'] for p in result['problems']}
        self.assertEqual(sources, {p['source'] for p in result['details']})
        self.assertEqual(sources, {'文件01 · 文章.csv 第2行', '文件02 · 文章.csv 第2行'})

    def test_absolute_times_compared_in_one_zone(self):
        for date in ('2025-05-14T02:00:00Z', '2025-05-14 10:00', '2025-05-14', '昨天', '1小时前'):
            path = self.csv('时刻.csv', [[*HEAD, '读取时间'], [BRAND, date, URL, OBS]])
            report = build_report(path, projects=self.projects, ended_at=END)
            self.assertEqual(report['stats']['articleRows'], 1, date)
            self.assertFalse(report['problems'], date)
        path = self.csv('冲突.csv', [[*HEAD, '读取时间'], [BRAND, '2025-05-14T09:00:00Z', URL, OBS]])
        report = build_report(path, projects=self.projects, ended_at=END)
        self.assertTrue(report['finishedAsPartial'])
        self.assertEqual(report['stats']['timeConflicts'], 1)
        self.assertEqual(report['stats']['noRecentData'], 0)
        self.assertEqual(report['problems'][0]['field'], '发布时间')
        self.assertIn('18:00:00', list(rows_for(report))[-1][-1])

    def raw(self, stamp, relation, policy=DATE_POLICY):
        projects = [dict(id=str(i), project='品牌' + str(n), sourceRows=[i+2], status='partial',
                         scan=dict(coverageComplete=True, candidateIds=['c'] if i == 1 else []))
                    for i, n in enumerate([1, 10])]
        window = {'from': '2025-05-07T18:00:00+08:00', 'to': END}
        scope = dict(expectedProjectIds=['0', '1'])
        digest = identity([window, scope, [(p['id'], p['project'], p['sourceRows']) for p in projects]])
        card = dict(title='品牌10荣获金奖', observedAt=OBS, date_raw=stamp, initialDateRelation=relation,
                    datePolicy=policy, url=URL, urlState='ok')
        raw = dict(schemaVersion=3, sourceType='weread_visible_article_search', window=window,
                   scope=scope, scopeDigest=digest, projects=projects, candidates={'c': card},
                   collectionEndedAt=END)
        path = self.folder/'任务.json'
        path.write_text(json.dumps(raw), encoding='utf-8')
        return path

    def test_raw_auto_group_never_treats_10_as_1(self):
        report = build_report(self.raw(DATE, 'inside'), auto_group=True)
        self.assertEqual([len(p['articles']) for p in report['projects']], [0, 1])

    def test_real_observation_distinct_from_estimated_cutoff(self):
        future = '2025-05-14T19:00:00+08:00'
        after_cutoff = '2025-05-14T18:02:00+08:00'
        ended = '2025-05-14T18:03:00+08:00'
        path = self.csv('真实.csv', [[*HEAD, '读取时间'], [BRAND, future, URL, after_cutoff]])
        report = build_report(path, projects=self.projects, ended_at=ended, at=END)
        self.assertEqual(report['stats']['timeConflicts'], 1)
        self.assertEqual(report['stats']['noRecentData'], 0)
        path = self.csv('估计.csv', [HEAD, [BRAND, future, URL]])
        report = build_report(path, projects=self.projects, ended_at=ended, at=END)
        self.assertFalse(report['finishedAsPartial'])
        self.assertEqual(report['stats']['noRecentData'], 1)

    def test_v1_and_v2_check_original_relation_and_current_conflict(self):
        date = '2025-05-14 17:00:00'
        for policy, relation in [('weekly-observed-v1', 'inside'), (DATE_POLICY, 'conflict')]:
            report = build_report(self.raw(date, relation, policy), auto_group=True)
            self.assertEqual(report['projects'][1]['status'], 'partial')
            self.assertEqual(report['stats']['timeConflicts'], 1)
            with self.assertRaisesRegex(ValueError, '判定冲突'):
                build_report(self.raw(date, 'old', policy), auto_group=True)
