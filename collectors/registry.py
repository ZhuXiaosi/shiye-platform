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
            "https://rsj.yangzhou.gov.cn/",
            "https://www.yangzhou.gov.cn/xwzx/tzgg/index.html",
            "https://www.yangzhou.gov.cn/",
        ],
        "list_urls": [],
        "max_notices": 40,
        "note": "事业单位招聘公告发布在扬州人社局「人事考试」/「事业单位招聘」栏目。",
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
            # 「事业单位招聘」聚合页：同页挂着招聘公告、取消公告与拟聘用公示的「更多」区块
            "https://rsj.huaian.gov.cn/col/4587_383646/index.html",
        ],
        "max_notices": 40,
        "note": "栏目为聚合页，无翻页链接（更多>> 由 js 驱动），招聘公告与拟聘用公示混在同一页；岗位表多为 xlsx / pdf 附件。",
    },
    "常州": {
        "province": "江苏省",
        "city": "常州",
        "name": "常州市人力资源和社会保障局",
        "entry_urls": [
            "https://rsj.changzhou.gov.cn/",
        ],
        "list_urls": [],
        "max_notices": 40,
        "note": "岗位表以 xlsx 附件为主。",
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
            "https://rsj.suzhou.gov.cn/",
        ],
        "list_urls": [],
        "max_notices": 40,
        "note": "当前网络环境下域名连接可能被阻断，可稍后重试或在可访问网络执行。",
    },
    "泰州": {
        "province": "江苏省",
        "city": "泰州",
        "name": "泰州市人力资源和社会保障局",
        "entry_urls": [
            "https://rsj.taizhou.gov.cn/",
        ],
        "list_urls": [],
        "max_notices": 40,
        "note": "当前网络环境下域名连接可能被阻断，可稍后重试或在可访问网络执行。",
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
