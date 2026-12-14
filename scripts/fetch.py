#!/usr/bin/env python3
"""장전 브리핑 재료 수집 → .tmp/input.json

출처는 네이버 증권 화면이 쓰는 공개 JSON 과 events.yml(거시 일정) 뿐이다.
지수·수급·순위 같은 숫자는 여기서 받은 값을 그대로 페이지에 싣는다 — Claude 는 글만 쓴다.
하나가 실패해도 나머지는 계속 모은다(실패한 칸은 errors 에 남김).
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
errors: list[str] = []


def get(url: str):
    for attempt in range(3):
        try:
            r = requests.get(url, headers={"User-Agent": UA}, timeout=15)
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa: BLE001 — 재시도 후 errors 로 넘긴다
            last = e
    raise RuntimeError(f"{url}: {last}")


def num(v) -> float | None:
    if v is None:
        return None
    s = re.sub(r"[^\d.\-]", "", str(v))
    try:
        return float(s)
    except ValueError:
        return None


def iso(d: str) -> str:
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}"


def signed(row: dict) -> float | None:
    """순위 목록의 등락률은 부호가 빠져 오는 경우가 있어 상승/하락 코드로 부호를 붙인다."""
    pct = num(row.get("fluctuationsRatio"))
    kind = (row.get("compareToPreviousPrice") or {}).get("name", "")
    if pct is not None and kind in ("FALLING", "LOWER_LIMIT"):
        pct = -abs(pct)
    return pct


def candles(kind: str, code: str) -> list[list]:
    d = get(f"https://api.stock.naver.com/chart/{kind}/index/{code}?periodType=dayCandle")
    return [
        [iso(p["localDate"]), p["openPrice"], p["highPrice"], p["lowPrice"], p["closePrice"]]
        for p in d["priceInfos"]
    ]


def index_entry(name: str, kind: str, code: str) -> dict:
    rows = candles(kind, code)
    last, prev = rows[-1], rows[-2]
    change = last[4] - prev[4]
    return {
        "name": name,
        "code": code,
        "date": last[0],
        "close": last[4],
        "change": round(change, 2),
        "pct": round(change / prev[4] * 100, 2),
        "ohlc": last[1:5],
        "closes": [r[4] for r in rows[-60:]],
    }


def safe(label: str, fn, default=None):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        errors.append(f"{label}: {e}")
        return default


# ── 국내 ─────────────────────────────────────────────────────────────
def kr_rank(sort: str, market: str, size: int) -> list[dict]:
    d = get(f"https://m.stock.naver.com/api/stocks/{sort}/{market}?page=1&pageSize={size}")
    out = []
    for s in d.get("stocks", []):
        if s.get("stockEndType") != "stock":  # ETF·ETN 제외
            continue
        out.append({
            "code": s["itemCode"],
            "name": s["stockName"],
            "market": market,
            "price": num(s.get("closePrice")),
            "pct": signed(s),
            "value_eok": round((num(s.get("accumulatedTradingValue")) or 0) / 100),  # 백만원 → 억원
        })
    return out


def kr_market(code: str, name: str) -> dict:
    entry = index_entry(name, "domestic", code)
    integ = safe(f"kr {code} integration", lambda: get(f"https://m.stock.naver.com/api/index/{code}/integration"), {})
    flow = integ.get("dealTrendInfo") or {}
    if flow.get("bizdate") and iso(flow["bizdate"]) == entry["date"]:
        entry["flows_eok"] = {
            "foreign": num(flow.get("foreignValue")),
            "institution": num(flow.get("institutionalValue")),
            "individual": num(flow.get("personalValue")),
        }
    for info in integ.get("totalInfos", []):
        if info.get("code") == "accumulatedTradingValue":
            entry["value_jo"] = round((num(info["value"]) or 0) / 1_000_000, 2)  # 백만원 → 조원
    ud = integ.get("upDownStockInfo") or {}
    if ud:
        entry["breadth"] = {k: int(num(ud.get(k)) or 0) for k in ("upperCount", "riseCount", "steadyCount", "fallCount", "lowerCount")}
    return entry


def kr_news(size: int = 30) -> list[dict]:
    d = get(f"https://m.stock.naver.com/front-api/news/category?category=mainnews&pageSize={size}&page=1")
    return [
        {
            "source": n.get("officeName", ""),
            "time": n.get("datetime", ""),
            "title": n.get("titleFull") or n.get("title", ""),
            "summary": (n.get("body") or "").strip(),
            "url": f"https://n.news.naver.com/mnews/article/{n['officeId']}/{n['articleId']}",
        }
        for n in d.get("result", [])
    ]


# ── 미국 ─────────────────────────────────────────────────────────────
def usd(v: str | None) -> float | None:
    """'66.3억 USD' · '1,234만 USD' → 달러."""
    if not v:
        return None
    m = re.match(r"([\d.,]+)\s*(조|억|만)?", v)
    if not m:
        return None
    unit = {"조": 1e12, "억": 1e8, "만": 1e4}.get(m.group(2) or "", 1)
    return float(m.group(1).replace(",", "")) * unit


def us_rank(exchange: str, sort: str, size: int) -> list[dict]:
    d = get(f"https://api.stock.naver.com/stock/exchange/{exchange}/{sort}?page=1&pageSize={size}")
    out = []
    for s in d.get("stocks", []):
        if s.get("stockEndType") != "stock":
            continue
        value = usd(s.get("accumulatedTradingValue"))
        out.append({
            "symbol": s.get("symbolCode"),
            "name": s.get("stockName"),
            "exchange": exchange,
            "industry": (s.get("industryCodeType") or {}).get("industryGroupKor"),
            "price": num(s.get("closePrice")),
            "pct": signed(s),
            "value_musd": round(value / 1e6, 1) if value else None,
        })
    return out


def market_index(category: str, code: str, label: str) -> dict:
    r = get(f"https://m.stock.naver.com/front-api/marketIndex/productDetail?category={category}&reutersCode={code}")["result"]
    return {
        "name": label,
        "close": num(r.get("closePrice")),
        "change": num(r.get("fluctuations")),
        "pct": num(r.get("fluctuationsRatio")),
        "at": r.get("localTradedAt"),
    }


# ── 일정 ─────────────────────────────────────────────────────────────
def upcoming_events(today: date, ahead: int = 14, behind: int = 3) -> list[dict]:
    data = yaml.safe_load((ROOT / "events.yml").read_text(encoding="utf-8")) or {}
    out = []
    for e in data.get("events", []):
        start = e.get("date") or (e.get("date_range") or [None])[0]
        end = (e.get("date_range") or [start])[-1]
        if not start:
            continue
        s, t = date.fromisoformat(str(start)), date.fromisoformat(str(end))
        if t >= today - timedelta(days=behind) and s <= today + timedelta(days=ahead):
            out.append({**e, "start": s.isoformat(), "end": t.isoformat()})
    return sorted(out, key=lambda e: (e["start"], -int(e.get("importance") or 0)))


def main() -> int:
    now = datetime.now(KST)
    today = now.date()
    data = {
        "generated_at": now.isoformat(timespec="seconds"),
        "date": today.isoformat(),
        "kr": {
            "indices": [x for x in (
                safe("kr KOSPI", lambda: kr_market("KOSPI", "코스피")),
                safe("kr KOSDAQ", lambda: kr_market("KOSDAQ", "코스닥")),
            ) if x],
            "gainers": safe("kr up", lambda: kr_rank("up", "KOSPI", 30) + kr_rank("up", "KOSDAQ", 30), []),
            "top_value": safe("kr value", lambda: kr_rank("priceTop", "KOSPI", 20) + kr_rank("priceTop", "KOSDAQ", 20), []),
            "news": safe("kr news", kr_news, []),
        },
        "us": {
            "indices": [x for x in (
                safe(f"us {c}", lambda c=c, n=n: index_entry(n, "foreign", c))
                for c, n in ((".INX", "S&P 500"), (".IXIC", "나스닥"), (".DJI", "다우"), (".SOX", "필라델피아 반도체"))
            ) if x],
            "gainers": safe("us up", lambda: us_rank("NASDAQ", "up", 30) + us_rank("NYSE", "up", 30), []),
            "top_value": safe("us value", lambda: us_rank("NASDAQ", "priceTop", 20) + us_rank("NYSE", "priceTop", 20), []),
        },
        "macro": [x for x in (
            safe("usdkrw", lambda: market_index("exchange", "FX_USDKRW", "원·달러 환율")),
            safe("us10y", lambda: market_index("bond", "US10YT%3DRR", "미 국채 10년")),
            safe("wti", lambda: market_index("energy", "CLcv1", "WTI")),
        ) if x],
        "events": safe("events", lambda: upcoming_events(today), []),
    }
    data["errors"] = errors
    out = ROOT / ".tmp" / "input.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    kr_dates = [i["date"] for i in data["kr"]["indices"]]
    us_dates = [i["date"] for i in data["us"]["indices"]]
    print(f"input.json: 국내 {kr_dates[:1]} 미국 {us_dates[:1]} 뉴스 {len(data['kr']['news'])} 일정 {len(data['events'])} 실패 {len(errors)}")
    for e in errors:
        print("  !", e)
    # 지수를 하나도 못 받았으면 브리핑을 만들 근거가 없다.
    return 0 if kr_dates or us_dates else 1


if __name__ == "__main__":
    sys.exit(main())
