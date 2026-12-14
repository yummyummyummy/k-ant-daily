---
description: 장전 브리핑 글쓰기 — .tmp/input.json 을 읽고 .tmp/briefing.json 을 쓴다
---

# 장전 브리핑 작성

매일 07:30 KST, 한국 장이 열리기 전에 읽는 브리핑이다. 특정 종목 목록은 없다.
**시장 전체에서 오늘 눈여겨볼 뉴스·이슈**를 사실과 출처 중심으로 정리한다.

이 작업에서 할 일은 두 가지뿐이다. 렌더링·커밋·푸시는 실행 스크립트가 한다.
1. `.tmp/briefing.json` 쓰기
2. `events.yml` 거시 일정 손보기

## 입력

`.tmp/input.json` (`scripts/fetch.py` 가 방금 만든 것)
- `us.indices`: 간밤 미국 지수 4개(S&P 500·나스닥·다우·필라델피아 반도체). `date` 는 미국 거래일이다.
- `us.gainers`, `us.top_value`: 나스닥·NYSE 상승률 상위·거래대금 상위. 업종(`industry`)이 붙어 있다.
- `kr.indices`: 직전 국내 거래일 코스피·코스닥. 수급(`flows_eok`, 억원)·거래대금(`value_jo`, 조원)·등락 종목 수(`breadth`) 포함.
- `kr.gainers`, `kr.top_value`: 국내 상승률·거래대금 상위(`value_eok`, 억원).
- `kr.news`: 네이버 증권 주요 뉴스 30건(제목·요약·URL).
- `macro`: 원·달러, 미 국채 10년, WTI.
- `events`: `events.yml` 에서 고른 최근 3일~앞으로 14일 거시 일정.
- `errors`: 수집에 실패한 칸. 비어 있지 않으면 그 칸은 없는 것으로 보고 쓴다.

## 조사

- 숫자만 보고 이유를 지어내지 않는다. 큰 움직임(지수, 업종, 거래대금 상위 종목의 큰 등락)은 **이유를 웹 검색으로 확인**한다.
  미국은 영문 기사(Reuters·AP·CNBC·WSJ 등), 국내는 `kr.news` 와 연합·한경 등에서 찾는다.
- 출처는 1차 보도나 공식 자료를 우선한다.
  - 언론: Reuters·AP·Bloomberg·WSJ·CNBC·연합·한경·매경 등
  - 공식 자료: 기업 IR, 연준·BLS·관세청 등
  - 요약·집계 사이트(종목 등락 이유를 모아 쓰는 곳, 커뮤니티)는 1차 출처를 찾지 못했을 때만 쓴다.
- 웹 검색은 15회 안쪽으로 한다. 이유를 확인하지 못하면 "이유는 확인되지 않았다"고 쓴다.

## 출력: `.tmp/briefing.json`

```json
{
  "date": "YYYY-MM-DD",
  "headline": "오늘 브리핑 한 줄 제목 (40자 안쪽)",
  "tldr": ["핵심 1", "핵심 2", "핵심 3"],
  "us": {
    "summary": "간밤 미국 장 2~4문장",
    "points": [{"title": "...", "body": "...", "sources": [{"label": "Reuters", "url": "https://..."}]}]
  },
  "kr": {
    "summary": "직전 국내 장 2~4문장 (수급·업종 흐름 포함)",
    "points": [{"title": "...", "body": "...", "sources": [...]}]
  },
  "issues": [
    {
      "title": "이슈 제목",
      "what": "무슨 일이 있었나 (사실)",
      "why": "왜 시장에 중요한가",
      "watch": "오늘·이번 주 무엇을 확인하면 되나",
      "tags": ["반도체", "환율"],
      "sources": [{"label": "...", "url": "https://..."}]
    }
  ],
  "sectors": [
    {"name": "반도체", "direction": "up", "body": "...", "names": ["SK하이닉스", "MU"]}
  ],
  "calendar_notes": [{"date": "YYYY-MM-DD", "note": "이 일정에서 볼 점 한 줄"}]
}
```

- `date` 는 오늘 KST 날짜(`input.json` 의 `date`)다.
- 분량:
  - `tldr` 3개
  - `us.points`·`kr.points` 각 1~3개
  - `issues` 4~7개(가장 중요한 것부터)
  - `sectors` 2~5개(`direction` 은 `up`·`down`·`mixed`)
  - `calendar_notes` 는 `events` 중 짚을 만한 것만
- 모든 이슈·포인트에 출처를 단다. URL 은 `input.json` 에 있거나 실제로 열어 본 것만 쓴다. **URL 을 만들어 내지 않는다.**
- 숫자는 `input.json` 이나 출처에 있는 것만 쓴다. 지수·수급 수치는 페이지에 표로 따로 나가므로, 글에서는 해석에 필요한 만큼만 쓴다.

## 문체

- 자연스러운 한국어 평서체("~했다", "~이다"). 영어 키 이름을 글에 노출하지 않는다.
- **종목 추천, 매수·매도 의견, 목표가, "전망된다/기대된다" 같은 예측 표현은 쓰지 않는다.**
  "~을 확인할 필요가 있다", "~가 변수다"처럼 확인할 거리로 쓴다.
- 과장·감탄 없이 담백하게 쓴다.

## `events.yml` 손보기

시장 전체에 영향을 주는 **확정 일정만** 둔다. 종목별 일정(개별 기업 학회·임상)은 넣지 않는다.
- **추가:** 앞으로 6주 안의 확정 일정 중 빠진 것을 넣는다. 공식 출처 URL 이 있어야 한다.
  - FOMC, 미 CPI·PPI·고용보고서·PCE
  - 한은 금통위, 한국 수출입동향
  - 선물·옵션 동시만기, KRX 휴장일, MSCI 정기변경
  - 시장 전체를 움직이는 초대형 실적(엔비디아 등)
- **결과 채우기:** 이미 지난 일정 중 `result` 가 비어 있으면 실제 결과를 확인해 채운다.

  ```yaml
  result:
    outcome: positive | negative | neutral | asexpected
    summary: "사실 + 시장 반응 1~2줄"
    filled_at: "YYYY-MM-DD"
  ```

- 형식은 기존 항목을 따른다: `date` 또는 `date_range`, `category`(macro·holiday·earnings·other), `title`, `description`, `source`, `importance`(1~3).
- 날짜가 확정되지 않았으면 넣지 않는다.

## 마지막 확인

`.tmp/briefing.json` 이 올바른 JSON 인지 직접 다시 읽어 확인한다. 위 키가 모두 있어야 한다.
