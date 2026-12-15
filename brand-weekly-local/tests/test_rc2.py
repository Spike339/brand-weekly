"""Additional offline cases for the candidate. All projects and links are fictional."""
import contextlib
import csv
import datetime as dt
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from weekly import main
from weekly_data import build_report
from weekly_export import rows_for
from title_filter import advertisement_reason

END = '2025-05-14 18:00:00'
DATE = '2025-05-12'
URL = 'https://example.invalid/articles/expo'
TEA = '示例春茶'
PEAR = '示例香梨'
TITLE = '示例春茶与示例香梨亮相农博会'
FIELDS = ['项目', '文章标题', '发布时间', '链接']


class CandidateCases(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket', side_effect=AssertionError('unexpected network access')))
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='品牌 周讯 ')))
        self.projects = self.csv('清单.csv', [['项目名称'], [TEA], [PEAR], [TEA]])
        self.output = self.base / '周讯.xlsx'
        self.details = self.base / '筛选明细.xlsx'

    def csv(self, name, rows):
        path = self.base / name
        with path.open('w', encoding='utf-8-sig', newline='') as stream:
            csv.writer(stream).writerows(rows)
        return path

    def invoke(self, path, *options):
        capture = io.StringIO()
        with contextlib.redirect_stdout(capture):
            code = main(['run', str(path), '--ended-at', END, '--output', str(self.output), *options])
        return code, json.loads(capture.getvalue())

    def test_multi_match_cross_file_dedup_and_unmatched(self):
        first = self.csv('新一.csv', [['标题','发布日期','原文链接'], [TITLE, DATE, URL],
                                     ['只提到春茶或香梨', DATE, URL + '-a']])
        other = self.csv('新二.csv', [['Title','published_at','URL'], [TITLE, DATE, URL+'?from=b'],
                                    ['示例春茶立即下单', DATE, URL+'-ad']])
        report = build_report([first,other], ended_at=END, projects=self.projects, details=True)
        self.assertEqual([p['project'] for p in report['projects']], [TEA, PEAR])
        self.assertEqual([p['articles'] for p in report['projects']], [[dict(title=TITLE,url=URL)]]*2)
        for key, value in dict(uniqueArticles=1, articleRows=2, unmatched=1, rejectedAds=1, duplicates=2).items():
            self.assertEqual(report['stats'][key], value)
        self.assertFalse(report['finishedAsPartial'])

    def test_preserve_assigned_and_fill_blank_or_regroup(self):
        source = self.csv('a.csv', [FIELDS, [PEAR,TITLE,DATE,URL], ['',TEA+'新品展',DATE,URL+'-b']])
        original = build_report(source, projects=self.projects, ended_at=END)
        forced = build_report(source, projects=self.projects, ended_at=END, auto_group=True)
        self.assertEqual([len(g['articles']) for g in original['projects']], [1,1])
        self.assertEqual([len(g['articles']) for g in forced['projects']], [2,1])
        with self.assertRaisesRegex(ValueError, 'projects'):
            build_report(source, auto_group=True, ended_at=END)

    def test_alias_ambiguity_and_manual_mapping(self):
        source = self.csv('a.csv', [['title','标题','登记日','网址'], ['忽略', TITLE, DATE, URL]])
        with self.assertRaisesRegex(ValueError, 'title-column'):
            build_report(source, projects=self.projects, ended_at=END)
        report = build_report(source, projects=self.projects, ended_at=END,
                              title_column='标题', date_column='登记日')
        self.assertEqual(report['stats']['articleRows'], 2)

    def test_no_project_source(self):
        source = self.csv('a.csv', [FIELDS[1:], [TITLE,DATE,URL]])
        with self.assertRaisesRegex(ValueError,'projects'):
            build_report(source, ended_at=END)

    def test_embedded_link_and_hidden_time(self):
        path = self.base / '含链接.xlsx'
        book = Workbook()
        sheet = book.active
        sheet.title = '文章'
        sheet.append(['标题','发布日期'])
        sheet.append([TITLE,dt.datetime(2025,5,7,10,0)])
        sheet.append([TITLE,dt.datetime(2025,5,7,18,0)])
        for i in [2,3]:
            sheet[f'A{i}'].hyperlink = URL + str(i)
            sheet[f'B{i}'].number_format = 'yyyy"年"mm"月"dd"日"'
        book.save(path)
        book.close()
        report = build_report(path, sheet='文章', projects=self.projects, ended_at=END)
        self.assertEqual(report['projects'][0]['articles'], [dict(title=TITLE,url=URL+'3')])

    def test_embedded_link_validated(self):
        path = self.base / '含链接.xlsx'
        book = Workbook()
        sheet = book.active
        sheet.title = 'Sheet1'
        sheet.append(FIELDS)
        for i, (display, target) in enumerate([('阅读原文', URL), ('点此', 'file:///private'),
                                               (URL, URL+'-different')], 2):
            sheet.append([TEA,TITLE,DATE,display])
            sheet[f'D{i}'].hyperlink = target
        book.save(path)
        book.close()
        report = build_report(path, ended_at=END)
        self.assertEqual(report['stats']['invalidLinks'], 2)
        self.assertEqual(report['projects'][0]['articles'], [dict(title=TITLE,url=URL)])
        self.assertIn('第3行', report['problems'][0]['source'])

    def test_default_all_and_scope_footer(self):
        path = self.csv('a.csv', [FIELDS]+[[f'品牌{i}', f'品牌{i}参展', DATE, URL] for i in range(6)])
        code, result = self.invoke(path)
        self.assertEqual(code, 0)
        self.assertEqual(result['stats']['processedProjects'], 6)
        self.assertIn('6/6', result['scope'])
        report = build_report(path, ended_at=END, offset=1, limit=3)
        self.assertEqual(report['stats']['remainingProjects'], 3)
        rows = list(rows_for(report))
        self.assertTrue(any('3/6' in b and '第 2 至 4' in b for _,_,b in rows))
        self.assertIn(END, rows[-1][2])

    def test_later_batch_is_not_unmatched(self):
        source = self.csv('a.csv', [FIELDS[1:], [PEAR+'参展',DATE,URL]])
        report = build_report(source, projects=self.projects, ended_at=END, limit=1, details=True)
        self.assertEqual(report['stats']['unmatched'], 0)
        self.assertEqual(report['stats']['articleRows'], 0)
        self.assertEqual(report['stats']['remainingProjects'], 1)

    def test_bad_dates_do_not_hide_valid_records(self):
        source = self.csv('a.csv', [FIELDS,[TEA,TITLE,DATE,URL],[TEA,'限时广告','',URL],
                                    [PEAR,TITLE,'2025-02-30T11:00:00Z',URL]])
        report = build_report(source, ended_at=END)
        self.assertEqual(report['stats']['uncertainDates'], 2)
        self.assertEqual(report['stats']['articleRows'], 1)
        self.assertEqual(report['projects'][0]['status'], 'partial')
        self.assertIn('1 条', report['projects'][0]['reason'])
        self.assertIn('第4行', report['problems'][1]['source'])
        self.assertNotIn(URL, json.dumps(report['problems'],ensure_ascii=False))

    def test_details_without_incomplete_main_report(self):
        source = self.csv('a.csv', [FIELDS[1:],['',DATE,URL],[TEA+'新闻',DATE,'无效地址']])
        code, result = self.invoke(source, '--projects', str(self.projects), '--details', str(self.details))
        self.assertEqual(code, 2)
        self.assertFalse(self.output.exists())
        self.assertTrue(self.details.exists())
        self.assertEqual([p['field'] for p in result['problems']], ['文章标题','链接'])
        self.assertEqual(result['stats']['unassignable'], 1)

    def test_unmatched_sheet_and_literal_text(self):
        source = self.csv('a.csv', [FIELDS[1:], ['=1+2',DATE,URL], ['='+TITLE,DATE,URL]])
        code, _ = self.invoke(source, '--projects', str(self.projects), '--details', str(self.details))
        self.assertEqual(code, 0)
        with contextlib.closing(load_workbook(self.details)) as book:
            self.assertEqual(book.sheetnames, ['筛选明细','未匹配'])
            self.assertEqual(book['未匹配']['C2'].value, '=1+2')
            self.assertEqual(book['未匹配']['C2'].data_type, 's')
            self.assertFalse(any(c.hyperlink for row in book.active for c in row))
        with contextlib.closing(load_workbook(self.output)) as book:
            self.assertEqual(book.sheetnames, ['品牌周讯'])
            self.assertEqual(book.active.max_column,2)
            self.assertEqual(book.active['A3'].data_type, 's')
            self.assertEqual(book.active['B3'].hyperlink.target, URL)

    def test_output_collision(self):
        with self.assertRaises(ValueError):
            self.invoke(ROOT/'examples/articles.csv', '--details',str(self.output))
        self.assertFalse(self.output.exists())
        self.details.write_bytes(b'preserve')
        with self.assertRaises(ValueError):
            self.invoke(ROOT/'examples/articles.csv', '--details',str(self.details))
        self.assertEqual(self.details.read_bytes(),b'preserve')
        self.assertFalse(self.output.exists())

    def test_time_window_fields(self):
        source = self.csv('a.csv',[FIELDS,[TEA,TITLE,DATE,URL]])
        report = build_report(source, ended_at=END, since='2025-05-13 00:00:00')
        self.assertIn('统计期内', report['projects'][0]['reason'])
        for opts in [dict(since=END),dict(at='2025-05-15 00:00:00'),dict(since='2025-05-07')]:
            with self.assertRaises(ValueError):
                build_report(source,ended_at=END,**opts)

    def test_disclosure_on_boundary_dates(self):
        source = self.csv('a.csv',[FIELDS,[TEA,TITLE,'2025-05-07',URL]])
        report = build_report(source, ended_at=END)
        self.assertEqual(report['stats']['boundaryKept'], 1)
        self.assertIn('边界日期', [a for _,a,_ in rows_for(report)])

    def test_news_context_does_not_exempt_a_second_offer(self):
        for phrase in ['线上下单量增长30%', '优惠券领取人数同比翻倍', '纳入消费券补贴，领取优惠券人数同比翻倍',
                       '春节物流不包邮公告', '清仓甩卖乱象引发调查', '团购价格分析', '优惠券政策解读']:
            with self.subTest(phrase=phrase):
                self.assertIsNone(advertisement_reason(TEA+phrase))
                self.assertIsNotNone(advertisement_reason(TEA+phrase+'，立即下单'))
        for phrase in ['下单量创新高，扫码抢购','限时抢购，附检测报告','点击购买','9.9元包邮']:
            self.assertIsNotNone(advertisement_reason(TEA+phrase))

    def test_formula_rejected_with_location(self):
        source = self.base/'公式.xlsx'
        book = Workbook()
        sheet = book.active
        sheet.title = 'Sheet1'
        sheet.append(FIELDS)
        sheet.append([TEA,TITLE,DATE,'=1+1'])
        book.save(source)
        book.close()
        with self.assertRaisesRegex(ValueError, '公式.xlsx.*D2'):
            build_report(source, ended_at=END)

    def test_blank_auto_title_does_not_prove_no_results(self):
        source = self.csv('a.csv', [FIELDS[1:],['',DATE,URL]])
        report = build_report(source, projects=self.projects, ended_at=END)
        self.assertEqual(report['stats']['noRecentData'],0)
        self.assertTrue(report['finishedAsPartial'])
        self.assertTrue(all(g['status']=='partial' for g in report['projects']))

    def test_table_end_must_not_precede_anchor(self):
        with self.assertRaisesRegex(ValueError,'统计截止时间'):
            build_report(ROOT/'examples/articles.csv', ended_at=END, at='2025-05-15 12:00:00')
