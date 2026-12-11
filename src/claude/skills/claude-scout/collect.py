#!/usr/bin/env python3
"""Claude 採用窓口の候補集めと足切り（LLM を使わない部分）。

Yahoo! リアルタイム検索の話題順で候補を集め、期間・いいね・日本語・取り込み済みで落とし、
残りを fxtwitter で確かめて（ブックマーク数・引用先・画像）candidates.json に書く。
画像は --media-dir に落とす（Claude は必要なものだけ Read で見る）。

使い方:
  collect.py --out candidates.json [--seen seen.txt] [--media-dir media/] [--until 2026-12-11T07:00]

標準ライブラリだけで書く（macOS の /usr/bin/python3 = 3.9 でも動くこと）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
JST = timezone(timedelta(hours=9))
YAHOO = "https://search.yahoo.co.jp/realtime/api/v1/pagination"
FXTWITTER = "https://api.fxtwitter.com/status/"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) claude-scout"
KANA = re.compile(r"[぀-ゟ゠-ヿ]")
MARK = re.compile(r"\t(START|END)\t")


def log(msg: str) -> None:
    print(msg, file=sys.stderr)


def get_json(url: str, retries: int = 2) -> dict | None:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    for i in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001  取れなければ飛ばして先へ進む
            log(f"warn: {url}: {e}")
            if i < retries:
                time.sleep(2 * (i + 1))
    return None


def download(url: str, path: str) -> bool:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=30) as r, open(path, "wb") as f:
            f.write(r.read())
        return True
    except Exception as e:  # noqa: BLE001
        log(f"warn: media {url}: {e}")
        return False


def window(until_arg: str | None, start_hour: int) -> tuple[datetime, datetime]:
    """前日 start_hour 時〜当日 start_hour 時（JST）。until を渡せばそこで終わる 24 時間。"""
    if until_arg:
        until = datetime.fromisoformat(until_arg)
        if until.tzinfo is None:
            until = until.replace(tzinfo=JST)
    else:
        now = datetime.now(JST)
        until = now.replace(hour=start_hour, minute=0, second=0, microsecond=0)
        if until > now:
            until -= timedelta(days=1)
    return until - timedelta(days=1), until


def search(query: str, max_pages: int, min_likes: int) -> list[dict]:
    """話題順で取る。ページの最大いいねが閾値を下回ったら打ち切る。"""
    out: list[dict] = []
    for page in range(max_pages):
        params = {"p": query, "results": 40, "md": "h", "start": page * 40 + 1}
        data = get_json(f"{YAHOO}?{urllib.parse.urlencode(params)}")
        entries = (data or {}).get("timeline", {}).get("entry", [])
        if not entries:
            break
        out.extend(entries)
        if max(e.get("likesCount", 0) for e in entries) < min_likes:
            break
        time.sleep(1)
    return out


def photos(tw: dict) -> list[str]:
    return [p["url"] for p in (tw.get("media") or {}).get("photos", []) if p.get("url")]


def has_video(tw: dict) -> bool:
    return bool((tw.get("media") or {}).get("videos"))


def summarize(tw: dict) -> dict:
    a = tw.get("author") or {}
    return {
        "id": tw.get("id"),
        "url": f"https://x.com/{a.get('screen_name')}/status/{tw.get('id')}",
        "author": {"name": a.get("name"), "screenName": a.get("screen_name")},
        "createdAt": datetime.fromtimestamp(tw.get("created_timestamp", 0), JST).isoformat(),
        "text": tw.get("text", ""),
        "lang": tw.get("lang"),
        "likes": tw.get("likes", 0),
        "bookmarks": tw.get("bookmarks", 0),
        "retweets": tw.get("retweets", 0),
        "photos": photos(tw),
        "hasVideo": has_video(tw),
        "replyingTo": tw.get("replying_to_status"),
    }


def save_media(item: dict, media_dir: str | None, max_photos: int) -> None:
    item["photoFiles"] = []
    if not media_dir:
        return
    for i, url in enumerate(item["photos"][:max_photos]):
        ext = os.path.splitext(urllib.parse.urlparse(url).path)[1] or ".jpg"
        path = os.path.join(media_dir, f"{item['id']}_{i}{ext}")
        if download(url.split("?")[0] + "?name=medium", path):
            item["photoFiles"].append(path)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--seen", help="取り込み済みのポスト ID（1 行 1 件）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--media-dir")
    ap.add_argument("--until", help="期間の終わり（JST の ISO 形式）。省略で直近の開始時刻")
    args = ap.parse_args()

    with open(args.config, encoding="utf-8") as f:
        cfg = json.load(f)
    seen: set[str] = set()
    if args.seen and os.path.exists(args.seen):
        with open(args.seen, encoding="utf-8") as f:
            seen = {line.strip() for line in f if line.strip()}
    if args.media_dir:
        os.makedirs(args.media_dir, exist_ok=True)

    since, until = window(args.until, cfg["windowStartHour"])
    lo, hi = since.timestamp(), until.timestamp()
    stats = {"fetched": 0, "inWindow": 0, "passedLikes": 0, "japanese": 0, "notSeen": 0,
             "fxChecked": 0, "passedBookmarks": 0, "output": 0, "overflow": 0}

    # 1. Yahoo! で集めて、期間・いいね・日本語・取り込み済みで落とす
    pool: dict[str, dict] = {}
    for q in cfg["queries"]:
        for e in search(q, cfg["maxPages"], cfg["minLikes"]):
            stats["fetched"] += 1
            if e["id"] in pool or not (lo <= e.get("createdAt", 0) < hi):
                continue
            stats["inWindow"] += 1
            if e.get("likesCount", 0) < cfg["minLikes"]:
                continue
            stats["passedLikes"] += 1
            if not KANA.search(MARK.sub("", e.get("displayText", ""))):
                continue
            stats["japanese"] += 1
            if e["id"] in seen:
                continue
            stats["notSeen"] += 1
            pool[e["id"]] = e

    # 2. いいねの多い順に fxtwitter で確かめる
    ranked = sorted(pool.values(), key=lambda e: e.get("likesCount", 0), reverse=True)
    picked: list[dict] = []
    for e in ranked[: cfg["fxLimit"]]:
        data = get_json(FXTWITTER + e["id"])
        time.sleep(0.5)
        tw = (data or {}).get("tweet")
        if not tw:
            continue
        stats["fxChecked"] += 1
        if tw.get("bookmarks", 0) < cfg["minBookmarks"]:
            continue
        if tw.get("lang") not in (None, "ja", "qme", "zxx", "und") and not KANA.search(tw.get("text", "")):
            continue
        stats["passedBookmarks"] += 1
        item = summarize(tw)
        q = tw.get("quote")
        item["quote"] = summarize(q) if q else None
        picked.append(item)

    # 3. 上限で切る。引用でつながる候補には印を付ける（まとめるかは Claude が決める）
    picked.sort(key=lambda t: (t["likes"], t["bookmarks"]), reverse=True)
    out = picked[: cfg["maxCandidates"]]
    stats["overflow"] = len(picked) - len(out)
    ids = {t["id"] for t in out}
    for t in out:
        t["quotesCandidate"] = bool(t["quote"] and t["quote"]["id"] in ids)
        t["quoteSeen"] = bool(t["quote"] and t["quote"]["id"] in seen)
        save_media(t, args.media_dir, cfg["maxPhotos"])
        if t["quote"]:
            save_media(t["quote"], args.media_dir, cfg["maxPhotos"])
    stats["output"] = len(out)

    result = {"since": since.isoformat(), "until": until.isoformat(), "stats": stats, "candidates": out}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    log(json.dumps(stats, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
