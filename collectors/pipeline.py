"""采集管线：列表页 → 公告详情 → 岗位表/拟聘用附件 → 结构化入库。

解析策略（无需大模型）：
1. 在公告正文与附件中定位岗位表，按表头关键词映射列（支持两行合并表头）；
2. 拟聘用公示同样按表头抽取「单位 / 岗位代码 / 姓名」，用于计算招满情况；
3. 解析失败时保留公告与附件原始链接，标记为“需人工确认”，不伪造数据。
"""
from __future__ import annotations

import json
import re
import urllib.parse

from collectors import fetcher, htmlparse, xls, xlsx
from collectors.registry import get_source
from core import db, normalize

FIELD_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("code", ("岗位代码", "职位代码", "岗位编号", "岗位编码", "代码")),
    ("dept", ("主管部门", "主管单位", "主管机关")),
    ("unit", ("选聘单位", "招聘单位名称", "单位名称", "招聘单位", "用人单位", "聘用单位", "设岗单位")),
    ("category", ("岗位类别", "岗位类型", "职位类别", "岗位性质")),
    ("description", ("岗位描述", "岗位简介", "拟聘工作简介", "岗位职责", "工作内容")),
    ("name", ("岗位名称", "职位名称", "招聘岗位", "岗位")),
    ("plan", ("选聘计划", "选聘人数", "招聘人数", "招聘计划", "计划数", "拟招聘人数", "人数", "名额")),
    ("education", ("学历",)),
    ("degree", ("学位",)),
    ("major", ("专业",)),
    ("fresh", ("招聘对象", "招聘范围", "应届", "生源")),
    ("hukou", ("户籍", "户口")),
    ("age", ("年龄",)),
    ("other", ("其他条件", "其他资格条件", "其他要求", "备注", "其他")),
    ("exam", ("考试", "笔试")),
    ("funding", ("经费",)),
    ("hire_mode", ("用人方式", "聘用方式", "编制", "用工形式")),
    ("web", ("网址", "网站")),
    ("phone", ("电话", "联系方式")),
]

HIRE_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("person", ("姓名", "拟聘人员", "拟聘用人员", "考生姓名")),
    ("unit", ("招聘单位", "单位名称", "用人单位", "聘用单位", "单位")),
    ("position_code", ("岗位代码", "职位代码", "岗位编号", "代码")),
    ("position_name", ("岗位名称", "职位名称", "招聘岗位", "岗位")),
    ("batch", ("批次", "公示批次")),
]


_METRIC_MARKS = ("成绩", "排名", "分数", "得分", "总分")


def _match_score(text: str, kws: tuple[str, ...]) -> int:
    """表头与关键词的匹配强度：完全相同 > 前缀 > 包含；带成绩/排名等口径词的降级。

    表头常带换行（「招聘\\n人数」「主管\\n部门」），比较前统一去掉空白；
    同层级命中时关键词更长的优先，避免「地区代码」抢走「招聘岗位代码」。
    """
    t = re.sub(r"\s+", "", text or "")
    penal = any(m in t for m in _METRIC_MARKS)
    # 多级表头合并后是「招聘条件 其他资格条件」这种形式，按空格切开逐段比较，避免整段匹配不上
    parts = [p for p in re.split(r"\s+", (text or "").strip()) if p]
    cands = [t] + [re.sub(r"\s+", "", p) for p in parts]
    best = 0
    for kw in kws:
        kw = re.sub(r"\s+", "", kw)
        cur = 0
        hits = 0
        for cand in cands:
            if cand == kw:
                s = 4
            elif cand.startswith(kw):
                s = 3
            elif kw in cand:
                s = 2
            else:
                continue
            s = s * 100 + min(len(kw), 20)
            if s > cur:
                cur, hits = s, 1
            elif s == cur:
                hits += 1
        if penal:
            cur = 1
        elif cur:
            # 多段命中说明这一列更专一：「选聘单位 选聘单位」应胜过「选聘单位 主管部门」
            cur += (hits - 1) * 10
        best = max(best, cur)
    return best


