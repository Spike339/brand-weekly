"""Synthetic cases for the shared product rules, timestamps and regrouping."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from weekly_data import build_report, identity
from weekly_dates import DATE_POLICY, classify_date, date_bounds, time_relation
from title_filter import advertisement_reason, rejection

WINDOW = {'from': '2025-05-07T18:00:00+08:00', 'to': '2025-05-14T18:00:00+08:00'}
OBSERVED = '2025-05-14T18:01:12+08:00'
END = '2025-05-14T18:01:30+08:00'


class BrandRules(unittest.TestCase):
    def test_product_signals_in_combination(self):
        for title in ['示例春茶 2022年单盒装 500克/盒/茶号2013礼盒装',
                      '示例春茶 罐装２００Ｇ 一级陈年散茶',
                      '示例香米 5kg 袋装 货号 A-90',
                      '示例果汁 净含量 250mL 瓶装']:
            with self.subTest(title=title):
                self.assertIn('商品规格', advertisement_reason(title))

    def test_news_and_isolated_units(self):
        for title in ['示例春茶抽检通报 罐装200g一级陈年散茶',
                      '示例春茶 500克/盒 茶号2013 礼盒装获奖',
                      '示例香米 5公斤袋装 货号 A12 价格行情',
                      '示例春茶礼盒装', '示例春茶500克', '示例春茶每盒500克',
                      '示例春茶线上下单量同比增长30%']:
            with self.subTest(title=title):
                self.assertIsNone(advertisement_reason(title))
        self.assertIsNotNone(advertisement_reason('示例春茶500克礼盒装获奖，立即下单'))
        self.assertEqual(rejection('示例春茶','示例春季礼盒装 500克 货号A12')[0], 'title_mismatch')

    def test_first_observation_is_after_the_cutoff(self):
        for text, expected in [('1天前', 'inside'), ('1小时前', 'inside'), ('7天前', 'boundary'),
                               ('8天前', 'old'), ('1个月前', 'old'), ('刚刚', 'boundary'),
                               ('2025-05-07 18:00:00', 'inside'), ('2025-05-07', 'boundary'),
                               ('2025-05-07 00:00:00', 'old'), ('2025-05-14T10:00:01Z', 'future'),
                               ('未知', 'unknown')]:
            with self.subTest(text=text):
                self.assertEqual(time_relation(date_bounds(text, OBSERVED), WINDOW), expected)
                self.assertEqual(classify_date(text, OBSERVED, WINDOW), expected)

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def checkpoint(self, **overrides):
        candidate = dict(id='c', title='示例春茶产业大会', observedAt=OBSERVED, date_raw='1小时前',
                         datePolicy=DATE_POLICY, initialDateRelation='inside', urlState='ok',
                         url='https://example.invalid/articles/story')
        candidate.update(overrides)
        projects = [dict(id=key, status='partial', project=name, sourceRows=[number],
                         scan=dict(state='complete', coverageComplete=True, candidateIds=ids))
                    for number,(key,name,ids) in enumerate([('a','示例香梨',['c']),('b','示例春茶',[])], 2)]
        scope = dict(expectedProjectIds=['a','b'])
        digest = identity([WINDOW,scope,[(p['id'],p['project'],p['sourceRows']) for p in projects]])
        raw = dict(schemaVersion=3, sourceType='weread_visible_article_search', scope=scope,
                   scopeDigest=digest, window=WINDOW, projects=projects, candidates={'c':candidate},
                   timing=dict(workers=[dict(stage='scan',endedAt=END)]))
        path = self.folder/'run.json'
        path.write_text(json.dumps(raw),encoding='utf-8')
        return path

    def test_reassign_without_losing_source_status(self):
        report = build_report(self.checkpoint(), auto_group=True)
        self.assertEqual(report['collectionEndedAt'],END)
        self.assertEqual(report['projects'][0]['status'],'no_kept_titles')
        self.assertEqual(report['projects'][1]['articles'][0]['title'],'示例春茶产业大会')
        self.assertEqual(report['stats']['boundaryKept'],0)

    def test_missing_or_inconsistent_observation_stops_regrouping(self):
        for fields in [dict(observedAt=None),dict(observedAt='2025-05-14T18:10:00+08:00'),
                       dict(initialDateRelation='old')]:
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                build_report(self.checkpoint(**fields), auto_group=True)

    def test_captured_stamp_matters_in_csv_and_json(self):
        data = self.folder/'rows.csv'
        with data.open('w', encoding='utf-8', newline='') as f:
            csv.writer(f).writerows([['项目','标题','日期','链接','observedAt'],
                                    ['示例春茶','示例春茶产业大会','刚刚',
                                     'https://example.invalid/articles/story',OBSERVED]])
        table = build_report(data, ended_at=END, at=WINDOW['to'])
        raw = build_report(self.checkpoint(date_raw='刚刚', initialDateRelation='boundary'),auto_group=True)
        self.assertEqual(raw['stats']['boundaryKept'],1)
        self.assertEqual(table['stats']['boundaryKept'],1)
        self.assertEqual(raw['projects'][1]['articles'],table['projects'][0]['articles'])
