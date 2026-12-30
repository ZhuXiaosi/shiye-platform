"""检索口径的唯一来源：学历档位、应届口径、招满状态、排序与分面顺序。

`core/query.py` 直接引用这里的常量；`build_static.py` 通过 `get_meta()` 把
`as_dict()` 一起导出到 `data.json`，`web/app.js` 从 `meta.rules` 读取。
这样前后端不会再各写一套枚举——之前「学历档位」「应届口径」「分面顺序」
三处各有一份，改一处忘一处就会导致静态站与服务端结果不一致。
"""
from __future__ import annotations

from core import fill, normalize

# 学历档位（含「不限」），顺序即筛选面板里的展示顺序
EDU_OPTIONS = normalize.EDU_ORDER + ["不限"]
# 学历高低排序：数字越小门槛越低，用于「以我的学历能报哪些」
EDU_RANK = {name: i for i, name in enumerate(["不限"] + normalize.EDU_ORDER)}

# 「我的身份」自查：应届生只能报应届限定/不限应届，社会人员只能报不限/仅社会人员
MY_EDU_OPTIONS = normalize.EDU_ORDER
MY_STATUS_OPTIONS = ["非应届毕业生", "应届毕业生"]
STATUS_ALLOWED = {
    "应届毕业生": ["应届限定", "不限应届"],
    "非应届毕业生": ["不限应届", "仅社会人员"],
}

FRESH_OPTIONS = normalize.FRESH_OPTIONS
MAJOR_OPTIONS = normalize.MAJOR_CATEGORIES + ["其他专业"]
CATEGORY_OPTIONS = normalize.JOB_CATEGORIES
STATUS_OPTIONS = fill.STATUS_ORDER
ORIGIN_OPTIONS = ["live"]

SORT_OPTIONS = [
    {"value": "default", "label": "按招满情况"},
    {"value": "plan_desc", "label": "招聘人数最多"},
    {"value": "fill_asc", "label": "招满率从低到高"},
    {"value": "fill_desc", "label": "招满率从高到低"},
    {"value": "applied_desc", "label": "报名人数最多"},
]
SORT_VALUES = [o["value"] for o in SORT_OPTIONS]

FACET_ORDER = {
    "education": EDU_OPTIONS,
    "fresh": FRESH_OPTIONS,
    "major": MAJOR_OPTIONS,
    "category": CATEGORY_OPTIONS,
    "status": STATUS_OPTIONS,
    "origin": ORIGIN_OPTIONS,
}

# 导出 CSV 的列（表头文案 + 数据字段），前后端共用这一份
CSV_COLUMNS = [
    ("城市", "city"),
    ("年度", "year"),
    ("主管部门", "dept"),
    ("招聘单位", "unit"),
    ("岗位代码", "code"),
    ("岗位名称", "name"),
    ("岗位类别", "category"),
    ("招聘人数", "plan_count"),
    ("拟聘人数", "hired_count"),
    ("缺口", "gap"),
    ("招满状态", "fill_status"),
    ("招满率", "fill_rate"),
    ("学历要求", "education"),
    ("专业要求", "major_req"),
    ("应届要求", "fresh_policy"),
    ("其他条件", "other_req"),
    ("公告链接", "source_url"),
]


def as_dict() -> dict:
    return {
        "edu_options": EDU_OPTIONS,
        "edu_rank": EDU_RANK,
        "my_edu_options": MY_EDU_OPTIONS,
        "my_status_options": MY_STATUS_OPTIONS,
        "status_allowed": STATUS_ALLOWED,
        "fresh_options": FRESH_OPTIONS,
        "major_options": MAJOR_OPTIONS,
        "category_options": CATEGORY_OPTIONS,
        "status_options": STATUS_OPTIONS,
        "origin_options": ORIGIN_OPTIONS,
        "sort_options": SORT_OPTIONS,
        "facets": FACET_ORDER,
        "csv_columns": [{"label": label, "key": key} for label, key in CSV_COLUMNS],
    }
