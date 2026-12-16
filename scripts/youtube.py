#!/usr/bin/env python3
"""유튜버 시황 영상 요약 → data/youtube/YYYY-MM-DD.json

1. channels.yml 의 채널 RSS 에서 최근 영상을 찾는다(아직 처리하지 않은 것만).
2. yt-dlp 로 한국어 자막(없으면 자동 자막)을 받는다.
3. 영상마다 `claude -p` 를 도구 없이 한 번 불러 .claude/commands/youtube.md 형식의 JSON 을 받는다.
4. 그날(KST) 파일에 쌓고, 처리한 영상은 data/youtube/seen.json 에 적어 다시 보지 않는다.
5. 그날 영상이 바뀐 유튜버마다 시각 카드를 다시 만든다(.claude/commands/youtube-channel.md
   → data/youtube/YYYY-MM-DD.channels.json). 카드는 자막이 아니라 영상 요약만 읽는다.

라이브 중이거나 자막이 아직 없는 영상은 건너뛰고 다음 실행 때 다시 본다.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
import yaml
import yt_dlp

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "youtube"
TMP = ROOT / ".tmp" / "yt"
KST = timezone(timedelta(hours=9))
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}

LOOKBACK = timedelta(hours=96)       # 주말·휴일을 넘겨도 놓치지 않게
NO_CAPTION_GIVE_UP = timedelta(hours=24)
MIN_DURATION = 180                   # 쇼츠는 뺀다
MAX_PER_RUN = 8
MAX_CHARS = 120_000                  # 두세 시간짜리 라이브도 대부분 들어간다
CHUNK_SEC = 30
CLAUDE_TIMEOUT = 600


def now() -> datetime:
    return datetime.now(KST)


def load_json(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def recent_videos(channel: dict) -> list[dict]:
    r = requests.get(f"https://www.youtube.com/feeds/videos.xml?channel_id={channel['id']}", timeout=15)
    r.raise_for_status()
    out = []
    for e in ET.fromstring(r.content).findall("a:entry", NS):
        published = datetime.fromisoformat(e.findtext("a:published", namespaces=NS)).astimezone(KST)
        out.append({
            "id": e.findtext("yt:videoId", namespaces=NS),
            "title": " ".join((e.findtext("a:title", namespaces=NS) or "").split()),
            "channel": channel["name"],
            "published": published.isoformat(timespec="minutes"),
        })
    return out


def fetch_captions(video_id: str) -> tuple[dict, Path | None]:
    """영상 정보와 자막 파일 경로. 자막이 없으면 경로는 None."""
    TMP.mkdir(parents=True, exist_ok=True)
    opts = {
        "skip_download": True,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": ["ko"],
        "subtitlesformat": "json3",
        "outtmpl": str(TMP / "%(id)s.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=True)
    path = TMP / f"{video_id}.ko.json3"
    return info, path if path.exists() else None


def transcript(path: Path) -> str:
    """json3 자막 → 30초 단위 `[mm:ss] 텍스트` 줄."""
    events = json.loads(path.read_text(encoding="utf-8")).get("events", [])
    lines, start, buf = [], None, []
    for ev in events:
        text = "".join(s.get("utf8", "") for s in ev.get("segs") or []).strip()
        if not text:
            continue
        t = ev.get("tStartMs", 0) // 1000
        if start is None:
            start = t
        if t - start >= CHUNK_SEC and buf:
            lines.append(f"[{start // 60:02d}:{start % 60:02d}] {' '.join(buf)}")
            start, buf = t, []
        buf.append(text)
    if buf:
        lines.append(f"[{start // 60:02d}:{start % 60:02d}] {' '.join(buf)}")
    text = "\n".join(" ".join(l.split()) for l in lines)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n(자막이 길어 여기서 잘랐다)"
    return text


def spec(name: str) -> str:
    """지시서에서 머리말(---)을 뗀 본문."""
    text = (ROOT / ".claude" / "commands" / f"{name}.md").read_text(encoding="utf-8")
    return re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)


def prompt_for(video: dict, info: dict, text: str) -> str:
    dur = info.get("duration") or 0
    return (
        f"{spec('youtube')}\n\n## 영상\n\n"
        f"- 채널: {video['channel']}\n- 제목: {video['title']}\n"
        f"- 올린 시각: {video['published']} (KST)\n- 길이: {dur // 60}분\n\n"
        f"## 자막\n\n{text}\n\n위 지시대로 JSON 객체 하나만 출력하라.\n"
    )


def ask_claude(prompt: str) -> dict:
    p = subprocess.run(
        ["claude", "-p", "--tools", "", "--no-session-persistence", "--output-format", "json"],
        input=prompt, capture_output=True, text=True, timeout=CLAUDE_TIMEOUT, cwd=ROOT,
    )
    if p.returncode != 0:
        raise RuntimeError(f"claude exit {p.returncode}: {(p.stderr or p.stdout)[:300]}")
    result = json.loads(p.stdout).get("result") or ""
    m = re.search(r"\{.*\}", result, re.S)
    if not m:
        raise ValueError(f"JSON 없음: {result[:200]}")
    return json.loads(m.group(0))


def as_t(v) -> int | None:
    return v if isinstance(v, int) and v >= 0 else None


def clean(s: dict) -> dict:
    """Claude 출력에서 쓸 칸만 남기고 모양을 맞춘다."""
    def items(key, fields):
        out = []
        for x in s.get(key) or []:
            if isinstance(x, dict):
                row = {f: str(x.get(f) or "").strip() for f in fields}
                row["t"] = as_t(x.get("t"))
                out.append(row)
        return out

    if not s.get("relevant"):
        return {"relevant": False, "skip_reason": str(s.get("skip_reason") or "")}
    if not s.get("gist") or not s.get("view"):
        raise ValueError("gist·view 가 비었다")
    return {
        "relevant": True,
        "gist": str(s["gist"]).strip(),
        "view": str(s["view"]).strip(),
        "levels": [r for r in items("levels", ("index", "kind", "value", "horizon")) if r["value"]],
        "sectors": [r for r in items("sectors", ("name", "stance", "why")) if r["name"]],
        "stocks": [r for r in items("stocks", ("name", "note")) if r["name"]],
        "stance": str(s.get("stance") or "").strip(),
        "caveats": str(s.get("caveats") or "").strip(),
    }


TONES = ("낙관", "중립", "신중", "비관")
CARD_FIELDS = ("gist", "view", "levels", "sectors", "stocks", "stance", "published", "title")


def channel_card(name: str, videos: list[dict]) -> dict:
    briefs = [{k: v.get(k) for k in CARD_FIELDS} for v in videos]
    prompt = (
        f"{spec('youtube-channel')}\n\n## 유튜버: {name}\n\n## 영상 요약 (최신순)\n\n"
        f"{json.dumps(briefs, ensure_ascii=False, indent=1)}\n\n위 지시대로 JSON 객체 하나만 출력하라.\n"
    )
    c = ask_claude(prompt)
    if not c.get("headline") or not c.get("summary"):
        raise ValueError("headline·summary 가 비었다")
    strs = lambda key, n: [str(x).strip() for x in (c.get(key) or []) if str(x).strip()][:n]
    return {
        "channel": name,
        "tone": c.get("tone") if c.get("tone") in TONES else "중립",
        "headline": str(c["headline"]).strip(),
        "summary": str(c["summary"]).strip(),
        "levels": [
            {f: str(x.get(f) or "").strip() for f in ("index", "kind", "value", "horizon")}
            for x in (c.get("levels") or []) if isinstance(x, dict) and x.get("value")
        ][:4],
        "watch": strs("watch", 4),
        "avoid": strs("avoid", 4),
        "action": str(c.get("action") or "").strip(),
        "videos": [v["id"] for v in videos],
    }


def update_cards(today: str, day: list[dict], order: list[str]) -> None:
    """영상 구성이 바뀐 유튜버만 카드를 다시 만든다. 실패하면 예전 카드를 둔다."""
    path = DATA / f"{today}.channels.json"
    cards: dict = load_json(path, {})
    for name in order:
        videos = [v for v in day if v["channel"] == name]  # day 는 최신순
        if not videos:
            continue
        if cards.get(name, {}).get("videos") == [v["id"] for v in videos]:
            continue
        try:
            cards[name] = channel_card(name, videos)
            print(f"# {name} 카드: [{cards[name]['tone']}] {cards[name]['headline']}")
        except Exception as e:  # noqa: BLE001 — 다음 실행 때 다시 시도
            print(f"! {name} 카드 실패: {str(e)[:300]}")
    if cards:
        save_json(path, cards)


def main() -> int:
    today = now().date().isoformat()
    channels = yaml.safe_load((ROOT / "channels.yml").read_text(encoding="utf-8")) or []
    seen_path, day_path = DATA / "seen.json", DATA / f"{today}.json"
    seen: dict = load_json(seen_path, {})
    day: list = load_json(day_path, [])

    def mark(vid: str, status: str, reason: str = "") -> None:
        seen[vid] = {"status": status, "at": now().isoformat(timespec="minutes"), **({"reason": reason} if reason else {})}

    # 받아 둔 자막 파일은 사흘 지나면 지운다.
    if TMP.exists():
        for f in TMP.iterdir():
            if time.time() - f.stat().st_mtime > 3 * 86400:
                f.unlink()

    candidates = []
    for ch in channels:
        try:
            vids = recent_videos(ch)
        except Exception as e:  # noqa: BLE001 — 한 채널이 실패해도 나머지는 본다
            print(f"! {ch['name']} RSS 실패: {e}")
            continue
        for v in vids:
            age = now() - datetime.fromisoformat(v["published"])
            if v["id"] in seen or age > LOOKBACK:
                continue
            if ch.get("skip_title") and re.search(ch["skip_title"], v["title"]):
                mark(v["id"], "skipped", "제목 제외 규칙")
                continue
            candidates.append({**v, "age": age})
    candidates.sort(key=lambda v: v["published"], reverse=True)
    print(f"새 영상 후보 {len(candidates)}개")

    added = 0
    for v in candidates:
        if added >= MAX_PER_RUN:
            print(f"한 번에 {MAX_PER_RUN}개까지 — 나머지는 다음 실행")
            break
        label = f"{v['channel']} · {v['title'][:40]}"
        try:
            info, path = fetch_captions(v["id"])
        except Exception as e:  # noqa: BLE001
            print(f"! {label}: 영상 정보 실패 {str(e)[:200]}")
            continue
        if info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
            print(f"- {label}: 라이브 중/예정 — 다음에")
            continue
        if (info.get("duration") or 0) < MIN_DURATION:
            mark(v["id"], "skipped", "짧은 영상")
            continue
        if path is None:
            if v["age"] > NO_CAPTION_GIVE_UP:
                mark(v["id"], "skipped", "자막 없음")
            print(f"- {label}: 자막 아직 없음")
            continue
        try:
            summary = clean(ask_claude(prompt_for(v, info, transcript(path))))
        except Exception as e:  # noqa: BLE001 — 다음 실행 때 다시 시도
            print(f"! {label}: 요약 실패 {str(e)[:300]}")
            continue
        if not summary["relevant"]:
            mark(v["id"], "skipped", summary["skip_reason"])
            print(f"- {label}: 시황 아님 ({summary['skip_reason']})")
            continue
        entry = {
            "id": v["id"], "channel": v["channel"], "title": v["title"],
            "url": f"https://www.youtube.com/watch?v={v['id']}",
            "published": v["published"], "duration": info.get("duration"),
            **{k: val for k, val in summary.items() if k != "relevant"},
        }
        day = [x for x in day if x["id"] != v["id"]] + [entry]
        mark(v["id"], "done", today)
        added += 1
        print(f"+ {label}: {entry['gist']}")
        time.sleep(1)

    # 오래된 기록은 정리한다(RSS 에서 이미 빠진 영상).
    cutoff = (now() - timedelta(days=30)).isoformat()
    seen = {k: x for k, x in seen.items() if x["at"] >= cutoff}
    save_json(seen_path, seen)
    if day:
        day.sort(key=lambda x: x["published"], reverse=True)
        save_json(day_path, day)
    print(f"요약 추가 {added}개 · 오늘 누적 {len(day)}개")
    update_cards(today, day, [ch["name"] for ch in channels])
    return 0


if __name__ == "__main__":
    sys.exit(main())
