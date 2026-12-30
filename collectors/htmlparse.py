"""HTML 解析：链接、附件、正文、表格。仅依赖标准库。"""
from __future__ import annotations

import html as htmllib
import re
import urllib.parse

TAG_RE = re.compile(r"<[^>]+>")
SCRIPT_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S | re.I)
ENTITY_RE = re.compile(r"&[a-zA-Z#0-9]+;")


def clean_text(s: str) -> str:
    s = TAG_RE.sub("", s or "")
    s = htmllib.unescape(s)
    return re.sub(r"[\s\u3000]+", " ", s).strip()


def page_text(html: str) -> str:
    body = SCRIPT_RE.sub("", html or "")
    body = re.sub(r"<br\s*/?>", "\n", body, flags=re.I)
    body = re.sub(r"</(p|div|tr|li|h\d)>", "\n", body, flags=re.I)
    text = TAG_RE.sub("", body)
    text = htmllib.unescape(text)
    lines = [re.sub(r"[\s\u3000]+", " ", ln).strip() for ln in text.split("\n")]
    return "\n".join([ln for ln in lines if ln])


def links(html: str, base: str) -> list[tuple[str, str]]:
    out = []
    for m in re.finditer(r"""<a\b[^>]*href=["']([^"'#][^"']*)["'][^>]*>(.*?)</a>""",
                         html or "", re.S | re.I):
        href, inner = m.group(1), m.group(2)
        title = clean_text(inner)
        tm = re.search(r'title=["\']([^"\']+)["\']', m.group(0))
        full = tm.group(1).strip() if tm else ""
        # 列表锚文本常被 CSS 截断成「…」/「...」，title 属性才是完整标题；
        # 截断标题会让公告类型（拟聘用 vs 招聘）和年度判断出错。
        if full and (not title or (("..." in title or "…" in title) and len(full) > len(title))):
            title = full
        if not title:
            title = full
        if not title:
            continue
        url = urllib.parse.urljoin(base, href.strip())
        if url.startswith("javascript:"):
            continue
        out.append((url, title))
    return out


ATT_EXT = (".xlsx", ".xls", ".pdf", ".doc", ".docx", ".zip", ".rar", ".csv", ".wps")


def attachments(html: str, base: str) -> list[tuple[str, str]]:
    out = []
    for url, title in links(html, base):
        path = urllib.parse.urlparse(url).path.lower()
        if path.endswith(ATT_EXT) or re.search(r"\.(xlsx?|pdf|docx?|zip)$", title.lower()):
            out.append((url, title))
    return out


def doc_title(html: str) -> str:
    """取详情页 <title>，去掉站名后缀；列表页的锚文本常被截断，用它补全公告名。"""
    m = re.search(r"<title[^>]*>(.*?)</title>", html or "", re.S | re.I)
    if not m:
        return ""
    title = clean_text(m.group(1))
    for sep in ("_", "－", "-", "|"):
        if sep in title:
            title = title.split(sep)[0]
    return title.strip()


def parse_date(text: str) -> str | None:
    m = re.search(r"(20\d{2})[-/年.](\d{1,2})[-/月.](\d{1,2})", text or "")
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"(20\d{2})[-/年.](\d{1,2})[-/月.]", text or "")
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-01"
    return None


def _span(attrs: str, name: str) -> int:
    m = re.search(rf'{name}\s*=\s*["\']?(\d+)', attrs or "", re.I)
    return int(m.group(1)) if m else 1


def tables(html: str) -> list[list[list[str]]]:
    """提取页面中的表格，展开 colspan/rowspan，返回 [[行[单元格]]]。"""
    out = []
    for tm in re.finditer(r"<table\b.*?</table>", html or "", re.S | re.I):
        block = tm.group(0)
        grid: list[list[str]] = []
        pending: dict[tuple[int, int], str] = {}
        for r_idx, rm in enumerate(re.finditer(r"<tr\b.*?</tr>", block, re.S | re.I)):
            row_html = rm.group(0)
            row: list[str] = []
            c_idx = 0
            for cm in re.finditer(r"<t([dh])\b([^>]*)>(.*?)</t\1>", row_html, re.S | re.I):
                attrs, inner = cm.group(2), cm.group(3)
                while (r_idx, c_idx) in pending:
                    row.append(pending.pop((r_idx, c_idx)))
                    c_idx += 1
                text = clean_text(inner)
                cs, rs = _span(attrs, "colspan"), _span(attrs, "rowspan")
                for k in range(cs):
                    row.append(text)
                    for j in range(1, rs):
                        pending[(r_idx + j, c_idx + k)] = text
                c_idx += cs
            while (r_idx, c_idx) in pending:
                row.append(pending.pop((r_idx, c_idx)))
                c_idx += 1
            if row:
                grid.append(row)
        if grid:
            out.append(grid)
    return out
