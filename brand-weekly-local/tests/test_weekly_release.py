"""品牌周讯本地版的补充回归测试。只用虚构数据，不访问网页。

在 brand-weekly-local 根目录使用它自己的 Python 环境执行本文件。
也可以将本文件放在 tests/ 内，由 unittest discover 发现。
若决定收进仓库，请同步检查项目的 .gitignore 文件清单。
"""
from __future__ import annotations

import csv
import datetime as dt
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import Workbook

ROOT = next((p for p in (Path.cwd(), Path(__file__).resolve().parents[1])
             if (p / "scripts/weekly_data.py").is_file() and (p / "SKILL.md").is_file()), None)
if ROOT is None:
    raise SystemExit("请在 brand-weekly-local 项目根目录运行，或将本文件放入该项目的 tests 目录。")

sys.path.insert(0, str(ROOT / "scripts"))
from weekly_data import build_report

END = "2025-05-14 18:00:00"
COLUMNS = ["项目", "文章标题", "发布时间", "链接"]
BRAND = "示例春茶"
URL = "https://example.invalid/articles/tea"
NEWS = "示例春茶品牌推介会开幕"


class WeeklyReleaseCases(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.socket", side_effect=AssertionError("用例不应联网")))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def run_row(self, when, title=NEWS, *, xlsx=False):
        row = [BRAND, title, when, URL]
        if xlsx:
            path = self.folder / "边界日期.xlsx"
            book = Workbook()
            try:
                sheet = book.active
                sheet.title = "Sheet1"
                sheet.append(COLUMNS)
                sheet.append(row)
                sheet["C2"].number_format = ("yyyy-mm-dd hh:mm:ss"
                                             if isinstance(when, dt.datetime) else "yyyy-mm-dd")
                book.save(path)
            finally:
                book.close()
        else:
            path = self.folder / "边界日期.csv"
            with path.open("w", encoding="utf-8", newline="") as f:
                csv.writer(f).writerows([COLUMNS, row])
        return build_report(path, ended_at=END)["projects"][0]

    def test_date_only_agrees_across_formats(self):
        """同一日期落在统计起点当天，CSV 和 Excel 都应按整日与窗口相交处理。"""
        csv_row = self.run_row("2025-05-07")
        xlsx_row = self.run_row(dt.date(2025, 5, 7), xlsx=True)
        self.assertEqual(len(csv_row["articles"]), 1)
        self.assertEqual(xlsx_row["articles"], csv_row["articles"],
                         "Excel 纯日期被当成了精确零点，导致时间边界漏文。")

    def test_explicit_midnight_is_an_instant(self):
        """对照用例，显式写出的零点早于 18 点起始时刻，不应一律当成整日。"""
        row = self.run_row(dt.datetime(2025, 5, 7, 0, 0, 0), xlsx=True)
        self.assertEqual(row["status"], "no_recent_data")

    def assert_no_false_recent_claim(self, title):
        row = self.run_row("", title)
        self.assertNotIn("近7天有记录", row["reason"].replace(" ", ""),
                         "唯一一行日期缺失，不能声称近 7 天有记录。")
        self.assertNotEqual(row["status"], "no_recent_data",
                            "缺少日期也不能推断出近 7 天没有记录。")
        self.assertFalse(row["articles"])

    def test_unknown_date_and_different_title(self):
        """无日期且项目名不匹配时不应肯定地报告时间范围。"""
        self.assert_no_false_recent_claim("另一个品牌的新闻")

    def test_unknown_date_and_ad(self):
        """无日期且为广告时不应肯定地报告时间范围。"""
        self.assert_no_false_recent_claim("示例春茶限时抢购")

    def test_legacy_window_cannot_end_after_collection(self):
        """历史记录的统计截止晚于收集结束，与表格输入采用相同校验。"""
        path = self.folder / "历史列表.json"
        path.write_text(json.dumps({
            "mode": "search_list",
            "collectionEndedAt": "2025-05-13T18:00:00+08:00",
            "window": {"from": "2025-05-07T18:00:00+08:00", "to": "2025-05-14T18:00:00+08:00"},
            "projects": [{"project": BRAND, "status": "complete", "articles": []}],
        }, ensure_ascii=False), encoding="utf-8")
        try:
            result = build_report(path)
        except ValueError:
            return
        self.assertTrue(result["finishedAsPartial"],
                        "统计截止比收集结束晚一天，不能生成标为完整的报告。")

    def test_direct_offer_still_removed(self):
        """对照用例，带有报告字样的购买邀请仍应排除。"""
        row = self.run_row("2025-05-13", "示例春茶限时抢购，附检测报告")
        self.assertEqual(row["status"], "no_kept_titles")

    def test_regulatory_news_survives(self):
        """对照用例，监管新闻应保留。"""
        row = self.run_row("2025-05-13", "监管通报示例春茶虚假抢购广告")
        self.assertEqual(len(row["articles"]), 1)

    def test_order_volume_is_not_an_offer(self):
        """建议的业务口径，下单量增长属于经营数据，标题没有要求读者购买。"""
        row = self.run_row("2025-05-13", "示例春茶订单激增，茶农线上下单量增长30%")
        self.assertEqual(len(row["articles"]), 1, "经营数据新闻被‘下单’一词误删。")


if __name__ == "__main__":
    unittest.main(verbosity=2)
