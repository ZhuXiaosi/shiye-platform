"""HTTP 抓取与本地原始内容缓存。

- 所有响应按 URL 哈希落盘（data/raw），重复查询直接命中缓存，满足“查过的自动保存”。
- 处理 gzip、重试、Referer（部分政务站点防爬会先返回验证页）。
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from core.db import RAW_DIR, now_iso

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

DEFAULT_TTL = 24 * 3600
_ANTI_BOT_MARKS = ("notice-jiasule", "访问验证", "请开启JavaScript", "安全检测", "captcha")


class FetchError(Exception):
    pass


def cache_key(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest()


def _paths(url: str) -> tuple[str, str]:
    k = cache_key(url)
    return os.path.join(RAW_DIR, k + ".bin"), os.path.join(RAW_DIR, k + ".json")


def read_cache(url: str, ttl: int = DEFAULT_TTL) -> tuple[bytes, dict] | None:
    bin_path, meta_path = _paths(url)
    if not (os.path.exists(bin_path) and os.path.exists(meta_path)):
        return None
    try:
        with open(meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
    except Exception:
        return None
    if ttl and time.time() - meta.get("ts", 0) > ttl:
        return None
    with open(bin_path, "rb") as f:
        return f.read(), meta


def _is_anti_bot(body: bytes) -> bool:
    head = body[:4000].decode("utf-8", "ignore")
    return any(m in head for m in _ANTI_BOT_MARKS)


def fetch(url: str, referer: str | None = None, force: bool = False,
          ttl: int = DEFAULT_TTL, timeout: int = 20, retries: int = 3) -> tuple[bytes, dict]:
    """返回 (body, meta)。命中缓存时 meta['cached'] = True。"""
    os.makedirs(RAW_DIR, exist_ok=True)
    if not force:
        hit = read_cache(url, ttl)
        if hit and not _is_anti_bot(hit[0]):
            body, meta = hit
            meta = dict(meta)
            meta["cached"] = True
            return body, meta

    last_err = None
    target = url
    downgraded = False
    for attempt in range(retries):
        try:
            req = urllib.request.Request(target, headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Accept-Encoding": "gzip, deflate",
                **({"Referer": referer} if referer else {}),
            })
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                ctype = resp.headers.get("Content-Type", "")
                meta = {
                    "url": target,
                    "status": resp.status,
                    "content_type": ctype,
                    "ts": time.time(),
                    "fetched_at": now_iso(),
                    "bytes": len(raw),
                    "cached": False,
                }
                if _is_anti_bot(raw):
                    last_err = FetchError("命中站点防爬验证页")
                    time.sleep(1.2 * (attempt + 1))
                    continue
                bin_path, meta_path = _paths(url)
                with open(bin_path, "wb") as f:
                    f.write(raw)
                with open(meta_path, "w", encoding="utf-8") as f:
                    json.dump(meta, f, ensure_ascii=False)
                return raw, meta
        except (urllib.error.URLError, urllib.error.HTTPError, socket.timeout,
                ssl.SSLError, OSError) as e:
            last_err = e
            # 部分政务站 https 会间歇性 SSL EOF（泰州、苏州都遇到过），失败后改用 http 再试
            if target.startswith("https://") and not downgraded:
                target = "http://" + target[len("https://"):]
                downgraded = True
                continue
            time.sleep(0.8 * (attempt + 1))
    raise FetchError(f"{url} 抓取失败：{last_err}")


def fetch_text(url: str, referer: str | None = None, force: bool = False,
               ttl: int = DEFAULT_TTL) -> tuple[str, dict]:
    body, meta = fetch(url, referer=referer, force=force, ttl=ttl)
    charset = _charset(meta.get("content_type", ""), body)
    return body.decode(charset, "ignore"), meta


def _charset(content_type: str, body: bytes) -> str:
    ct = (content_type or "").lower()
    for cand in ("utf-8", "gbk", "gb2312"):
        if cand in ct:
            return "gbk" if cand in ("gbk", "gb2312") else "utf-8"
    head = body[:2000].decode("ascii", "ignore").lower()
    if "charset=gb" in head:
        return "gbk"
    return "utf-8"


def resolve(base: str, href: str) -> str:
    return urllib.parse.urljoin(base, href)