def _map_columns(header: list[str], rules) -> dict[str, int]:
    """按匹配强度为每个字段挑列，同分保留最靠左的一列。

    早期实现用「命中表头越长越优先」，会被「现工作单位」「单位考评成绩」
    这类列抢走 unit，导致招聘单位被解析成成绩分数。
    """
    mapping: dict[str, int] = {}
    scores: dict[str, int] = {}
    for idx, text in enumerate(header):
        t = (text or "").strip()
        if not t:
            continue
        for field, kws in rules:
            # 岗位名称不能落到「岗位代码」列上，同理招聘单位不能落到「单位代码」列
            if field in ("name", "unit") and "代码" in t:
                continue
            s = _match_score(t, kws)
            if s > scores.get(field, 0):
                scores[field] = s
                mapping[field] = idx
    return mapping


def find_header(rows: list[list[str]], must=("单位", "岗位")) -> int | None:
    """定位表头行：要求同一行内出现多个短表头单元格（排除标题行）。"""
    for i, row in enumerate(rows[:12]):
        cells = [c.strip() for c in row if c and c.strip()]
        short = [c for c in cells if len(c) <= 14]
        if len(short) < 4:
            continue
        joined = "".join(short)
        if ("单位" in joined or "主管部门" in joined) and \
                ("人数" in joined or "岗位" in joined):
            return i
    return None


def sniff_kind(body: bytes) -> str | None:
    """按文件头判断附件真实格式：PK→xlsx(zip)、D0CF→xls(OLE2)、%PDF→pdf。"""
    if body[:2] == b"PK":
        return "xlsx"
    if body[:4] == b"\xd0\xcf\x11\xe0":
        return "xls"
    if body[:4] == b"%PDF":
        return "pdf"
    return None


def looks_like_name_list(rows: list[list[str]]) -> bool:
    """笔试/面试名单：表头含姓名，且带成绩、排名或准考证号，不能当岗位表用。"""
    h = find_header(rows)
    if h is None:
        return False
    depth = header_depth(rows, h)
    header = "|".join(xlsx.merged_header(rows, h, h + depth))
    if "姓名" not in header:
        return False
    return any(k in header for k in ("成绩", "排名", "准考证", "笔试"))


def header_depth(rows: list[list[str]], start: int) -> int:
    depth = 1
    for step in (1, 2):
        nxt = start + step
        if nxt >= len(rows):
            break
        cells = [c.strip() for c in rows[nxt] if c and c.strip()]
        if not cells or len(cells) > 20:
            break
        joined = "".join(cells)
        if not joined:
            break
        looks_header = re.search(r"岗位描述|岗位类别|专业|学历|学位|招聘对象|其他|代码|人数|条件|经费", joined)
        short_enough = max((len(c) for c in cells), default=0) <= 24
        no_dates = not re.search(r"20\d{2}年\d{1,2}月|\d{1,2}月\d{1,2}日", joined)
        if looks_header and short_enough and no_dates:
            depth += 1
        else:
            break
    return depth


def _data_start(rows: list[list[str]], header_row: int, depth: int) -> int:
    return min(header_row + depth, len(rows) - 1)


def parse_plan(value: str) -> int:
    m = re.search(r"\d+", value or "")
    return int(m.group(0)) if m else 1


def claimed_total(text: str) -> int | None:
    """从公告正文里取宣称的招聘总人数，如「公开招聘611名工作人员」。

    岗位表把人数字写成公式且缓存为 0 时，用这个数在年度层面兜底展示。
    """
    nums = [int(m) for m in re.findall(r"(\d{2,5})\s*名", text or "")]
    nums = [n for n in nums if 10 <= n <= 5000]
    return max(nums) if nums else None


def unmapped_headers(header: list[str], cols: dict[str, int]) -> list[str]:
    """列出没被任何字段认领的表头，便于发现「其他」「备注」这类口径被漏读。"""
    used = set(cols.values())
    out = []
    for i, text in enumerate(header):
        t = (text or "").strip()
        if not t or i in used:
            continue
        if len(t) > 14:
            continue
        out.append(t.replace("\n", ""))
    return out


