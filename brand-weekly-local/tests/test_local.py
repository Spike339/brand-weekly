"""Local fixtures only. Run on request in a disposable directory."""
import contextlib
from datetime import datetime
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from doctor import environment
from package import package
from weekly import main
from weekly_data import article_id, build_report, classify_date, identity

STOP = '2025-05-14 18:00:00'
EXAMPLE = ROOT/'examples/articles.csv'


class LocalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.out = self.tmp/'周讯 示例.xlsx'

    def test_example_never_uses_network(self):
        with patch('socket.socket', side_effect=AssertionError('network')), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(['run',str(EXAMPLE),'--ended-at',STOP,'--output',str(self.out)]),0)
        book = load_workbook(self.out)
        try:
            sheet = book.active
            self.assertEqual(sheet.max_column,2)
            self.assertEqual(sheet.freeze_panes,'A2')
            self.assertEqual(sheet['B3'].hyperlink.target,'https://example.invalid/articles/tea')
            self.assertIn(STOP, sheet.cell(sheet.max_row,2).value)
            self.assertEqual(sum(bool(c.hyperlink) for c in sheet['B']),1)
        finally:
            book.close()

    def test_no_source_column_and_placeholder(self):
        report = build_report(EXAMPLE,projects=ROOT/'examples/projects.csv',ended_at=STOP)
        self.assertEqual([p['status'] for p in report['projects']],
                         ['complete','no_kept_titles','no_recent_data','no_recent_data','invalid_project'])
        self.assertEqual(report['stats']['duplicates'],1)
        self.assertEqual(report['stats']['rejectedAds'],1)

    def test_timestamps_not_invented(self):
        with self.assertRaises(ValueError):
            build_report(EXAMPLE)
        self.assertEqual(build_report(EXAMPLE,ended_at=STOP)['collectionEndedAt'],'2025-05-14T18:00:00+08:00')

    def test_slices(self):
        report = build_report(EXAMPLE,offset=1,limit=1,ended_at=STOP)
        self.assertEqual([p['project'] for p in report['projects']],['示例香梨'])

    def test_bad_or_unknown_data_is_not_empty(self):
        source = self.tmp/'input.csv'
        source.write_text('项目,文章标题,链接,发布时间\n甲,甲新闻,https://example.invalid/articles/a,未知\n'
                          '乙,乙新闻,file:///demo.txt,昨天\n',encoding='utf8')
        report = build_report(source,ended_at=STOP)
        self.assertEqual(report['stats']['incomplete'],2)
        self.assertEqual(report['stats']['invalidLinks'],1)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(['run',str(source),'--ended-at',STOP,'--output',str(self.out)]),2)
            self.assertFalse(self.out.exists())
            partial = self.tmp/'部分结果.xlsx'
            self.assertEqual(main(['run',str(source),'--ended-at',STOP,'--output',str(partial),'--partial']),2)
            self.assertTrue(partial.is_file())

    def test_link_identity(self):
        one='https://mp.weixin.qq.com/s?__biz=fixture&mid=77&idx=1&scene=1'
        self.assertEqual(article_id(one),article_id(one.replace('scene=1','scene=2#rd')))
        self.assertNotEqual(article_id(one),article_id(one.replace('idx=1','idx=2')))
        for invalid in ['https://mp.weixin.qq.com/s?scene=9','https://mp.weixin.qq.com.bad.example/s/1','file:///a','javascript:alert(1)','https://mp.weixin.qq.com/s/demo?access_token=example']:
            self.assertIsNone(article_id(invalid))

    def test_date_boundaries(self):
        window={'from':'2025-05-07T18:00:00+08:00','to':'2025-05-14T18:00:00+08:00'}
        for raw, state in [('2025-05-07T09:59:59Z','old'),('2025-05-07T10:00:00Z','inside'),
                           ('2025-05-14T18:00:01+08:00','future'),('7天前','boundary'),('8天前','old'),
                           (datetime(2025,5,10),'inside')]:
            self.assertEqual(classify_date(raw,window['to'],window),state)

    def test_d_column_personal_path_and_grouping(self):
        source = self.tmp/'项目清单.xlsx'
        book=Workbook()
        book.active.title='Sheet1'
        book.active.append(['编号','地区','类型','项目'])
        for n,name in enumerate(['示例春茶','示例春茶','示例香梨','示例蜂蜜','未确定']):
            book.active.append([n,'—','—',name])
        book.save(source)
        book.close()
        report=build_report(EXAMPLE,projects=source,ended_at=STOP)
        self.assertEqual(len(report['projects']),4)
        self.assertNotIn(str(self.tmp), json.dumps(report,ensure_ascii=False))

    def test_existing_output_preserved(self):
        self.out.write_bytes(b'protected')
        self.assertFalse(environment(self.out)['ready'])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(['run',str(EXAMPLE),'--ended-at',STOP,'--output',str(self.out)]),2)
        self.assertEqual(self.out.read_bytes(),b'protected')

    def test_old_checkpoint_uses_actual_end_no_browsing(self):
        window={'from':'2025-05-07T17:00:00+08:00','to':'2025-05-14T17:00:00+08:00'}
        scope={'expectedProjectIds':['a']}
        p = dict(project='示例春茶',sourceRows=[2],id='a',status='partial',
                 scan=dict(state='complete',coverageComplete=True,candidateIds=['c']))
        data = dict(schemaVersion=3,sourceType='weread_visible_article_search',projects=[p],
                    scope=scope,window=window,scopeDigest=identity([window,scope,[('a','示例春茶',[2])]]),
                    candidates={'c':dict(title='示例春茶新闻',date_raw='昨天',urlState='ok',
                               url='https://example.invalid/articles/tea')},
                    timing=dict(workers=[dict(stage='scan',endedAt='2025-05-14T18:00:00+08:00')]))
        source = self.tmp/'old.json'
        source.write_text(json.dumps(data), encoding='utf8')
        with patch('socket.socket',side_effect=AssertionError('network')):
            result=build_report(source)
        self.assertEqual(result['stats']['articleRows'],1)
        self.assertEqual(result['window'],window)
        self.assertEqual(result['collectionEndedAt'],'2025-05-14T18:00:00+08:00')
        data['projects'][0]['project']='another'
        source.write_text(json.dumps(data),encoding='utf8')
        with self.assertRaises(ValueError):
            build_report(source)

    def test_package_contains_only_inventory(self):
        archive=package(self.tmp)
        with zipfile.ZipFile(archive) as z:
            self.assertIsNone(z.testzip())
            names=set(z.namelist())
            self.assertIn('brand-weekly-local/SKILL.md', names)
            self.assertFalse(any(x in n for n in names for x in ('.venv','login','browser','__pycache__','vendor/','.xlsx')))
        with self.assertRaises(FileExistsError):
            package(self.tmp)
