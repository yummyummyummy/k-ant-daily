#!/usr/bin/env python3
""".tmp/input.json(숫자) + .tmp/briefing.json(글) + data/youtube/(유튜버 요약) → docs/

- docs/YYYY-MM-DD.html  그날 브리핑
- docs/index.html       최신 브리핑(같은 내용)
- docs/archive.html     지난 브리핑 목록
- docs/reports.json     목록 데이터

briefing.json 이 없거나 깨졌으면 숫자·뉴스 제목만으로 페이지를 만든다(글 작성 실패 표시).
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
TMP = ROOT / ".tmp"
YOUTUBE = ROOT / "data" / "youtube"
REQUIRED = ("headline", "tldr", "us", "kr", "issues", "sectors")
WEEK = "월화수목금토일"


def load_briefing(today: str) -> tuple[dict | None, str | None]:
    path = TMP / "briefing.json"
    if not path.exists():
        return None, "briefing.json 없음"
    try:
        b = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return None, f"briefing.json 파싱 실패: {e}"
    missing = [k for k in REQUIRED if k not in b]
    if missing:
        return None, f"briefing.json 에 빠진 키: {', '.join(missing)}"
    if b.get("date") != today:
        return None, f"briefing.json 날짜({b.get('date')})가 오늘({today})과 다름"
    return b, None


def safe_url(u: str | None) -> str | None:
    return u if isinstance(u, str) and u.startswith(("https://", "http://")) else None


def label(d: str) -> str:
    x = date.fromisoformat(d)
    return f"{x.month}월 {x.day}일 ({WEEK[x.weekday()]})"


def sparkline(closes: list[float], w: int = 120, h: int = 32) -> str:
    if not closes or len(closes) < 2:
        return ""
    lo, hi = min(closes), max(closes)
    span = hi - lo or 1
    step = w / (len(closes) - 1)
    pts = " ".join(f"{i * step:.1f},{h - 2 - (c - lo) / span * (h - 4):.1f}" for i, c in enumerate(closes))
    return f'<svg viewBox="0 0 {w} {h}" preserveAspectRatio="none" aria-hidden="true"><polyline points="{pts}"/></svg>'


def fmt_num(v, digits: int = 2) -> str:
    if v is None:
        return "-"
    return f"{v:,.{digits}f}"


def signed(v, digits: int = 2, suffix: str = "") -> str:
    if v is None:
        return "-"
    return f"{'+' if v > 0 else ''}{v:,.{digits}f}{suffix}"


def direction(v) -> str:
    if v is None or v == 0:
        return "flat"
    return "up" if v > 0 else "down"


def timestamp(t) -> str:
    return f"{t // 60}:{t % 60:02d}" if isinstance(t, int) else ""


def load_youtube(today: str) -> list[dict]:
    """유튜버별 묶음: 최근 영상을 올린 유튜버부터, 각자 시각 카드(없으면 None)와 영상 목록."""
    path, cards_path = YOUTUBE / f"{today}.json", YOUTUBE / f"{today}.channels.json"
    videos = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    cards = json.loads(cards_path.read_text(encoding="utf-8")) if cards_path.exists() else {}
    groups: dict[str, dict] = {}
    for v in sorted(videos, key=lambda x: x["published"], reverse=True):
        g = groups.setdefault(v["channel"], {"name": v["channel"], "card": cards.get(v["channel"]), "videos": []})
        g["videos"].append(v)
    return list(groups.values())


def env() -> Environment:
    e = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(["html", "j2"]))
    e.filters.update(num=fmt_num, signed=signed, dir=direction, url=safe_url, label=label, ts=timestamp)
    e.globals["sparkline"] = sparkline
    return e


def main() -> int:
    data = json.loads((TMP / "input.json").read_text(encoding="utf-8"))
    today = data["date"]
    briefing, problem = load_briefing(today)
    if problem:
        print(f"! 글 없이 숫자만으로 만든다: {problem}")

    # 거래대금이 너무 작은 급등주는 빼고 보여 준다(국내 30억, 미국 2천만 달러 미만).
    kr_gainers = [s for s in data["kr"]["gainers"] if (s.get("value_eok") or 0) >= 30][:8]
    us_gainers = [s for s in data["us"]["gainers"] if (s.get("value_musd") or 0) >= 20][:8]
    kr_value = sorted(data["kr"]["top_value"], key=lambda s: -(s.get("value_eok") or 0))[:8]
    us_value = sorted(data["us"]["top_value"], key=lambda s: -(s.get("value_musd") or 0))[:8]
    notes = {n.get("date"): n.get("note") for n in (briefing or {}).get("calendar_notes", [])}
    events = [
        {**e, "note": notes.get(e["start"])}
        for e in data["events"]
    ]

    youtube = load_youtube(today)

    reports_path = DOCS / "reports.json"
    reports = json.loads(reports_path.read_text(encoding="utf-8")) if reports_path.exists() else []
    reports = [r for r in reports if r["date"] != today]
    reports.append({"date": today, "headline": (briefing or {}).get("headline") or "숫자 요약(글 작성 실패)"})
    reports.sort(key=lambda r: r["date"], reverse=True)

    ctx = dict(
        d=data, b=briefing, problem=problem, today=today,
        kr_gainers=kr_gainers, us_gainers=us_gainers, kr_value=kr_value, us_value=us_value,
        events=events, news=data["kr"]["news"][:10], reports=reports,
        youtube=youtube,
    )
    e = env()
    page = e.get_template("briefing.html.j2").render(**ctx)
    DOCS.mkdir(exist_ok=True)
    (DOCS / f"{today}.html").write_text(page, encoding="utf-8")
    if reports[0]["date"] == today:
        (DOCS / "index.html").write_text(page, encoding="utf-8")
    (DOCS / "archive.html").write_text(e.get_template("archive.html.j2").render(reports=reports), encoding="utf-8")
    reports_path.write_text(json.dumps(reports, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"docs/{today}.html ({'글 포함' if briefing else '숫자만'}) · 유튜버 {len(youtube)}명 {sum(len(g['videos']) for g in youtube)}편 · 목록 {len(reports)}건")
    return 0 if briefing else 2


if __name__ == "__main__":
    sys.exit(main())
