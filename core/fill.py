"""招满情况计算引擎。

公式（核心规则）：
    缺口 = 招聘人数 - 实际拟聘人数
    招满率 = 实际拟聘人数 / 招聘人数
    已招满   : 拟聘人数 >= 招聘人数
    部分招满 : 0 < 拟聘人数 < 招聘人数
    未招满   : 该单位已发布拟聘用公示，但该岗位拟聘人数为 0（岗位取消/无人录用）
    待公示   : 该单位当年尚未发布拟聘用公示，无法判定

「该单位是否已公示」由 `core/query._classify` 判定：存在该单位的拟聘记录，
或拟聘用公示标题里出现该单位名，才算已公示；否则一律「待公示」。

拟聘数据来自各市人社局发布的《拟聘用人员名单公示》，按「单位 + 岗位代码」匹配，
岗位代码缺失时退化为「单位 + 岗位名称」匹配。
"""
from __future__ import annotations

import re
from collections import defaultdict

STATUS_ORDER = ["已招满", "部分招满", "未招满", "待公示"]


def unit_key(name: str) -> str:
    s = (name or "").strip()
    s = re.sub(r"[\s　]+", "", s)
    s = s.replace("（", "(").replace("）", ")")
    s = re.sub(r"\(.*?\)", "", s)          # 去掉括号内别名
    return s


def _norm_code(code: str) -> str:
    return re.sub(r"[\s\-_]", "", (code or "")).upper()


def build_hire_index(hires: list[dict]) -> dict:
    by_code: dict[tuple[str, str], list[dict]] = defaultdict(list)
    by_name: dict[tuple[str, str], list[dict]] = defaultdict(list)
    by_unit: dict[str, list[dict]] = defaultdict(list)
    for h in hires:
        uk = unit_key(h.get("unit"))
        code = _norm_code(h.get("position_code"))
        pname = (h.get("position_name") or "").strip()
        if code:
            by_code[(uk, code)].append(h)
        if pname:
            by_name[(uk, pname)].append(h)
        by_unit[uk].append(h)
    return {"by_code": by_code, "by_name": by_name, "by_unit": by_unit,
            "units": set(by_unit.keys())}


def match_hires(position: dict, index: dict) -> list[dict]:
    uk = unit_key(position.get("unit"))
    code = _norm_code(position.get("code"))
    pname = (position.get("name") or "").strip()

    if code:
        hits = index["by_code"].get((uk, code))
        if hits:
            return hits
        # 单位名带后缀时的兜底：同代码、单位名互相包含
        for (huk, hcode), rows in index["by_code"].items():
            if hcode == code and uk and (uk in huk or huk in uk):
                return rows
    if pname:
        hits = index["by_name"].get((uk, pname))
        if hits:
            return hits
        for (huk, hname), rows in index["by_name"].items():
            if hname == pname and uk and (uk in huk or huk in uk):
                return rows
    return []


def apply_fill(position: dict, index: dict, unit_has_notice: bool,
               app_map: dict) -> dict:
    plan = int(position.get("plan_count") or 0)
    hits = match_hires(position, index)
    hired = len(hits)

    if plan <= 0:
        plan = max(hired, 1)

    if hired >= plan:
        status = "已招满"
    elif hired > 0:
        status = "部分招满"
    elif unit_has_notice:
        status = "未招满"
    else:
        status = "待公示"

    fill_rate = round(hired / plan, 4) if plan else 0.0
    gap = max(plan - hired, 0)

    key_code = _norm_code(position.get("code"))
    app = app_map.get((unit_key(position.get("unit")), key_code)) or \
        app_map.get((unit_key(position.get("unit")), position.get("name")))
    applied = (app or {}).get("applied_count")
    paid = (app or {}).get("paid_count")

    position = dict(position)
    position.update({
        "hired_count": hired,
        "gap": gap,
        "fill_rate": fill_rate,
        "fill_status": status,
        "applied_count": applied,
        "paid_count": paid,
        "hire_records": [
            {
                "person": h.get("person"),
                "batch": h.get("batch"),
                "published_at": h.get("published_at"),
                "announcement_id": h.get("announcement_id"),
            }
            for h in hits
        ],
        "formula": f"{plan} - {hired} = {gap}",
        "has_hire_notice": unit_has_notice,
    })
    if applied:
        position["competition_ratio"] = round(applied / plan, 2)
    return position


def build_app_map(apps: list[dict]) -> dict:
    out = {}
    for a in apps:
        key = (unit_key(a.get("unit")), _norm_code(a.get("position_code")))
        out[key] = a
        if a.get("position_name"):
            out[(unit_key(a.get("unit")), a["position_name"])] = a
    return out
