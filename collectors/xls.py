"""旧版 .xls（BIFF8 / OLE2 复合文档）读取。

xlsx.py 只认 Office 2007+ 的 zip 结构，而政务站点仍有大量岗位表、拟聘用名单挂的是
旧版 .xls。这里只用标准库按「复合文档 → Workbook 流 → BIFF8 记录」的顺序取出单元格
文本；不处理样式、公式计算与日期格式，读到什么就是什么，够 pipeline 抽表用。
"""
from __future__ import annotations

import struct

_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ENDOFCHAIN = 0xFFFFFFFE
_MAXREG = 0xFFFFFFFA        # >= 此值表示链结束 / 空闲扇区

# BIFF8 记录号
_BOF = 0x0809
_EOF = 0x000A
_CONTINUE = 0x003C
_BOUNDSHEET = 0x0085
_SST = 0x00FC
_LABELSST = 0x00FD
_LABEL = 0x0204
_NUMBER = 0x0203
_RK = 0x027E
_MULRK = 0x00BD


def is_xls(data: bytes) -> bool:
    return data[:8] == _OLE_MAGIC


def _u16(b: bytes, o: int) -> int:
    return struct.unpack_from("<H", b, o)[0]


def _u32(b: bytes, o: int) -> int:
    return struct.unpack_from("<I", b, o)[0]


def _num(v: float) -> str:
    if v == int(v):
        return str(int(v))
    return str(round(v, 10))


def _rk(v: int) -> float:
    if v & 0x02:
        val = v >> 2
        if val & 0x20000000:
            val -= 0x40000000
        num = float(val)
    else:
        # 浮点 RK：v & 0xFFFFFFFC 是 IEEE754 double 的【高 32 位】，低 32 位补 0。
        # 小端存储时低 4 字节在前，写成 pack(v)+4个0 会把高位放到低地址，
        # 解出来是 5.3e-315，界面表现为所有人数都是 0。
        num = struct.unpack("<d", b"\x00\x00\x00\x00" + struct.pack("<I", v & 0xFFFFFFFC))[0]
    return num / 100.0 if v & 0x01 else num


