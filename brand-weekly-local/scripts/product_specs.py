"""Detect catalogue-like titles from several co-occurring product attributes."""
from __future__ import annotations

import re
import unicodedata

_SIZE = re.compile(r'\d+(?:\.\d+)?(?:千克|公斤|毫升|克|斤|升|kg|mg|ml|g|l)(?![a-z])')
_PACK = re.compile(r'(?:礼盒|单盒|盒|罐|袋|箱|瓶|桶|包|听|组合|独立|真空)装|礼盒|'
                   r'[/每](?:盒|罐|袋|箱|瓶|桶|包|听)|[x×*]\d+(?:盒|罐|袋|箱|瓶|桶|包|听)')
_CODE = re.compile(r'(?:茶号|货号|品号|款号|型号|商品编码|sku)[:#-]?[a-z0-9-]*\d')
_DETAIL = re.compile(r'净含量|净重|规格[:：]|(?:特级|[一二三四五六]级|[1-6]级)(?:陈年|散茶|原料|精选|茶叶|大米)|'
                     r'陈年散茶|[/每](?:盒|罐|袋|箱|瓶|桶|包|听)|[x×*]\d+(?:盒|罐|袋|箱|瓶|桶|包|听)')
_NEWS = re.compile(r'监管|抽检|抽查|通报|查处|召回|检测结果|不合格|曝光|立案调查|辟谣|'
                   r'包装标准|国家标准|行业标准|团体标准|标准发布|标准解读|新规|规范实施|'
                   r'价格行情|批发价|收购价|价格监测|市场分析|同比|环比|下单量|'
                   r'(?:销量|销售额|销售量|成交额|交易额|出口额?|出口量|订单量|产值)'
                   r'(?:持续|实现|首次|大幅|再度)?(?:翻倍|翻番|增长|突破|同比|创新高|激增|下降)|'
                   r'获奖|荣获|获评|入选|(?:获|摘得|斩获|夺得|捧回|揽获).{0,10}(?:奖|金牌|银牌|桂冠)|'
                   r'发布会|推介会|展览会|亮相|参展|(?:参加|出席|走进).{0,16}(?:展会|博览会|交易会|茶博会)|'
                   r'产业报告|产业升级|产业发展|基地建设|项目落地|政策发布|'
                   r'(?:地理标志|区域公用品牌|品牌价值).{0,12}(?:认定|榜单|发布|保护|评估|增长|提升)')
_ACTION = re.compile(r'(?:点击|扫码|立即|马上|现在|快来|一键|限时)(?:去|即可)?'
                     r'(?:下单|购买|订购|抢购|秒杀|领券)|添加微信|私信购买|仅售\d')


def has_news_context(text: str) -> bool:
    """Input is NFKC-normalized text without whitespace."""
    return bool(_NEWS.search(text))


def product_offer_reason(title: str) -> str | None:
    text = re.sub(r'\s+', '', unicodedata.normalize('NFKC', title).casefold())
    if not (_SIZE.search(text) and _PACK.search(text)):
        return None
    if _ACTION.search(text):
        return '商品规格标题含明确购买邀请'
    if has_news_context(text):
        return None
    # A single "500克/盒" must not count as both packaging and a separate detail.
    if _CODE.search(text):
        return '商品规格推销：重量或容量、包装和商品编号同时出现'
    for pack in _PACK.finditer(text):
        if _DETAIL.search(text[:pack.start()] + '·' + text[pack.end():]):
            return '商品规格推销：重量或容量、包装和等级、净含量或分装信息同时出现'
    return None
