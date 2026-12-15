"""RC3 离线复核提供的 12 项回归用例。仅使用临时虚构数据。"""
import csv
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from weekly_data import build_report
from title_filter import advertisement_reason

END = "2025-05-14 18:00:00"
DATE = "2025-05-12"
OLD = "2025-01-01"
TEA, PEAR = "示例春茶", "示例香梨"
NEWS = TEA + "参加产业大会"
URL = "https://example.invalid/articles/demo"
HEAD = ["标题", "日期", "链接"]


class Fixtures(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.socket", side_effect=AssertionError("本用例不应联网")))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.projects = self.make("清单.csv", [["项目"], [TEA], [PEAR]])

    def make(self, name, rows):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows(rows)
        return path

    def grouped(self, rows):
        source = self.make("文章.csv", [HEAD, *rows])
        return build_report(source, projects=self.projects, ended_at=END, details=True)


class InputChecks(Fixtures):
    def test_old_blank_title_cannot_block_this_week(self):
        """过期空标题不应妨碍本周已确认的内容导出。"""
        report = self.grouped([[NEWS, DATE, URL], ["", OLD, URL + "-old"]])
        self.assertEqual(report["stats"]["articleRows"], 1)
        self.assertFalse(report["finishedAsPartial"], report["problems"])

    def test_in_window_blank_title_keeps_warning(self):
        """对照。本周空标题会影响归类，需继续提示。"""
        report = self.grouped([[NEWS, DATE, URL], ["", DATE, URL + "-missing"]])
        self.assertTrue(report["finishedAsPartial"])
        self.assertEqual(report["stats"]["unassignable"], 1)

    def test_old_assigned_row_is_filtered(self):
        """对照。已有归属的过期空标题会被正确排除。"""
        path = self.make("已有归属.csv", [["项目", *HEAD], [TEA, NEWS, DATE, URL],
                                            [PEAR, "", OLD, URL + "-old"]])
        report = build_report(path, projects=self.projects, ended_at=END)
        self.assertEqual(report["stats"]["articleRows"], 1)
        self.assertFalse(report["finishedAsPartial"])

    def test_separate_sources_with_same_basename(self):
        """同名文件的同一行发生同类错误，两处均需可定位，避免写出绝对路径。"""
        first = self.make("甲/文章.csv", [HEAD, [NEWS, "", URL]])
        second = self.make("乙/文章.csv", [HEAD, [PEAR + "行业大会", "", URL + "-2"]])
        report = build_report([first, second], projects=self.projects, ended_at=END)
        self.assertEqual(report["stats"]["uncertainDates"], 2)
        sources = [p["source"] for p in report["problems"]]
        self.assertEqual(len(set(sources)), 2, sources)
        self.assertTrue(all(str(self.root) not in s for s in sources))

    def test_no_valid_project_should_request_correction(self):
        """单独交文章表且全无项目名称时，拒绝或标记待修正。"""
        path = self.make("空归属.csv", [["项目", *HEAD], ["", NEWS, DATE, URL]])
        try:
            report = build_report(path, ended_at=END)
        except ValueError:
            return
        self.assertTrue(report["finishedAsPartial"], "有效项目为 0/0，仍可生成完整周讯。")

    def test_observation_cannot_precede_exact_publication(self):
        """同一时区的精确发布时间比首次读取晚七小时，应提示核查。"""
        path = self.make("时间.csv", [[*HEAD, "读取时间"],
                         [NEWS, "2025-05-14 17:00:00", URL, "2025-05-14 10:00:00"]])
        try:
            report = build_report(path, projects=self.projects, ended_at=END)
        except ValueError:
            return
        self.assertTrue(report["problems"] or report["finishedAsPartial"], "时间顺序矛盾未提示。")


class EditorialChecks(Fixtures):
    def test_keep_exhibition_story(self):
        """标题有完整规格，同时明确报道参展。"""
        text = "示例春茶 500克礼盒装 茶号2013 参加展会"
        self.assertIsNone(advertisement_reason(text))

    def test_keep_award_synonym(self):
        """“摘得金奖”和“获奖”表达相同。"""
        self.assertIsNone(advertisement_reason("示例春茶 500克礼盒装 茶号2013 摘得金奖"))

    def test_keep_inspection_notice(self):
        """抽检通报应受保护，即使标题也包含年货礼盒和等级描述。"""
        self.assertIsNone(advertisement_reason("示例春茶抽检通报：盒装500克特级新茶年货礼盒"))

    def test_extra_buy_call_still_filtered(self):
        """对照。独立的购买邀请仍应排除。"""
        self.assertIsNotNone(advertisement_reason("示例春茶 500克礼盒装 茶号2013 参加展会，立即下单"))

    def test_numbered_brand_does_not_swallow_neighbor(self):
        """当数字编号有边界时，品牌10不应自动归到品牌1。"""
        self.projects = self.make("编号.csv", [["项目"], ["样本品牌1"], ["样本品牌10"]])
        report = self.grouped([["样本品牌10亮相", DATE, URL]])
        self.assertEqual([len(g["articles"]) for g in report["projects"]], [0, 1])

    def test_explicit_both_numbered_brands(self):
        """对照。两者确实都出现时仍需归到两组。"""
        self.projects = self.make("编号.csv", [["项目"], ["样本品牌1"], ["样本品牌10"]])
        report = self.grouped([["样本品牌1与样本品牌10共同参展", DATE, URL]])
        self.assertEqual([len(g["articles"]) for g in report["projects"]], [1, 1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