def _read_streams(data: bytes) -> dict[str, bytes]:
    """解析 OLE2 复合文档，返回 {流名: 字节}。"""
    if not is_xls(data):
        raise ValueError("不是 OLE2 复合文档")
    sec_size = 1 << _u16(data, 30)
    mini_size = 1 << _u16(data, 32)
    num_fat = _u32(data, 44)
    dir_start = _u32(data, 48)
    mini_cutoff = _u32(data, 56)
    mini_fat_start = _u32(data, 60)
    num_mini_fat = _u32(data, 64)
    difat_start = _u32(data, 68)
    num_difat = _u32(data, 72)

    def sector(sid: int) -> bytes:
        off = (sid + 1) * sec_size
        return data[off:off + sec_size]

    # DIFAT：头部 109 项 + 后续扇区链
    fat_sids = [_u32(data, 76 + 4 * i) for i in range(109)]
    fat_sids = [s for s in fat_sids if s < _MAXREG]
    sid, guard = difat_start, 0
    while sid < _MAXREG and guard < num_difat + 1:
        blk = sector(sid)
        if len(blk) < sec_size:
            break
        entries = [_u32(blk, 4 * i) for i in range(sec_size // 4)]
        fat_sids += [s for s in entries[:-1] if s < _MAXREG]
        sid = entries[-1]
        guard += 1

    fat: list[int] = []
    for s in fat_sids[:num_fat or len(fat_sids)]:
        blk = sector(s)
        fat += [_u32(blk, 4 * i) for i in range(len(blk) // 4)]

    def chain(start: int) -> list[int]:
        out, sid = [], start
        while sid < _MAXREG and sid < len(fat) and len(out) <= len(fat):
            out.append(sid)
            sid = fat[sid]
        return out

    def read_chain(start: int, size: int | None = None) -> bytes:
        buf = b"".join(sector(s) for s in chain(start))
        return buf[:size] if size is not None else buf

    dir_data = read_chain(dir_start)
    entries = []
    for off in range(0, len(dir_data) - 127, 128):
        name_len = _u16(dir_data, off + 64)
        name = dir_data[off:off + max(name_len - 2, 0)].decode("utf-16-le", "ignore")
        entries.append((
            name,
            dir_data[off + 66],
            _u32(dir_data, off + 116),
            _u32(dir_data, off + 120),
        ))
    if not entries:
        raise ValueError("复合文档目录为空")

    _, _, root_start, root_size = entries[0]
    mini_stream = read_chain(root_start, root_size) if root_size else b""

    mini_fat: list[int] = []
    if num_mini_fat and mini_stream:
        raw = read_chain(mini_fat_start)
        mini_fat = [_u32(raw, 4 * i) for i in range(len(raw) // 4)]

    def read_mini(start: int, size: int) -> bytes:
        out, sid = b"", start
        while sid < _MAXREG and sid < len(mini_fat) and len(out) < size:
            out += mini_stream[sid * mini_size:(sid + 1) * mini_size]
            sid = mini_fat[sid]
        return out[:size]

    streams: dict[str, bytes] = {}
    for name, etype, start, size in entries:
        if etype != 2:                       # 2 = 流
            continue
        streams[name] = read_chain(start, size) if size >= mini_cutoff else read_mini(start, size)
    return streams


def _records(buf: bytes):
    i, n = 0, len(buf)
    while i + 4 <= n:
        rt, rl = struct.unpack_from("<HH", buf, i)
        i += 4
        yield rt, buf[i:i + rl]
        i += rl


class _ChunkReader:
    """跨 CONTINUE 记录的顺序读取器。

    SST 被 Excel 按 8224 字节切成多条记录，字符串常常横跨记录边界。逐条读会把
    后续字符串全丢掉（盐城岗位表因此只读出 600/2656 个字符串，第 104 行之后
    的招聘单位、岗位名称、岗位代码整列为空），所以必须按块拼接后再读。
    """

    def __init__(self, chunks: list[bytes]):
        self.chunks = chunks
        self.ci = 0
        self.pos = 0

    def _norm(self) -> None:
        while self.ci < len(self.chunks) and self.pos >= len(self.chunks[self.ci]):
            self.ci += 1
            self.pos = 0

    def eof(self) -> bool:
        self._norm()
        return self.ci >= len(self.chunks)

    def at_chunk_end(self) -> bool:
        """当前块是否读完（不自动跳到下一块，用于识别跨块边界）。

        remain() 会自动 _norm 到下一块，如果用它判断「该读续接标志了」，
        条件永远不会成立，字符串尾部会整体偏移 1 字节并一路雪崩。
        """
        return self.ci >= len(self.chunks) or self.pos >= len(self.chunks[self.ci])

    def remain(self) -> int:
        self._norm()
        return 0 if self.ci >= len(self.chunks) else len(self.chunks[self.ci]) - self.pos

    def read(self, n: int) -> bytes:
        parts: list[bytes] = []
        left = n
        while left > 0:
            self._norm()
            if self.ci >= len(self.chunks):
                raise ValueError("读数越界")
            take = min(left, len(self.chunks[self.ci]) - self.pos)
            parts.append(self.chunks[self.ci][self.pos:self.pos + take])
            self.pos += take
            left -= take
        return b"".join(parts)

    def next_chunk(self) -> None:
        self.ci += 1
        self.pos = 0


def _read_sst(chunks: list[bytes]) -> list[str]:
    r = _ChunkReader(chunks)
    try:
        r.read(4)                        # 引用总数
        unique = struct.unpack("<I", r.read(4))[0]
    except (ValueError, struct.error):
        return []
    out: list[str] = []
    for _ in range(unique):
        try:
            cch = struct.unpack("<H", r.read(2))[0]
            grbit = r.read(1)[0]
            nruns = struct.unpack("<H", r.read(2))[0] if grbit & 0x08 else 0
            ext = struct.unpack("<i", r.read(4))[0] if grbit & 0x04 else 0
            compressed = (grbit & 0x01) == 0
            chars: list[str] = []
            left = cch
            while left > 0:
                if r.at_chunk_end():
                    # 字符数据跨块：续接块首字节是新的压缩标志（只带 fHighByte）
                    if r.ci + 1 >= len(r.chunks):
                        raise ValueError("字符串被截断")
                    r.next_chunk()
                    compressed = (r.read(1)[0] & 0x01) == 0
                if compressed:
                    take = min(left, r.remain())
                    chars.append(r.read(take).decode("latin-1"))
                else:
                    take = min(left, r.remain() // 2)
                    if take <= 0:
                        raise ValueError("UTF-16 续接块只剩半个字符")
                    chars.append(r.read(take * 2).decode("utf-16-le", "ignore"))
                left -= take
            if nruns:
                r.read(4 * nruns)        # 富文本格式段，无标志字节
            if ext:
                r.read(ext)              # 拼音/注音数据，无标志字节
            out.append("".join(chars))
        except (ValueError, struct.error, IndexError):
            break
    return out


def read_workbook(data: bytes) -> list[tuple[str, list[list[str]]]]:
    """返回 [(sheet_name, rows)]；解析失败返回 []。"""
    try:
        streams = _read_streams(data)
        wb = streams.get("Workbook") or streams.get("Book")
        if not wb:
            return []
        recs = list(_records(wb))
    except Exception:
        return []

    names: list[str] = []
    for rt, rd in recs:
        if rt == _BOUNDSHEET and len(rd) >= 8:
            cch, flags = rd[6], rd[7]
            raw = rd[8:8 + (cch * 2 if flags & 0x01 else cch)]
            names.append(raw.decode("utf-16-le", "ignore") if flags & 0x01
                         else raw.decode("latin-1"))

    sst: list[str] = []
    for idx, (rt, rd) in enumerate(recs):
        if rt != _SST:
            continue
        chunks = [rd]
        j = idx + 1
        while j < len(recs) and recs[j][0] == _CONTINUE:
            chunks.append(recs[j][1])
            j += 1
        sst = _read_sst(chunks)
        break

    sheets: list[dict[tuple[int, int], str]] = []
    cur: dict[tuple[int, int], str] | None = None
    for rt, rd in recs:
        if rt == _BOF:
            dt = _u16(rd, 2) if len(rd) >= 4 else 0
            cur = {} if dt == 0x0010 else None     # 0x0010 = 工作表
            if cur is not None:
                sheets.append(cur)
            continue
        if cur is None:
            continue
        if rt == _LABELSST and len(rd) >= 10:
            row, col, _xf, isst = struct.unpack_from("<HHHI", rd, 0)
            cur[(row, col)] = sst[isst] if isst < len(sst) else ""
        elif rt == _NUMBER and len(rd) >= 14:
            row, col, _xf, val = struct.unpack_from("<HHHd", rd, 0)
            cur[(row, col)] = _num(val)
        elif rt == _RK and len(rd) >= 10:
            row, col, _xf, rk = struct.unpack_from("<HHHI", rd, 0)
            cur[(row, col)] = _num(_rk(rk))
        elif rt == _MULRK and len(rd) >= 12:
            row, first = struct.unpack_from("<HH", rd, 0)
            for k in range((len(rd) - 6) // 6):
                rk = _u32(rd, 4 + k * 6 + 2)
                cur[(row, first + k)] = _num(_rk(rk))
        elif rt == _LABEL and len(rd) >= 9:
            row, col = struct.unpack_from("<HH", rd, 0)
            cch, grbit = _u16(rd, 6), rd[8]
            raw = rd[9:9 + (cch * 2 if grbit & 0x01 else cch)]
            cur[(row, col)] = raw.decode("utf-16-le", "ignore") if grbit & 0x01 \
                else raw.decode("latin-1")

    out: list[tuple[str, list[list[str]]]] = []
    for i, cells in enumerate(sheets):
        name = names[i] if i < len(names) else f"Sheet{i + 1}"
        if not cells:
            out.append((name, []))
            continue
        max_r = max(r for r, _ in cells)
        max_c = max(c for _, c in cells)
        rows = [[""] * (max_c + 1) for _ in range(max_r + 1)]
        for (r, c), v in cells.items():
            rows[r][c] = v
        out.append((name, rows))
    out.sort(key=lambda x: x[0])
    return out
