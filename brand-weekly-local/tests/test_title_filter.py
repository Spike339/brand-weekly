import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from title_filter import advertisement_reason, load_rules, project_in_title, rejection
from weekly_data import date_bounds, invalid_name, time_relation


class SelectionTests(unittest.TestCase):
    def test_whole_title_key(self):
        self.assertTrue(project_in_title('示例稻米A', '【示 例 · 稻米ａ】丰收'))
        for title in ('示例镇校庆', '南山稻米新品', '水质检测找哪家', '一粒稻米的品牌之路'):
            self.assertEqual(rejection('示例稻米', title)[0], 'title_mismatch')
        self.assertFalse(project_in_title('！', '茶'))

    def test_offers_before_generic_news_vocabulary(self):
        for title in ('样例春茶限时抢购，附检测报告', '样例春茶包邮，行业研究同款', '样例春茶仅售9.9元',
                      '样例春茶厂家直销，附行情分析', '样例春茶价格调查，限时特惠',
                      '样例春茶感恩回馈！99元4小时保洁！5元1盒鲜鸡蛋！',
                      '样例春茶水质检测找哪家 158-0000-0000', '样例春茶直播间点击下单',
                      '样例春茶立即购买','样例春茶开团啦！','样例春茶仅需19.9元','样例春茶诚招代理', '样例春茶附近商铺出租', '样例春茶 领 券 购 买'):
            with self.subTest(title=title):
                self.assertEqual(rejection('样例春茶', title)[0], 'advertisement')

    def test_legitimate_news(self):
        for title in ('监管通报样例春茶虚假抢购广告', '市场监管部门曝光样例春茶虚假促销广告',
                      '样例春茶市场价格行情分析', '样例春茶收购价涨至8元/斤',
                      '样例春茶直播电商助力乡村振兴', '样例春茶产业发展研究报告',
                      '样例春茶交易额同比增长10%', '样例春茶品牌推介会开幕', '样例春茶招聘会顺利举行',
                      '样例春茶团购价格分析', '样例春茶上新活动', '样例春茶行情报告'):
            with self.subTest(title=title):
                self.assertIsNone(advertisement_reason(title))

    def test_config_is_data(self):
        with tempfile.TemporaryDirectory() as d:
            config = Path(d)/'rules.json'
            config.write_text(json.dumps(dict(version=3, directOffers=[''], tradeOffers=[], serviceTerms=[])))
            with self.assertRaises(ValueError):
                load_rules(config)

    def test_invalid_names(self):
        for name in ('未确定', '（未确定）', '( 未确定 )', '待定', '未命名', '  '):
            self.assertTrue(invalid_name(name))

    def test_date_window(self):
        at = '2025-05-14T09:36:20+08:00'
        window = {'from':'2025-05-07T09:36:20+08:00', 'to':at}
        for text, expected in [('7天前','boundary'),('1周前','boundary'),('8天前','old'),
                               ('1个月前','old'),('1年前','old'),('2025-05-15','future'),
                               ('2025-05-07','boundary'),('昨天','inside'),('未知','unknown'),('2025-05-8 09:30','inside'),('11月23日 10:56','old')]:
            self.assertEqual(time_relation(date_bounds(text, at), window), expected, text)
