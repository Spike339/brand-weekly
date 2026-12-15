"""Keep titles containing the project name and remove obvious advertisements offline."""
from __future__ import annotations

import json
from pathlib import Path
import re
import unicodedata

from product_specs import has_news_context, product_offer_reason


RULE_PATH = Path(__file__).resolve().parents[1] / 'config' / 'filter_rules.json'


def load_rules(path=RULE_PATH):
    rules = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if rules.get('version') != 3:
        raise ValueError('Unsupported filter rules version')
    for group in ('directOffers', 'tradeOffers', 'serviceTerms'):
        values = rules.get(group)
        if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
            raise ValueError(f'Invalid filter_rules.json group: {group}')
        rules[group] = tuple(''.join(unicodedata.normalize('NFKC', v).split()) for v in values)
    return rules


RULES = load_rules()


def title_key(value: str) -> str:
    return ''.join(c for c in unicodedata.normalize('NFKC', value).casefold() if c.isalnum())


def invalid_name(name):
    text = unicodedata.normalize('NFKC', str(name if name is not None else ''))
    return not title_key(text) or re.sub(r'[\s()]', '', text) in ('未确定', '待定', '未命名')


class TitleIndex:
    """Normalize once per card, remembering positions inside ASCII codes/words."""
    def __init__(self, title: str):
        characters = []
        self.interior = set()
        previous_ascii = False
        for char in unicodedata.normalize('NFKC', title).casefold():
            ascii_word = char.isascii() and char.isalnum()
            if ascii_word and previous_ascii:
                self.interior.add(len(characters))
            if char.isalnum():
                characters.append(char)
            previous_ascii = ascii_word
        self.key = ''.join(characters)

    def contains(self, key: str) -> bool:
        """Accept any complete occurrence, including one after a longer code."""
        if not key:
            return False
        pos = self.key.find(key)
        while pos != -1:
            if pos not in self.interior and pos + len(key) not in self.interior:
                return True
            pos = self.key.find(key, pos + 1)
        return False


def project_in_title(project: str, title: str) -> bool:
    return TitleIndex(title).contains(title_key(project))


# Mask only the reporting phrase. A separate sales call elsewhere still counts.
_REPORT_PHRASES = re.compile(
    r'(?:下单|抢购|拼团|领券)(?:总?量|率|总?人数|总?金额|总?额|总?笔数|总?次数|用户数?|数据|转化率)|'
    r'(?:领取|使用|核销|发放)?(?:优惠券|券包|消费券)(?:领取|发放|使用|核销|申领)?'
    r'(?:总?量|人数|金额|数量|张数|笔数|率|数据|政策|补贴|效果|同比|环比)|'
    r'(?:不再|取消|不|非|停止|暂停|暂不|未)包邮|包邮(?:政策|范围|门槛)(?:变化|调整|公告|解读)'
)
_CALL = re.compile(
    r'(?:点击|扫码|马上|立即|现在|限时|赶快|速来|快来|一键)(?:进入|去|即可)?'
    r'(?:购买|下单|订购|抢购|秒杀|拼团|领券|领取优惠券|领优惠券)|私信购买|添加微信|'
    r'(?:扫码|点击|立即)(?:预订|选购|进群)|(?:下单|购买)(?:立减|链接|送礼|即送)|'
    r'(?:优惠券|券包).{0,5}(?:限时领|立即领|点击领|免费领|快领|速领|抢完即止)'
)


