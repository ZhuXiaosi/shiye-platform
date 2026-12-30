"""检索、筛选、统计与详情查询。"""
from __future__ import annotations

import csv
import io

from core import db, fill, normalize, rules

DEFAULT_CITY = "扬州"
DEFAULT_YEAR = 2026


def get_meta() -> dict:
    conn = db.get_conn()
    rows = conn.execute(
        """SELECT province, city,
                  GROUP_CONCAT(DISTINCT year) AS years,
                  COUNT(*) AS n,
                  MAX(fetched_at) AS fetched_at,
                  GROUP_CONCAT(DISTINCT data_origin) AS origins
           FROM positions GROUP BY province, city ORDER BY province, city"""
    ).fetchall()
    cities = []
    provinces: dict[str, list] = {}
    for r in rows:
        years = sorted([int(y) for y in (r["years"] or "").split(",") if y], reverse=True)
        item = {
            "province": r["province"],
            "city": r["city"],
            "years": years,
            "positions": r["n"],
            "fetched_at": r["fetched_at"],
            "origins": sorted((r["origins"] or "").split(",")),
        }
        cities.append(item)
        provinces.setdefault(r["province"], []).append(item)

    from collectors.registry import SOURCES
    known = {(c["province"], c["city"]) for c in cities}
    for s in SOURCES.values():
        if (s["province"], s["city"]) not in known:
            item = {
                "province": s["province"],
                "city": s["city"],
                "years": [],
                "positions": 0,
                "fetched_at": None,
                "origins": [],
            }
            cities.append(item)
            provinces.setdefault(s["province"], []).append(item)

    source_caps = [
        {
            "province": s["province"],
            "city": s["city"],
            "name": s["name"],
            "entry_urls": s["entry_urls"][:1],
            "enabled": s.get("enabled", True),
            "has_data": (s["province"], s["city"]) in known,
        }
        for s in SOURCES.values()
    ]

    for items in provinces.values():
        items.sort(key=lambda x: x["city"])

    years = sorted({y for c in cities for y in c["years"]}, reverse=True)
    return {
        "provinces": [{"name": p, "cities": v} for p, v in provinces.items()],
        "cities": cities,
        "years": years or [DEFAULT_YEAR],
        "sources": source_caps,
        "defaults": {"city": DEFAULT_CITY, "year": DEFAULT_YEAR},
        "filters": {
            "education": rules.EDU_OPTIONS,
            "fresh": rules.FRESH_OPTIONS,
            "major": rules.MAJOR_OPTIONS,
            "category": rules.CATEGORY_OPTIONS,
            "status": rules.STATUS_OPTIONS,
        },
        "rules": rules.as_dict(),
    }


def _load_scope(conn, province: str | None, city: str, year: int):
    sql = "SELECT * FROM positions WHERE city=? AND year=?"
    args: list = [city, year]
    if province:
        sql += " AND province=?"
        args.append(province)
    positions = [dict(r) for r in conn.execute(sql, args).fetchall()]
    hires = [dict(r) for r in conn.execute(
        "SELECT * FROM hires WHERE city=? AND year=?", (city, year)).fetchall()]
    apps = [dict(r) for r in conn.execute(
        "SELECT * FROM applications WHERE city=? AND year=?", (city, year)).fetchall()]
    hire_titles = [r["title"] for r in conn.execute(
        """SELECT title FROM announcements
           WHERE city=? AND year=? AND kind='hire_notice'""", (city, year)).fetchall()]
    return positions, hires, apps, hire_titles


def _classify(positions: list[dict], hires: list[dict], apps: list[dict],
              hire_titles: list[str]) -> list[dict]:
    """按「该单位是否已公示」判定招满状态，而不是整座城市有公示就算。

    已公示的证据有两种：存在属于该单位的拟聘记录，或拟聘用公示标题里出现了该单位名。
    两者都没有时保持「待公示」，避免把没发过公示的单位误判成「未招满」。
    """
    index = fill.build_hire_index(hires)
    app_map = fill.build_app_map(apps)
    notified = {fill.unit_key(h.get("unit")) for h in hires if h.get("unit")}
    titles = "\n".join(hire_titles or [])
    out = []
    for p in positions:
        uk = fill.unit_key(p.get("unit"))
        dk = fill.unit_key(p.get("dept"))
        unit_noticed = (bool(uk) and (uk in notified or uk in titles)) or \
            (bool(dk) and dk in titles)
        out.append(fill.apply_fill(p, index, unit_noticed, app_map))
    return out


def _match_any(needle: list[str] | None, hay: str) -> bool:
    if not needle:
        return True
    hay = hay or ""
    return any(n and n in hay for n in needle)


def _split_multi(v: str | None) -> list[str]:
    return [x for x in (v or "").split("/") if x]


