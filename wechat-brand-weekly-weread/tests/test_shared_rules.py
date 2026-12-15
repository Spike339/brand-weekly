"""Offline contract for a standalone or paired installation. No collector startup."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from title_filter import clean_payload


class SharedRules(unittest.TestCase):
    def test_shared_files_have_not_drifted(self):
        sibling = ROOT.parent/'brand-weekly-local'
        if not sibling.exists():
            self.skipTest('Install the paired local component to compare its sources.')
        for name in ('scripts/title_rules.py', 'scripts/product_specs.py',
                     'scripts/weekly_dates.py', 'config/filter_rules.json'):
            with self.subTest(name=name):
                self.assertEqual((ROOT/name).read_bytes(), (sibling/name).read_bytes())

    def test_list_cleaner_uses_the_shared_decision(self):
        stamp = '2025-05-14T18:00:00+08:00'
        titles = ['品牌10参展', '品牌1抽检通报：盒装500克特级新茶年货礼盒', '品牌1获奖，立即下单']
        rows = [dict(title=title, url=f'https://example.invalid/articles/item-{i}')
                for i, title in enumerate(titles)]
        data = dict(stats={}, collectionEndedAt=stamp,
                    projects=[dict(project='品牌1', status='complete', articles=rows)])
        result, removed = clean_payload(data)
        self.assertEqual(result['collectionEndedAt'], stamp)
        self.assertEqual(result['projects'][0]['articles'], [rows[1]])
        self.assertEqual([e['removalKind'] for e in removed], ['title_mismatch', 'advertisement'])
