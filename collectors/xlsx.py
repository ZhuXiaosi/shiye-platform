"""零依赖 xlsx 读取器（zipfile + 内置 XML 解析）。

政务网站岗位表通常为 .xlsx；.xls/.pdf 由上层记录为“需人工解析”并保留原始链接，
避免引入第三方依赖导致部署失败。
"""
from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def _col_index(ref: str) -> int:
    letters = re.match(r"([A-Z]+)", ref or "")
    if not letters:
        return 0
    n = 0
    for ch in letters.group(1):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _shared_strings(z: zipfile.ZipFile) -> list[str]:
    try:
        root = ET.fromstring(z.read("xl/sharedStrings.xml"))
    except KeyError:
        return []
    out = []
    for si in root.findall(f"{NS}si"):
        out.append("".join(t.text or "" for t in si.iter(f"{NS}t")))
    return out


def _ref(ref: str) -> tuple[int, int]:
    m = re.match(r"([A-Z]+)(\d+)", ref or "")
    if not m:
        return 0, 0
    return int(m.group(2)) - 1, _col_index(ref)


def _sheet_rows(xml_bytes: bytes, shared: list[str]) -> list[list[str]]:
    root = ET.fromstring(xml_bytes)
    rows: list[list[str]] = []
    for row in root.iter(f"{NS}row"):
        cells: dict[int, str] = {}
        maxc = -1
        for c in row.findall(f"{NS}c"):
            idx = _col_index(c.get("r", ""))
            t = c.get("t")
            v = c.find(f"{NS}v")
            is_el = c.find(f"{NS}is")
            if t == "s" and v is not None:
                try:
                    val = shared[int(v.text)]
                except (ValueError, IndexError, TypeError):
                    val = ""
            elif t == "inlineStr" and is_el is not None:
                val = "".join(x.text or "" for x in is_el.iter(f"{NS}t"))
            elif v is not None:
                val = v.text or ""
            else:
                val = ""
            cells[idx] = (val or "").strip()
            maxc = max(maxc, idx)
        if maxc >= 0:
            rows.append([cells.get(i, "") for i in range(maxc + 1)])
        else:
            rows.append([])

    # 展开合并单元格（表头常见跨行/跨列），保证列对齐
    for mc in root.iter(f"{NS}mergeCell"):
        ref = mc.get("ref", "")
        if ":" not in ref:
            continue
        a, b = ref.split(":", 1)
        r1, c1 = _ref(a)
        r2, c2 = _ref(b)
        if r1 >= len(rows):
            continue
        if c1 >= len(rows[r1]):
            continue
        val = rows[r1][c1]
        if not val:
            continue
        for r in range(r1, min(r2, len(rows) - 1) + 1):
            if len(rows[r]) < c2 + 1:
                rows[r].extend([""] * (c2 + 1 - len(rows[r])))
            for c in range(c1, c2 + 1):
                if not rows[r][c]:
                    rows[r][c] = val
    return rows


def read_workbook(data: bytes) -> list[tuple[str, list[list[str]]]]:
    """返回 [(sheet_name, rows)]；解析失败返回 []。"""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except Exception:
        return []
    shared = _shared_strings(z)
    names: dict[str, str] = {}
    try:
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        rid_to_target = {}
        for rel in rels:
            rid_to_target[rel.get("Id")] = rel.get("Target", "")
        rns = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        for sh in wb.iter(f"{NS}sheet"):
            name = sh.get("name", "")
            rid = sh.get(rns)
            target = rid_to_target.get(rid, "")
            target = target.lstrip("/")
            if target and not target.startswith("xl/"):
                target = "xl/" + target
            names[target] = name
    except Exception:
        pass

    out = []
    for n in z.namelist():
        if not re.match(r"xl/worksheets/sheet\d+\.xml$", n):
            continue
        try:
            rows = _sheet_rows(z.read(n), shared)
        except Exception:
            continue
        if rows:
            out.append((names.get(n, n), rows))
    out.sort(key=lambda x: x[0])
    return out


def merged_header(rows: list[list[str]], header_row: int, data_row: int) -> list[str]:
    """把多行表头按列合并成一列文本，便于按关键词定位字段。

    表头深度探测偶尔会把首行数据也吞进来，这里只接受短文本且非纯数字的单元格。
    """
    width = max((len(r) for r in rows[header_row:data_row]), default=0)
    out = []
    for c in range(width):
        parts = []
        for i, r in enumerate(rows[header_row:data_row]):
            if c >= len(r):
                continue
            cell = (r[c] or "").strip()
            if not cell or cell in parts:
                continue
            if i > 0 and (len(cell) > 8 or re.fullmatch(r"[\d.\-/:]+", cell)):
                continue
            parts.append(cell)
        out.append(" ".join(parts))
    return out
