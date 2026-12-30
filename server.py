"""HTTP 服务：静态页面 + JSON API（标准库实现，无第三方依赖）。"""
from __future__ import annotations

import json
import mimetypes
import os
import threading
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from collectors import pipeline
from collectors.registry import list_sources
from core import db, query

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
PORT = int(os.environ.get("PORT", "8000"))

_collect_lock = threading.Lock()


def _repair_query(query: str) -> str:
    """修复查询串编码：部分客户端把 UTF-8 原文直接放进 URL，
    BaseHTTPRequestHandler 会按 latin-1 交给解析器，导致中文变成乱码。"""
    if not query:
        return query
    try:
        return query.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return query


class Handler(BaseHTTPRequestHandler):
    server_version = "ShiyeData/1.0"

    # ---------- 基础响应 ----------
    def _json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _error(self, msg, status=400):
        self._json({"error": msg}, status)

    def log_message(self, fmt, *args):
        if os.environ.get("QUIET"):
            return
        super().log_message(fmt, *args)

    # ---------- 路由 ----------
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        params = urllib.parse.parse_qs(_repair_query(parsed.query))
        flat = {k: (v[0] if len(v) == 1 else v) for k, v in params.items()}
        try:
            if path == "/api/meta":
                return self._json(query.get_meta())
            if path == "/api/search":
                return self._json(query.search(flat))
            if path.startswith("/api/positions/"):
                pid = int(path.rsplit("/", 1)[-1])
                detail = query.position_detail(pid)
                if not detail:
                    return self._error("岗位不存在", 404)
                return self._json(detail)
            if path == "/api/jobs":
                conn = db.get_conn()
                rows = conn.execute(
                    """SELECT id, city, year, status, started_at, finished_at, stats_json
                       FROM collect_jobs ORDER BY id DESC LIMIT 12""").fetchall()
                out = []
                for r in rows:
                    item = dict(r)
                    item["stats"] = json.loads(item.pop("stats_json") or "{}")
                    out.append(item)
                return self._json({"jobs": out})
            if path.startswith("/api/jobs/"):
                jid = int(path.rsplit("/", 1)[-1])
                conn = db.get_conn()
                r = conn.execute("SELECT * FROM collect_jobs WHERE id=?", (jid,)).fetchone()
                if not r:
                    return self._error("任务不存在", 404)
                item = dict(r)
                item["stats"] = json.loads(item.pop("stats_json") or "{}")
                item["log"] = json.loads(item.pop("log_json") or "[]")
                return self._json(item)
            if path == "/api/export":
                name, text = query.export_rows(flat)
                body = text.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition",
                                 "attachment; filename*=UTF-8''" + urllib.parse.quote(name))
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return
            if path == "/api/sources":
                return self._json({"sources": list_sources()})
            if path == "/api/probe":
                city = flat.get("city") or query.DEFAULT_CITY
                return self._json(pipeline.probe(city))
            if path.startswith("/api/"):
                return self._error("接口不存在", 404)
            return self._static(path)
        except Exception as e:
            traceback.print_exc()
            return self._error(f"服务异常：{e}", 500)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            return self._error("请求体不是合法 JSON")

        try:
            if parsed.path == "/api/collect":
                city = (payload.get("city") or query.DEFAULT_CITY).strip()
                year = int(payload.get("year") or query.DEFAULT_YEAR)
                force = bool(payload.get("force"))
                if not _collect_lock.acquire(blocking=False):
                    return self._error("已有采集任务进行中，请稍后再试", 429)
                try:
                    result = pipeline.collect(city, year, force=force)
                finally:
                    _collect_lock.release()
                return self._json(result)
            if parsed.path == "/api/seed":
                return self._error("演示数据已停用，请使用「采集 / 刷新」抓取真实公告", 410)
            return self._error("接口不存在", 404)
        except Exception as e:
            traceback.print_exc()
            return self._error(f"服务异常：{e}", 500)

    # ---------- 静态资源 ----------
    def _static(self, path: str):
        rel = path.lstrip("/") or "index.html"
        full = os.path.normpath(os.path.join(WEB_DIR, rel))
        if not full.startswith(WEB_DIR) or not os.path.isfile(full):
            full = os.path.join(WEB_DIR, "index.html")
            if not os.path.isfile(full):
                return self._error("页面不存在", 404)
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)


def bootstrap():
    db.init_db()


def main():
    bootstrap()
    httpd = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"事业单位招聘数据平台已启动： http://localhost:{PORT}")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