def table_to_positions(rows: list[list[str]], meta: dict,
                       log: list | None = None) -> list[dict]:
    if not rows:
        return []
    h = find_header(rows)
    if h is None:
        return []
    depth = header_depth(rows, h)
    header = xlsx.merged_header(rows, h, h + depth)
    cols = _map_columns(header, FIELD_RULES)
    if "unit" not in cols or "name" not in cols:
        return []
    if log is not None:
        rest = unmapped_headers(header, cols)
        if rest:
            log.append(f"表头未映射列：{'、'.join(rest)[:70]}")
    start = h + depth
    out = []
    carry: dict[str, str] = {}
    for row in rows[start:]:
        def get(field):
            i = cols.get(field)
            if i is None or i >= len(row):
                return ""
            return (row[i] or "").strip()

        # 合并单元格在 xls 里只有首行有值，向下沿用主管部门/招聘单位/岗位描述，避免整行被丢或描述为空
        for field in ("dept", "unit", "description"):
            if get(field):
                carry[field] = get(field)
        dept = get("dept") or carry.get("dept", "")
        description = get("description") or carry.get("description", "")
        unit = get("unit") or carry.get("unit", "")
        name = get("name")
        if not unit or not name or unit in ("合计", "总计") or name in ("合计", "小计"):
            continue
        # 表尾常有一行整行合并的「说明：…」，不是岗位
        if unit.startswith(("说明", "注：", "备注：", "注: ")) or name.startswith(("说明", "注：", "备注：")):
            continue
        if len(unit) > 60:
            continue
        plan = parse_plan(get("plan")) if get("plan") else 1
        major_req = get("major")
        edu = get("education")
        # 应届要求有时写在「招聘对象」，有时混在「其他」里（如「2026年毕业生，取得相应学位」），两列都要看
        fresh = " ".join(x for x in (get("fresh"), get("other")) if x)
        pos = {
            "province": meta["province"],
            "city": meta["city"],
            "year": meta["year"],
            "dept": dept,
            "unit": unit,
            "code": get("code") or None,
            "name": name,
            "category": normalize.job_category(get("category") or get("name")),
            "description": description,
            "plan_count": plan,
            "education": edu,
            "edu_level": normalize.edu_level(edu),
            "degree": get("degree"),
            "major_req": major_req,
            "major_cat": "/".join(normalize.major_categories(major_req)),
            "fresh_policy": normalize.fresh_policy(fresh),
            "hukou_limit": get("hukou"),
            "age_limit": get("age"),
            "other_req": get("other"),
            "exam_type": get("exam"),
            "funding": get("funding"),
            "hire_mode": get("hire_mode"),
            "web_url": get("web"),
            "phone": get("phone"),
            "source_url": meta.get("source_url"),
            "data_origin": "live",
            "fetched_at": db.now_iso(),
        }
        out.append(pos)
    return out


def table_to_hires(rows: list[list[str]], meta: dict) -> list[dict]:
    if not rows:
        return []
    h = find_header(rows, must=("姓名", "岗位"))
    if h is None:
        h = find_header(rows, must=("姓名", "单位"))
    if h is None:
        return []
    depth = header_depth(rows, h)
    header = xlsx.merged_header(rows, h, h + depth)
    cols = _map_columns(header, HIRE_RULES)
    if "person" not in cols:
        return []
    out = []
    for row in rows[h + depth:]:
        def get(field):
            i = cols.get(field)
            if i is None or i >= len(row):
                return ""
            return (row[i] or "").strip()

        person = get("person")
        if not re.match(r"^[\u4e00-\u9fa5·]{2,8}$", person or ""):
            continue
        unit = get("unit")
        code = get("position_code")
        pname = get("position_name")
        if not unit and not code:
            continue
        out.append({
            "province": meta["province"],
            "city": meta["city"],
            "year": meta["year"],
            "unit": unit,
            "position_code": code or None,
            "position_name": pname or None,
            "person": person,
            "batch": get("batch") or meta.get("batch") or "",
            "published_at": meta.get("published_at"),
            "data_origin": "live",
            "fetched_at": db.now_iso(),
            "announcement_id": meta.get("announcement_id"),
        })
    return out