def search(params: dict) -> dict:
    conn = db.get_conn()
    city = (params.get("city") or DEFAULT_CITY).strip()
    year = int(params.get("year") or DEFAULT_YEAR)
    province = (params.get("province") or "").strip() or None
    keyword = (params.get("keyword") or "").strip()

    my_edu = (params.get("my_edu") or "").strip()
    my_status = (params.get("my_status") or "").strip()
    education = _as_list(params.get("education"))
    fresh = _as_list(params.get("fresh"))
    major = _as_list(params.get("major"))
    category = _as_list(params.get("category"))
    status = _as_list(params.get("status"))
    origins = _as_list(params.get("origin"))
    sort = params.get("sort") or "default"
    page = max(int(params.get("page") or 1), 1)
    page_size = min(max(int(params.get("page_size") or 20), 5), 200)

    positions, hires, apps, hire_titles = _load_scope(conn, province, city, year)
    rows = _classify(positions, hires, apps, hire_titles)

    if keyword:
        kw = keyword.lower()
        rows = [r for r in rows if kw in (r.get("unit") or "").lower()
                or kw in (r.get("name") or "").lower()
                or kw in (r.get("major_req") or "").lower()
                or kw in (r.get("code") or "").lower()
                or kw in (r.get("dept") or "").lower()]

    base_rows = rows  # 分面统计基数（仅受城市/年份/关键词影响）

    # 报考条件自查：我的学历 / 我的身份（“我能报哪些”口径）
    if my_edu:
        limit = rules.EDU_RANK.get(my_edu, 4)
        rows = [r for r in rows if rules.EDU_RANK.get(r.get("edu_level") or "不限", 0) <= limit]
    if my_status in rules.STATUS_ALLOWED:
        allowed = rules.STATUS_ALLOWED[my_status]
        rows = [r for r in rows if (r.get("fresh_policy") or "不限应届") in allowed]

    if education:
        rows = [r for r in rows if _match_any(education, r.get("edu_level"))]
    if fresh:
        rows = [r for r in rows if _match_any(fresh, r.get("fresh_policy"))]
    if major:
        rows = [r for r in rows if _match_any(major, r.get("major_cat"))]
    if category:
        rows = [r for r in rows if _match_any(category, r.get("category"))]
    if status:
        rows = [r for r in rows if _match_any(status, r.get("fill_status"))]
    if origins:
        rows = [r for r in rows if _match_any(origins, r.get("data_origin"))]

    if sort == "plan_desc":
        rows.sort(key=lambda r: (-int(r.get("plan_count") or 0), r.get("unit") or ""))
    elif sort == "fill_asc":
        rows.sort(key=lambda r: (r.get("fill_rate") or 0, -(r.get("plan_count") or 0)))
    elif sort == "fill_desc":
        rows.sort(key=lambda r: (-(r.get("fill_rate") or 0), r.get("unit") or ""))
    elif sort == "applied_desc":
        rows.sort(key=lambda r: (-(r.get("applied_count") or 0), r.get("unit") or ""))
    else:
        order = {s: i for i, s in enumerate(rules.STATUS_OPTIONS)}
        rows.sort(key=lambda r: (order.get(r.get("fill_status"), 9), r.get("unit") or "",
                                 r.get("code") or ""))

    total = len(rows)
    # 导出/汇总时需要整份结果，不走分页
    if str(params.get("all") or "") in ("1", "true", "True"):
        page_size = max(total, 1)
        page = 1
    start = (page - 1) * page_size
    page_rows = rows[start:start + page_size]

    plan_total = sum(int(r.get("plan_count") or 0) for r in rows)
    hired_total = sum(int(r.get("hired_count") or 0) for r in rows)
    status_counts = {s: 0 for s in rules.STATUS_OPTIONS}
    for r in rows:
        status_counts[r.get("fill_status")] = status_counts.get(r.get("fill_status"), 0) + 1
    edu_counts: dict[str, int] = {}
    memo_units = set()
    for r in rows:
        memo_units.add(r.get("unit"))
        edu_counts[r.get("edu_level") or "不限"] = edu_counts.get(r.get("edu_level") or "不限", 0) + 1

    # 公告宣称的总人数取最大值而不是求和：同一批次常有统领公告 + 下属单位公告，求和会重复计算。
    # 只统计岗位表已入库的公告，避免「公告说 331 人、岗位表 0 条」被当成缺口。
    claimed = conn.execute(
        """SELECT COALESCE(MAX(a.claimed_total), 0) FROM announcements a
           WHERE a.city=? AND a.year=? AND a.kind='recruit' AND a.claimed_total IS NOT NULL
             AND EXISTS (SELECT 1 FROM positions p WHERE p.announcement_id=a.id)""",
        (city, year)).fetchone()[0]

    stats = {
        "positions": total,
        "units": len(memo_units),
        "plan_total": plan_total,
        "hired_total": hired_total,
        "claimed_total": int(claimed or 0),
        "filled_positions": status_counts.get("已招满", 0),
        "fill_rate": round(hired_total / plan_total, 4) if plan_total else 0,
        "position_fill_rate": round(status_counts.get("已招满", 0) / total, 4) if total else 0,
        "status_breakdown": status_counts,
        "edu_breakdown": edu_counts,
        "has_hire_notice": bool(hire_titles),
    }

    facets = {
        "education": _count_facet(base_rows, "edu_level", rules.FACET_ORDER["education"]),
        "fresh": _count_facet(base_rows, "fresh_policy", rules.FACET_ORDER["fresh"]),
        "major": _count_major_facet(base_rows),
        "category": _count_facet(base_rows, "category", rules.FACET_ORDER["category"]),
        "status": _count_facet(base_rows, "fill_status", rules.FACET_ORDER["status"]),
        "origin": _count_facet(base_rows, "data_origin", rules.FACET_ORDER["origin"]),
    }

    fetched = [r.get("fetched_at") for r in page_rows if r.get("fetched_at")]
    scope = db.scope_stats(conn, city, year)
    return {
        "query": {"city": city, "year": year, "province": province},
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max((total + page_size - 1) // page_size, 1),
        "rows": page_rows,
        "stats": stats,
        "facets": facets,
        "scope": scope,
        "fetched_at": max(fetched) if fetched else scope.get("fetched_at"),
    }


def export_rows(params: dict) -> tuple[str, str]:
    """把当前筛选结果导出为 CSV，返回 (文件名, 文本)。列定义来自 core/rules.py。"""
    res = search({**params, "all": 1, "page": 1})
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([label for label, _ in rules.CSV_COLUMNS])
    for r in res["rows"]:
        writer.writerow(["" if r.get(key) is None else r.get(key) for _, key in rules.CSV_COLUMNS])
    q = res["query"]
    name = f"{q['city']}{q['year']}年岗位_{len(res['rows'])}条.csv"
    return name, "\ufeff" + buf.getvalue()


def _as_list(v) -> list[str]:
    if not v:
        return []
    if isinstance(v, list):
        return [str(x) for x in v if x]
    return [x for x in str(v).split(",") if x]


def _count_facet(rows: list[dict], field: str, order: list[str]) -> list[dict]:
    counts: dict[str, int] = {}
    for r in rows:
        v = r.get(field) or "不限"
        counts[v] = counts.get(v, 0) + 1
    out = []
    for k in order:
        out.append({"value": k, "count": counts.get(k, 0)})
    for k, v in counts.items():
        if k not in order and k != "不限":
            out.append({"value": k, "count": v})
    return out


def _count_major_facet(rows: list[dict]) -> list[dict]:
    counts: dict[str, int] = {}
    for r in rows:
        cats = _split_multi(r.get("major_cat")) or ["其他专业"]
        for c in cats:
            counts[c] = counts.get(c, 0) + 1
    out = []
    for k in rules.FACET_ORDER["major"]:
        out.append({"value": k, "count": counts.get(k, 0)})
    return out


def position_detail(pid: int) -> dict | None:
    conn = db.get_conn()
    row = conn.execute("SELECT * FROM positions WHERE id=?", (pid,)).fetchone()
    if not row:
        return None
    p = dict(row)
    hires = [dict(h) for h in conn.execute(
        "SELECT * FROM hires WHERE city=? AND year=? AND (position_code=? OR position_name=?)",
        (p["city"], p["year"], p.get("code"), p.get("name"))).fetchall()]
    apps = [dict(a) for a in conn.execute(
        "SELECT * FROM applications WHERE city=? AND year=? AND (position_code=? OR position_name=?)",
        (p["city"], p["year"], p.get("code"), p.get("name"))).fetchall()]
    hire_titles = [r["title"] for r in conn.execute(
        "SELECT title FROM announcements WHERE city=? AND year=? AND kind='hire_notice'",
        (p["city"], p["year"])).fetchall()]
    enriched = _classify([p], hires, apps, hire_titles)[0]

    anns = [dict(a) for a in conn.execute(
        """SELECT id, title, url, kind, published_at, data_origin, fetched_at, source_name
           FROM announcements WHERE city=? AND year=? AND kind IN ('recruit','hire_notice')
           ORDER BY published_at DESC LIMIT 12""",
        (p["city"], p["year"])).fetchall()]
    enriched["announcements"] = anns
    enriched["unit_peers"] = [dict(x) for x in conn.execute(
        """SELECT id, name, code, plan_count FROM positions
           WHERE city=? AND year=? AND unit=? LIMIT 20""",
        (p["city"], p["year"], p["unit"])).fetchall()]
    return enriched
