"""城市数据源注册表。

每个城市登记：人社局官网入口、栏目列表页（支持 {page} 占位分页）、
公告条数上限、抓取频率。新增城市只需在此追加配置，
采集管线（collectors/pipeline.py）与解析规则无需改动。
"""
from __future__ import annotations

SOURCES: dict[str, dict] = {
    "扬州": {
        "province": "江苏省",
        "city": "扬州",
        "name": "扬州市人力资源和社会保障局",
        "entry_urls": [
            "https://hrss.yangzhou.gov.cn/yzrsks/sydwzp/index.html",
        ],
        "list_urls": [],
        # 栏目页由 CMS 前端渲染（unitbuild.js），HTML 里没有公告；它实际请求的接口如下。
        # 抓这个接口的 data.html 片段即可自动发现新公告，不再依赖人工补 seed。
        "list_api": {
            "url": "https://hrss.yangzhou.gov.cn/api-gateway/jpaas-publish-server/front/page/build/unit",
            "referer": "https://hrss.yangzhou.gov.cn/yzrsks/sydwzp/index.html",
            "params": {
                "parseType": "bulidstatic",
                "webId": "Ni8QPjuyzoxDEO5yqRmIx",
                "tplSetId": "igA3kPBwGz48lulLypdrz",
                "pageType": "column",
                "tagId": "当前栏目list",
                "editType": "null",
                "pageId": "S8ARiJ0iO3YMe7SfTfndb",
            },
            "page_size": 15,
            "max_pages": 3,
        },
        # 接口失效时的兜底：人工登记的公告详情页
        "seed_urls": [
            "https://hrss.yangzhou.gov.cn/ztzl/zlzp/art/2026/art_0d65dbf32bb14986a369835ddb5de750.html",
            "https://hrss.yangzhou.gov.cn/ztzl/zlzp/art/2026/art_a23b16a3e01a493a91a83b39f69eb435.html",
            "https://hrss.yangzhou.gov.cn/ztzl/zlzp/art/2026/art_606a054c02dd4e3fad55a136278b9e17.html",
        ],
        "max_notices": 40,
        "note": "域名是 hrss 不是 rsj（rsj 已无 DNS）；列表页 JS 渲染，改抓 CMS 接口（list_api）+ seed_urls 兜底。",
    },
    "盐城": {
        "province": "江苏省",
        "city": "盐城",
        "name": "盐城市人力资源和社会保障局",
        "entry_urls": [
            "https://jsychrss.yancheng.gov.cn/",
        ],
        "list_urls": [
            # 「通知公告」栏目：招聘公告与拟聘用公示都发在这里，无数字翻页
            "https://jsychrss.yancheng.gov.cn/col/col3431/index.html",
        ],
        "max_notices": 80,
        # 统一公开招聘公告发布时间早，不在栏目首页，单独登记
        "seed_urls": [
            "https://jsychrss.yancheng.gov.cn/art/2026/3/19/art_3431_4411072.html",
        ],
        "note": "统一公开招聘公告挂 xls 岗位表；rsj.yancheng.gov.cn 已不可用（502），正确域名是 jsychrss。",
    },
    "南京": {
        "province": "江苏省",
        "city": "南京",
        "name": "南京市人力资源和社会保障局",
        "entry_urls": [
            "https://rsj.nanjing.gov.cn/",
        ],
        "list_urls": [
            "https://rsj.nanjing.gov.cn/njsrlzyhshbzj/214/228/index_17435.html",
        ],
        # 栏目列表按 index_17435_N.html 翻页（N 从 1 起），首页本身是 index_17435.html
        "page_url_template": "https://rsj.nanjing.gov.cn/njsrlzyhshbzj/214/228/index_17435_{page}.html",
        "max_list_pages": 8,
        "max_notices": 80,
        "note": "公告与拟聘用公示由市人社局统一发布在「公示公告」栏目，岗位表多为 xlsx/xls 附件。",
    },
    "淮安": {
        "province": "江苏省",
        "city": "淮安",
        "name": "淮安市人力资源和社会保障局",
        "entry_urls": [
            "https://rsj.huaian.gov.cn/",
        ],
        "list_urls": [
            # 「事业单位招聘」聚合页：导航 + 最新几条，招聘公告本体不在这里
            "https://rsj.huaian.gov.cn/col/4587_383646/index.html",
            # 「集中招聘」栏目：统一招聘公告（含岗位表 xls）与拟聘公示都在这里
            "https://rsj.huaian.gov.cn/col/4591_344588/index.html",
            # 「通知公告」栏目：医院/技师学院/教育系统的单独招聘公告，各带岗位表
            "https://rsj.huaian.gov.cn/col/4588_227787/index.html",
        ],
        "max_notices": 60,
        "note": "聚合页只是导航；统一招聘公告在 col/4591，岗位表是 xls（328 岗 / 368 人）。",
    },
    "常州": {
        "province": "江苏省",
        "city": "常州",
        "name": "常州市人力资源和社会保障局",
        "entry_urls": [
            "https://rsj.changzhou.gov.cn/",
        ],
        "list_urls": [
            # 「招聘公告公示」栏目：各局/区的下属事业单位招聘公告，岗位表为 xlsx
            "https://rsj.changzhou.gov.cn/class/IQCNPLQO",
        ],
        "max_notices": 40,
        "note": "人事考试网（czks.czrsj.cn）只有报名/成绩入口，公告本体在 rsj 的招聘公告公示栏目。",
    },
    "南通": {
        "province": "江苏省",
        "city": "南通",
        "name": "南通市人力资源和社会保障局",
        "entry_urls": [
            "https://rsj.nantong.gov.cn/",
        ],
        "list_urls": [
            "https://rsj.nantong.gov.cn/ntsrsj/rsks/rsks.html",
        ],
        "max_notices": 40,
        "note": "人事考试服务页只挂最近几条，无翻页；岗位表以 xlsx 附件为主。",
    },
    "苏州": {
        "province": "江苏省",
        "city": "苏州",
        "name": "苏州市人力资源和社会保障局",
        "entry_urls": [
            "https://hrss.suzhou.gov.cn/",
        ],
        "list_urls": [
            "https://hrss.suzhou.gov.cn/jsszhrss/gsgg/list.shtml",
        ],
        # 首页是 list.shtml，第 1 页从 list_2.shtml 开始（list_1 是 404）
        "page_url_template": "https://hrss.suzhou.gov.cn/jsszhrss/gsgg/list_{page}.shtml",
        "page_start": 2,
        "max_list_pages": 8,
        "max_notices": 80,
        "note": "正确域名是 hrss.suzhou.gov.cn（rsj 子域 502）；通知公告栏目按 list_N.shtml 翻页，招聘公告分散在县市。",
    },
    "泰州": {
        "province": "江苏省",
        "city": "泰州",
        "name": "泰州市人力资源和社会保障局",
        "entry_urls": [
            "http://rsj.taizhou.gov.cn/",
        ],
        "list_urls": [],
        # 招聘公告只在专题栏目里，且该栏目由 CMS 接口渲染（接口频繁 SSL EOF/超时），先用种子直采
        "seed_urls": [
            "https://rsj.taizhou.gov.cn/ztzl/tzs2026nszsydwgkzp/gsgg/art/2026/art_36f0500e908f461482753993334e4768.html",
            "https://rsj.taizhou.gov.cn/ztzl/2026ntzssydwgkzpzt/gsgg/art/2026/art_04d687f47ec94325a3419a3684cd0681.html",
        ],
        "max_notices": 40,
        "note": "招聘公告发在专题栏目（ztzl/tzs2026nszsydwgkzp），常规栏目没有；专题列表走 CMS 接口且不稳定，"
                "先用 seed_urls 直采两条统一招聘公告（56 人 / 31 人），岗位表是 xls。",
    },
}


def get_source(city: str) -> dict | None:
    return SOURCES.get(city)


def list_sources() -> list[dict]:
    return [
        {
            "city": s["city"],
            "province": s["province"],
            "name": s["name"],
            "entry_url": s["entry_urls"][0],
            "note": s.get("note", ""),
        }
        for s in SOURCES.values()
    ]
