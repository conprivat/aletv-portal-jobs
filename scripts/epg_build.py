#!/usr/bin/env python3
"""Build the programme guide (EPG) and push it to the portal Worker.

Sources: the x-tvg-url XMLTV URLs from the playlist header (epgshare01,
i.mjh.nz SamsungTVPlus/PlutoTV, gist epg_de.xml ...).
Matching: tvg-id exact -> canonical (ignore case/punctuation) -> prefix.
Output: POST /admin/epg {index: {channelId: chunk}, chunks: {chunk: {channelId: [[startMs,endMs,title,desc],...]}}}

Run daily (Hermes cron) or manually: python epg_build.py
"""
import gzip
import io
import json
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import os
from datetime import datetime, timedelta, timezone

try:  # optional: certifi is only needed on Windows hosts
    import certifi
except Exception:  # noqa: BLE001
    certifi = None

BASE = "https://aletv-portal.minnerdhd.workers.dev"
PLAYLIST = "https://gist.githubusercontent.com/conprivat/11d3b859c8a5d031fbcd8ce9a7606197/raw/iptv_final.m3u"
ADMIN_KEY = os.environ.get("ADMIN_KEY", "").strip()
if not ADMIN_KEY:
    # Local runs (PC): read the key file next to the portal worker.
    try:
        ADMIN_KEY = dict(
            l.split("=", 1)
            for l in open(r"C:\Users\Brate\Desktop\IPTV\portal-worker\admin-key.txt").read().splitlines()
        )["ADMIN_KEY"]
    except OSError:
        ADMIN_KEY = ""
if not ADMIN_KEY:
    raise SystemExit("ADMIN_KEY missing: set the ADMIN_KEY environment variable/secret")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36"}
CTX = ssl.create_default_context(cafile=certifi.where()) if certifi else ssl.create_default_context()

NOW_MS = int(time.time() * 1000)
KEEP_FROM = NOW_MS - 6 * 3600 * 1000
KEEP_TO = NOW_MS + 72 * 3600 * 1000


def canon(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def parse_xmltv_time(s: str):
    s = (s or "").strip()
    m = re.match(r"(\d{14})(?:\s*([+-])(\d{2})(\d{2}))?", s)
    if not m:
        return None
    try:
        dt = datetime.strptime(m.group(1), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        if m.group(2):
            off = timedelta(hours=int(m.group(3)), minutes=int(m.group(4)))
            dt = dt - off if m.group(2) == "+" else dt + off
        return int(dt.timestamp() * 1000)
    except ValueError:
        return None


def main():
    print("fetch playlist…")
    req = urllib.request.Request(PLAYLIST, headers=UA)
    playlist = urllib.request.urlopen(req, timeout=60, context=CTX).read().decode("utf-8", "ignore")
    first = playlist.splitlines()[0]
    m = re.search(r'x-tvg-url="([^"]+)"', first)
    urls = [u.strip() for u in (m.group(1).split(",") if m else []) if u.strip()]
    ids = set(re.findall(r'tvg-id="([^"]+)"', playlist))
    ids.discard("")
    exact = {i for i in ids}
    by_canon = {}
    for i in ids:
        by_canon.setdefault(canon(i), i)
    print(f"playlist: {len(ids)} tvg-ids, {len(urls)} epg urls")

    def match(channel: str):
        if channel in exact:
            return channel
        c = canon(channel)
        if c in by_canon:
            return by_canon[c]
        for our_c, our_id in by_canon.items():
            if len(our_c) >= 6 and len(c) >= 6 and (our_c.startswith(c) or c.startswith(our_c)):
                return our_id
        return None

    chunks = {}
    index = {}
    for n, url in enumerate(urls):
        name = re.sub(r"[^a-zA-Z0-9]+", "_", urllib.parse.urlparse(url).path.split("/")[-1].replace(".gz", ""))[:24] or f"s{n}"
        name = f"{name}{n}"
        try:
            t0 = time.time()
            data = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120, context=CTX).read()
            if url.endswith(".gz") or data[:2] == b"\x1f\x8b":
                data = gzip.decompress(data)
            chunk = {}
            count = 0
            ctx = ET.iterparse(io.BytesIO(data), events=("end",))
            for _, elem in ctx:
                if elem.tag != "programme":
                    continue
                ch = elem.get("channel") or ""
                our = match(ch)
                if our:
                    start = parse_xmltv_time(elem.get("start"))
                    stop = parse_xmltv_time(elem.get("stop"))
                    if start and stop and stop > KEEP_FROM and start < KEEP_TO:
                        title_el = elem.find("title")
                        desc_el = elem.find("desc")
                        title = (title_el.text or "").strip() if title_el is not None else ""
                        desc = (desc_el.text or "").strip() if desc_el is not None else ""
                        if title:
                            row = [start, stop, title[:120]]
                            if desc:
                                row.append(desc[:400])
                            chunk.setdefault(our, []).append(row)
                            count += 1
                elem.clear()
            for our, rows in chunk.items():
                rows.sort(key=lambda r: r[0])
                dedup, seen = [], set()
                for r in rows:
                    if (r[0], r[1]) in seen:
                        continue
                    seen.add((r[0], r[1]))
                    dedup.append(r)
                chunk[our] = dedup
                if our not in index:
                    index[our] = name
            if chunk:
                chunks[name] = chunk
            print(f"{name}: {count} programmes, {len(chunk)} channels, {round(time.time()-t0,1)}s")
        except Exception as e:
            print(f"{name}: ERR {e}")

    payload = json.dumps({"index": index, "chunks": chunks}).encode()
    print(f"upload {len(payload)/1024:.0f} KB — index {len(index)} channels, {len(chunks)} chunks")
    req = urllib.request.Request(
        BASE + "/admin/epg",
        data=payload,
        headers={"X-Admin-Key": ADMIN_KEY, "Content-Type": "application/json", "User-Agent": UA["User-Agent"]},
    )
    res = urllib.request.urlopen(req, timeout=300, context=CTX).read().decode()
    print("worker:", res[:200])
    print("examples:", list(index.items())[:10])


if __name__ == "__main__":
    main()