def advertisement_reason(title: str) -> str | None:
    text = re.sub(r'\s+', '', unicodedata.normalize('NFKC', title))
    invitation = _CALL.search(text)
    if invitation:
        return '标题含直接购买或领券邀请：' + invitation[0]
    # Classify the original text before masking sales metrics such as 下单量.
    reporting = has_news_context(text)
    # Retain reporting on deceptive practices, without exempting unrelated offers.
    news = re.search(r'查处|处罚|曝光|辟谣|警惕|通报|监管部门.{0,12}(?:发布|提醒|约谈)|警方提醒|'
                     r'(?:引发|展开|介入|开展|专项|记者)调查|乱象调查|立案调查', text)
    abuse = re.search(r'虚假|欺诈|诈骗|骗局|陷阱|违法|乱象|假冒|违规|谣言|骗术|造假|误导|广告', text)
    if news and abuse:
        text = re.sub(r'抢购|下单|拼团|领券|清仓|甩卖|包邮|秒杀|领取优惠券|优惠券领取', '·', text)
    text = _REPORT_PHRASES.sub('·', text)

    if (re.search(r'(?<!\d)(?:1[3-9]\d[-.]*\d{4}[-.]*\d{4}|\d{3,4}-\d{7,8})(?!\d)', text)
            and any(term in text for term in RULES['serviceTerms'])):
        return '标题以联系电话招徕检测、供货或其他服务'
    for term in RULES['directOffers'] + RULES['tradeOffers']:
        if term in text:
            return '标题明确招徕消费或供货：' + term

    # Keep independent offers actionable even when the title also mentions a prize.
    if re.search(r'(?:低至|仅需|现价|内购价|实付|直降)[¥￥]?\d+(?:\.\d+)?(?:元|折)|\d+(?:\.\d+)?元起(?:购|[!！])|\d+(?:\.\d+)?折起', text):
        return '标题明确提供低价、折扣或起购价'
    hard_offer = re.search(
        r'买[一二三四五六七八九十\d]+送[一二三四五六七八九十\d]+|限时.{0,8}(?:优惠|折扣|福利)|'
        r'(?:折扣|优惠|福利).{0,8}(?:抢|领|购)|(?:[一二三四五六七八九十\d.]+折券)', text)
    if hard_offer:
        return '标题明确招徕消费：'+hard_offer[0]

    # News protection must cover both the SKU rules and the generic tea gift rule.
    if reporting or (news and abuse):
        return None
    spec = product_offer_reason(text)
    if spec:
        return spec

    if (re.search(r'^(?:新品上市|好物推荐)[|丨｜:：]|到店上新|产地价尝鲜|公司哪家好|钜惠|一口封神|一口沦陷',text)
        or re.search(r'礼盒.{0,40}(?:惊艳|给力|用心与诚意|好看又好吃)',text)
        or re.search(r'正宗.{0,12}(?:就选|选.{0,8}®)',text)
        or re.search(r'^(?:好果|好物)[|丨｜].{0,30}(?:来啦|尝鲜)',text)
        or re.search(r'(?:卖场|超市).{0,35}免费尝',text)
        or (re.search(r'\d+(?:g|克)',text) and re.search(r'新茶|茶叶',text)
            and re.search(r'浓香型|特级',text) and re.search(r'年货|送礼',text))):
        return '标题为商品推介、门店促销或商业服务招徕'

    if re.search(r'(?:双1[12]|双十[一二]|618|年货节).{0,18}(?:福利|优惠|狂欢|特卖)|(?:会员|店庆|周年庆).{0,10}(?:福利|盛惠|低至)|团购.{0,8}(?:结束|最后)|正宗.{0,18}热卖', text):
        return '标题为购物节、会员或团购促销'

    priced_unit = re.search(r'\d+(?:\.\d+)?元(?:[/／每]|一)?(?:\d+(?:\.\d+)?)?(?:小时|盒|斤|件|箱|袋|份|只|包|公斤|瓶|张|套)', text)
    market = re.search(r'收购价|批发价|交易均价|市场价|价格行情|行情分析|价格监测|同比|环比|涨至|跌至', text)
    if priced_unit and not market:
        return '标题直接标价销售商品或服务：'+priced_unit[0]
    if re.search(r'\d+(?:\.\d+)?元.{0,24}(?:纯玩|[一二三四五六七八九十\d]+日游|跟团游)',text):
        return '标题为带价格的旅游产品招徕'

    if re.search(r'(?:店庆|周年庆|超市|门店).{0,20}(?:回馈|低价|优惠|福利|狂欢)|(?:团购|开团).{0,14}(?:开启|正式|专场|优惠|来啦)|(?:团购|开团)(?:!|！|$)',text):
        return '标题为回馈促销或团购招徕'
    if re.search(r'(?:本周|今日|每日)(?:好茶|好物|单品)推荐', text):
        return '标题为直接商品推销或供货招徕'
    if re.fullmatch(r'(?:新品|好物|新茶)(?:上新|开售|到店)[!！。~～]*',text):
        return '标题仅为商品上新招徕'

    # Direct job/property offers are advertisements too; retain recruitment-market
    # reporting and brand-event calls such as a trade-fair exhibitor invitation.
    if re.search(r'招聘|直招|招工|求职|找工作|优质岗位推荐|职位汇总',text) and not re.search(r'招聘会.{0,12}(?:举办|举行|启动|落幕|收官)|人才.{0,10}(?:战略|政策|发展)|就业.{0,10}(?:服务|政策|发展)',text):
        return '标题为招聘或求职广告'
    if re.search(r'(?:房屋|商铺|门面|仓库).{0,8}(?:出租|出售|转租)|(?:租房|售房|二手房|房产).{0,8}(?:信息|汇总|推荐)',text):
        return '标题为房产供求广告'
    return None


def rejection(project, title):
    """A decision belongs to a project/card pair, never to a shared URL alone."""
    if not project_in_title(project, title):
        return 'title_mismatch', '标题未包含对应项目名'
    reason = advertisement_reason(title)
    if reason:
        return 'advertisement', reason
    return None