def table_to_applies(rows: list[list[str]], meta: dict) -> list[dict]:
    if not rows:
        return []
    h = find_header(rows, must=("岗位", "报名"))
    if h is None:
        return []
    depth = header_depth(rows, h)
    header = xlsx.merged_header(rows, h, h + depth)
    cols = _map_columns(header, FIELD_RULES + [("applied", ("报名人数", "报名")),
                                             ("paid", ("缴费", "确认"))])
    if "unit" not in cols or "applied" not in cols:
        return []
    out = []
    for row in rows[h + depth:]:
        def get(field):
            i = cols.get(field)
            if i is None or i >= len(row):
                return ""
            return (row[i] or "").strip()
        if not get("unit"):
            continue
        applied = parse_plan(get("applied"))
        out.append({
            "province": meta["province"], "city": meta["city"], "year": meta["year"],
            "unit": get("unit"), "position_code": get("code") or None,
            "position_name": get("name") or None,
            "applied_count": applied,
            "paid_count": parse_plan(get("paid")) if get("paid") else None,
            "snapshot_date": meta.get("published_at"),
            "data_origin": "live", "fetched_at": db.now_iso(),
        })
    return out


def _save_positions(conn, ann_id: int, positions: list[dict], source_url: str) -> int:
    n = 0
    for p in positions:
        conn.execute(
            """INSERT INTO positions (announcement_id, province, city, year, dept, unit, code, name,
               category, description, plan_count, education, edu_level, degree, major_req, major_cat,
               fresh_policy, hukou_limit, age_limit, other_req, exam_type, funding, hire_mode,
               web_url, phone, source_url, data_origin, fetched_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (ann_id, p["province"], p["city"], p["year"], p["dept"], p["unit"], p["code"], p["name"],
             p["category"], p["description"], p["plan_count"], p["education"], p["edu_level"],
             p["degree"], p["major_req"], p["major_cat"], p["fresh_policy"], p["hukou_limit"],
             p["age_limit"], p["other_req"], p["exam_type"], p["funding"], p["hire_mode"],
             p["web_url"], p["phone"], source_url, p["data_origin"], p["fetched_at"]),
        )
        n += 1
    conn.commit()
    return n


def _save_hires(conn, ann_id: int, hires: list[dict]) -> int:
    n = 0
    for h in hires:
        conn.execute(
            """INSERT INTO hires (announcement_id, province, city, year, unit, position_code,
               position_name, person, batch, published_at, data_origin, fetched_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (ann_id, h["province"], h["city"], h["year"], h["unit"], h["position_code"],
             h["position_name"], h["person"], h["batch"], h["published_at"],
             h["data_origin"], h["fetched_at"]),
        )
        n += 1
    conn.commit()
    return n


def _save_applies(conn, apps: list[dict]) -> int:
    n = 0
    for a in apps:
        conn.execute(
            """INSERT INTO applications (province, city, year, unit, position_code, position_name,
               applied_count, paid_count, snapshot_date, data_origin, fetched_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (a["province"], a["city"], a["year"], a["unit"], a["position_code"], a["position_name"],
             a["applied_count"], a["paid_count"], a["snapshot_date"], a["data_origin"], a["fetched_at"]),
        )
        n += 1
    conn.commit()
    return n


def _pick(node, path):
    for key in path:
        if not isinstance(node, dict):
            return ""
        node = node.get(key)
    return node or ""


def harvest_list_api(cfg: dict, add, force_fetch: bool = False) -> tuple[int, list[str]]:
    """CMS 列表接口：GET 返回 JSON，公告列表藏在 data.html 片段里。

    扬州这类站点的栏目页只是 5 KB 骨架，列表由 unitbuild.js 现场请求
    `/api-gateway/.../front/page/build/unit` 渲染，直接抓页面永远只能拿到空壳。
    add(html, base) 复用与普通列表页相同的链接提取逻辑。
    """
    params = dict(cfg.get("params") or {})
    size = int(cfg.get("page_size", 15))
    logs: list[str] = []
    total = 0
    for page in range(1, int(cfg.get("max_pages", 1)) + 1):
        query = dict(params)
        query["paramJson"] = json.dumps(
            {"pageNo": page, "pageSize": size}, ensure_ascii=False, separators=(",", ":"))
        url = cfg["url"] + "?" + urllib.parse.urlencode(query)
        body, _meta = fetcher.fetch(url, referer=cfg.get("referer"), force=force_fetch)
        data = json.loads(body.decode("utf-8", "ignore"))
        frag = _pick(data, cfg.get("html_path", ("data", "html")))
        found = add(frag, cfg["url"]) if frag else 0
        total += found
        logs.append(f"列表接口第 {page} 页命中 {found} 条")
        if not frag or not found:
            break
    return total, logs


def collect(city: str, year: int, force: bool = False) -> dict:
    src = get_source(city)
    conn = db.get_conn()
    if not src:
        return {"ok": False, "error": f"未配置 {city} 的数据源"}

    job_id = db.upsert_job(conn, src["province"], city, year)
    log: list[str] = []
    stats = {"notices": 0, "positions": 0, "hires": 0, "applies": 0,
             "attachments": 0, "unsupported": 0, "errors": 0}
    province = src["province"]

    try:
        # 0) 清理历史遗留：取消/核减公告附的是失效岗位表，不再进候选，旧记录也要删掉
        stale = conn.execute(
            """SELECT id FROM announcements
               WHERE city=? AND year=? AND (
                 (kind='recruit' AND (title LIKE '%取消%' OR title LIKE '%核减%')
                  AND title LIKE '%岗位%')
                 OR title LIKE '%就业援助%' OR title LIKE '%招聘会%')""",
            (city, year)).fetchall()
        for row in stale:
            conn.execute("DELETE FROM positions WHERE announcement_id=?", (row["id"],))
            conn.execute("DELETE FROM hires WHERE announcement_id=?", (row["id"],))
        if stale:
            conn.commit()
            log.append(f"清理取消/核减公告的失效岗位：{len(stale)} 条公告")

        # 1) 收集候选公告链接
        candidates: dict[str, str] = {}

        def add_links(html: str, base: str) -> int:
            found = 0
            for link, title in htmlparse.links(html, base):
                if not normalize.is_recruitment_title(title):
                    continue
                # 「取消/核减部分岗位的公告」附的是失效岗位表，入库会和原公告重复
                if ("取消" in title or "核减" in title) and "岗位" in title:
                    continue
                # 就业援助、招聘会岗位表是企业用工，不是事业单位编制
                if any(m in title for m in ("就业援助", "招聘会")):
                    continue
                old = candidates.get(link)
                if old is None:
                    candidates[link] = title
                    found += 1
                elif len(title) > len(old):
                    # 同一公告先被聚合页的截断标题登记过，这里用完整标题覆盖
                    candidates[link] = title
            return found

        def harvest(url: str, force_fetch: bool = False) -> int:
            html, meta = fetcher.fetch_text(url, force=force_fetch)
            found = add_links(html, url)
            log.append(f"入口 {url} 命中 {found} 条（缓存命中={meta.get('cached')}）")
            return found

        for url in list(src.get("entry_urls", [])) + list(src.get("list_urls", [])):
            try:
                harvest(url, force)
            except Exception as e:
                stats["errors"] += 1
                log.append(f"入口抓取失败 {url}: {e}")

        # 列表页由 JS 请求 CMS 接口渲染的站点（扬州）：直接打接口拿公告列表
        if src.get("list_api"):
            try:
                n, msgs = harvest_list_api(src["list_api"], add_links, force)
                log.extend(msgs)
                log.append(f"列表接口共发现 {n} 条新公告")
            except Exception as e:
                stats["errors"] += 1
                log.append(f"列表接口抓取失败：{e}")

        # 列表页由 JS 渲染、拿不到链接的站点：直接登记公告详情页，标题在详情页里取
        seeds = [u for u in src.get("seed_urls", []) if u not in candidates]
        for u in seeds:
            candidates[u] = ""
        if seeds:
            log.append(f"使用 {len(seeds)} 条种子公告链接")

        # 栏目列表通常按 index_XXXX_N.html 分页，逐页往下直到 404 或该页没有新公告
        tpl = src.get("page_url_template")
        if tpl:
            # 部分站点首页是 list.shtml，第 1 页却是 list_2.shtml，用 page_start 指定起点
            for i in range(int(src.get("page_start", 1)), int(src.get("max_list_pages", 0))):
                page_url = tpl.format(page=i)
                try:
                    if harvest(page_url, force) == 0:
                        log.append(f"列表第 {i} 页无新公告，停止翻页")
                        break
                except Exception:
                    log.append(f"列表翻页结束于第 {i} 页")
                    break

        log.append(f"共发现候选公告 {len(candidates)} 条")
        if not candidates:
            db.finish_job(conn, job_id, "failed", stats, log)
            return {"ok": False, "job_id": job_id, "status": "failed", "stats": stats, "log": log,
                    "error": "未获取到任何招聘公告，数据源可能拦截了当前网络访问"}

        # 已存在且属于本城市的公告，若有缓存内容可离线复用
        live_positions = 0
        live_hires = 0
        live_applies = 0
        cleared_anns: set[int] = set()
        applies_cleared = False
        max_notices = int(src.get("max_notices", 40))
        for url, title in list(candidates.items())[:max_notices]:
            title_year = normalize.normalize_year(title)
            if title_year and title_year != year:
                continue
            kind = normalize.detect_kind(title)
            try:
                html, meta = fetcher.fetch_text(url, referer=url, force=force)
            except Exception as e:
                stats["errors"] += 1
                log.append(f"详情抓取失败 {title[:30]}: {e}")
                continue
            # 列表页锚文本常被截断（如「2026年淮安市事业单位统一公开...」），用详情页标题补判类型
            if not title or kind == "other":
                full_title = htmlparse.doc_title(html)
                if not title:
                    title = full_title or url.rsplit("/", 1)[-1]
                    title_year = normalize.normalize_year(title)
                    if title_year and title_year != year:
                        log.append(f"跳过 {title_year} 年公告：{title[:30]}")
                        continue
                kind = normalize.detect_kind(full_title or title)
                if kind != "other":
                    log.append(f"按详情页标题识别为 {kind}：{(full_title or title)[:34]}")
            if kind not in ("recruit", "hire_notice", "apply_stats"):
                log.append(f"跳过非招聘类公告：{title[:30]}")
                continue
            published = htmlparse.parse_date(html[:3000]) or htmlparse.parse_date(meta.get("fetched_at", ""))
            # 标题没写年份的公告（常见于编外招聘）靠发布日期定年度，避免被记到本次采集年度
            pub_year = int(published[:4]) if published and published[:4].isdigit() else None
            notice_year = title_year or pub_year or year
            if notice_year != year:
                log.append(f"跳过 {notice_year} 年公告：{title[:30]}")
                continue
            stats["notices"] += 1
            claimed = claimed_total(htmlparse.page_text(html)) if kind == "recruit" else None
            ann_id = db.insert_announcement(
                conn, province, city, notice_year, title, url, kind, published, "live",
                src["name"], meta.get("raw_path"), claimed)
            file_meta = {"province": province, "city": city, "year": notice_year,
                         "source_url": url, "announcement_id": ann_id,
                         "published_at": published}
            if kind == "hire_notice":
                file_meta["batch"] = re.sub(r".{0,6}公示", "", title)[:20]

            # 同一公告重复采集时先清理旧解析结果，保证幂等
            if ann_id not in cleared_anns:
                conn.execute("DELETE FROM positions WHERE announcement_id=?", (ann_id,))
                conn.execute("DELETE FROM hires WHERE announcement_id=?", (ann_id,))
                conn.commit()
                cleared_anns.add(ann_id)

            # 2) 附件优先（岗位表 / 拟聘名单）
            atts = htmlparse.attachments(html, url)
            parsed_here = 0
            for att_url, att_name in atts:
                if not re.search(r"岗位|职位|附|名单|拟聘|聘用|表", att_name):
                    continue
                stats["attachments"] += 1
                try:
                    body, _ = fetcher.fetch(att_url, referer=url, force=force)
                except Exception as e:
                    stats["errors"] += 1
                    log.append(f"附件失败 {att_name[:26]}: {e}")
                    continue
                # 附件扩展名常不可靠（政务云下载链接以 download / jsp 结尾），按文件头判定真实格式
                ext = att_url.lower().split("?")[0].rsplit(".", 1)[-1]
                magic = sniff_kind(body)
                if magic:
                    ext = magic
                reader = {"xlsx": xlsx.read_workbook, "xls": xls.read_workbook}.get(ext)
                if reader is None:
                    stats["unsupported"] += 1
                    log.append(f"附件 {att_name[:26]} 非 xlsx/xls（{ext}），保留原始链接待解析")
                    continue
                for _sheet, rows in reader(body):
                    if kind == "recruit" and looks_like_name_list(rows):
                        log.append(f"附件 {att_name[:24]} 是笔试/面试名单（含姓名与成绩），未按岗位表入库")
                        continue
                    if kind == "recruit":
                        poss = table_to_positions(rows, file_meta, log)
                        if poss:
                            live_positions += _save_positions(conn, ann_id, poss, url)
                            parsed_here += len(poss)
                    else:
                        hr = table_to_hires(rows, file_meta)
                        if hr:
                            live_hires += _save_hires(conn, ann_id, hr)
                            parsed_here += len(hr)

            # 3) 网页内表格兜底
            if parsed_here == 0:
                for rows in htmlparse.tables(html):
                    if kind == "recruit":
                        poss = table_to_positions(rows, file_meta, log)
                        if poss:
                            live_positions += _save_positions(conn, ann_id, poss, url)
                            parsed_here += len(poss)
                            break
                    elif kind == "hire_notice":
                        hr = table_to_hires(rows, file_meta)
                        if hr:
                            live_hires += _save_hires(conn, ann_id, hr)
                            parsed_here += len(hr)
                            break
                    else:
                        apps = table_to_applies(rows, file_meta)
                        if apps:
                            if not applies_cleared:
                                conn.execute(
                                    "DELETE FROM applications WHERE city=? AND year=? AND data_origin='live'",
                                    (city, year))
                                conn.commit()
                                applies_cleared = True
                            live_applies += _save_applies(conn, apps)
                            parsed_here += len(apps)
                            break
            if parsed_here == 0:
                log.append(f"公告未解析出结构化数据：{title[:34]}")

        stats.update({"positions": live_positions, "hires": live_hires, "applies": live_applies})

        # 4) 若本次抓到真实岗位，清掉同城市同年份的演示数据，避免混用
        if live_positions > 0:
            conn.execute("DELETE FROM positions WHERE city=? AND year=? AND data_origin='demo'", (city, year))
            conn.execute("DELETE FROM hires WHERE city=? AND year=? AND data_origin='demo'", (city, year))
            conn.execute("DELETE FROM applications WHERE city=? AND year=? AND data_origin='demo'", (city, year))
            conn.commit()

        status = "success" if live_positions or live_hires else "partial"
        if live_positions == 0 and stats["errors"] > 0:
            status = "failed"
        log.append(f"完成：岗位 {live_positions} 条，拟聘记录 {live_hires} 条，报名统计 {live_applies} 条")
        db.finish_job(conn, job_id, status, stats, log)
        return {"ok": status != "failed", "job_id": job_id, "status": status,
                "stats": stats, "log": log}
    except Exception as e:  # 兜底，保证任务状态可查
        log.append(f"采集异常：{e}")
        db.finish_job(conn, job_id, "failed", stats, log)
        return {"ok": False, "job_id": job_id, "status": "failed",
                "stats": stats, "log": log, "error": str(e)}


def probe(city: str) -> dict:
    """数据源连通性诊断，用于前端展示。"""
    src = get_source(city)
    if not src:
        return {"city": city, "ok": False, "results": [], "error": "未配置数据源"}
    results = []
    for url in src["entry_urls"]:
        try:
            body, meta = fetcher.fetch(url, force=True, timeout=8, retries=1, ttl=0)
            results.append({"url": url, "ok": True, "status": meta.get("status"),
                            "bytes": len(body)})
        except Exception as e:
            results.append({"url": url, "ok": False, "error": str(e)[:160]})
    return {"city": city, "ok": any(r["ok"] for r in results), "results": results}
