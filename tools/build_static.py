"""导出静态快照站点：把 SQLite 中的数据导出为 data.json，并生成可直接托管的静态站点。

用法：
    python3 tools/build_static.py

输出：
    build/public/index.html   （注入 STATIC_MODE，前端在浏览器内完成检索）
    build/public/styles.css
    build/public/app.js
    build/public/data.json
"""
from __future__ import annotations

import json
import os
import shutil
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from core import db, query  # noqa: E402

WEB = os.path.join(BASE, "web")
OUT = os.path.join(BASE, "build", "public")


def export() -> dict:
    conn = db.get_conn()
    meta = query.get_meta()

    scopes = conn.execute(
        "SELECT DISTINCT city, year FROM positions ORDER BY city, year"
    ).fetchall()

    positions = []
    for row in scopes:
        city, year = row["city"], row["year"]
        cols, hires, apps, hire_titles = query._load_scope(conn, None, city, year)
        for p in query._classify(cols, hires, apps, hire_titles):
            p.pop("formula", None)
            p.pop("has_hire_notice", None)
            positions.append(p)

    ann_map: dict[str, list] = {}
    for r in conn.execute(
        """SELECT id, province, city, year, title, url, kind, published_at,
                  data_origin, fetched_at, source_name
           FROM announcements ORDER BY published_at DESC"""
    ).fetchall():
        item = dict(r)
        key = f"{item['city']}|{item['year']}"
        ann_map.setdefault(key, []).append(item)

    scope_map = {}
    for (city, year) in {(p["city"], p["year"]) for p in positions}:
        scope_map[f"{city}|{year}"] = db.scope_stats(conn, city, year)

    return {
        "generated_at": db.now_iso(),
        "meta": meta,
        "positions": positions,
        "announcements": ann_map,
        "scopes": scope_map,
    }


def build() -> None:
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT, exist_ok=True)

    with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
        html = f.read()
    html = html.replace(
        '<script src="app.js"></script>',
        '<script>window.STATIC_MODE=true;</script>\n<script src="app.js"></script>',
    )
    with open(os.path.join(OUT, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)

    for name in ("styles.css", "app.js"):
        shutil.copy2(os.path.join(WEB, name), os.path.join(OUT, name))

    data = export()
    with open(os.path.join(OUT, "data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))

    files = []
    total = 0
    for root, _dirs, names in os.walk(OUT):
        for n in names:
            p = os.path.join(root, n)
            files.append(os.path.relpath(p, OUT))
            total += os.path.getsize(p)
    print(json.dumps({
        "output": OUT,
        "files": len(files),
        "bytes": total,
        "positions": len(data["positions"]),
        "scopes": list(data["scopes"].keys()),
    }, ensure_ascii=False))


if __name__ == "__main__":
    build()
