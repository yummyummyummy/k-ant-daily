# k-ant-daily

평일 아침 07:30, 한국 장이 열리기 전에 읽는 **장전 브리핑** 한 장.
특정 종목 목록 없이, 시장 전체에서 오늘 눈여겨볼 뉴스·이슈를 사실과 출처 중심으로 정리한다.

https://yummyummyummy.github.io/k-ant-daily/

## 페이지 구성

칸마다 상단 탭으로 나뉜다(주소 끝 `#youtube` 처럼 탭을 바로 열 수 있다).

1. 오늘의 핵심 3줄
2. 시장 숫자: 미국 4대 지수, 코스피·코스닥, 원·달러, 미 국채 10년, WTI
3. 간밤 미국: 요약 + 거래대금·상승률 상위
4. 국내 직전 장: 요약, 투자자별 순매수, 거래대금·상승률 상위
5. 오늘 눈여겨볼 이슈 4~7개: 무슨 일 / 왜 중요 / 볼 것 + 출처
6. 유튜버들은 뭐라 했나: 맨 위에 유튜버별 시각 카드(분위기·한 줄 요지·레벨·주목/경계 업종·매매 태도), 아래에 유튜버별 영상 요약(썸네일·영상 링크, 언급한 레벨·업종·종목, 장면 시각 링크)
7. 업종·테마 흐름
8. 다가오는 일정: `events.yml` 의 거시 일정
9. 주요 뉴스 제목

## 만드는 방식

```
scripts/fetch.py        네이버 증권 공개 JSON + events.yml → .tmp/input.json   (숫자)
claude -p               .claude/commands/briefing.md 지시대로 → .tmp/briefing.json (글, 웹 검색 포함)
scripts/youtube.py      channels.yml 새 영상 → 자막(yt-dlp) → 영상마다 claude -p → data/youtube/YYYY-MM-DD.json
scripts/render.py       → docs/YYYY-MM-DD.html, index.html, archive.html
git commit + push       → GitHub Pages
```

- **숫자:** 수집한 값을 그대로 싣는다. Claude 는 글만 쓴다.
- **글 작성이 실패한 날:** 숫자와 뉴스 제목만으로 페이지를 만든다.
- **Claude 실행:** 이 맥에 로그인된 Claude Code(구독)를 비대화형(`claude -p`)으로 쓴다. API 키는 쓰지 않는다.
- **Claude 권한:** 읽기, 웹 검색, `.tmp/briefing.json`·`events.yml` 쓰기뿐이다. 커밋·푸시는 실행 스크립트가 한다.

## 유튜버 요약 (`channels.yml`)

- **영상 찾기:** 채널 RSS 에서 최근 4일 안에 올라온, 아직 처리하지 않은 영상을 고른다. 처리한 영상은 `data/youtube/seen.json` 에 남는다.
  - 제목이 `skip_title` 에 맞는 영상, 3분 미만 영상은 뺀다.
  - 라이브 중이거나 자막이 아직 없는 영상은 다음 실행 때 다시 본다.
- **요약:** 영상마다 `claude -p` 를 도구 없이 한 번 부른다(`.claude/commands/youtube.md`).
  - 시황과 무관한 영상은 이 단계에서 Claude 가 걸러 낸다.
  - 한 번에 최신 영상부터 8개까지 처리한다.
- **유튜버별 카드:** 그날 영상이 바뀐 유튜버만 영상 요약들을 묶어 `claude -p` 로 카드 한 장을 다시 만든다(`.claude/commands/youtube-channel.md` → `data/youtube/YYYY-MM-DD.channels.json`).
- **두 번 돈다:** 07:30 에는 전날 저녁 영상까지 들어간다. 09:30·10:30 에 아침 방송(알상무 당일전략 등)을 더해 오늘 페이지를 다시 만든다. 생방송은 끝난 뒤 처리 시간이 들쭉날쭉해 두 번 본다.
- **채널 추가:** `channels.yml` 에 이름과 채널 ID 를 적는다.

## 실행

```bash
scripts/launchd/install.sh                 # 평일 07:30 브리핑 · 09:30·10:30 유튜버 요약 자동 실행 등록 (최초 1회)
scripts/launchd/run-briefing.sh            # 지금 한 번 실행 (커밋·푸시까지)
scripts/launchd/run-briefing.sh youtube    # 유튜버 요약만 더해 오늘 페이지 다시 만들기
NO_PUSH=1 scripts/launchd/run-briefing.sh  # 시험 실행 (푸시 안 함)
```

로그는 `~/Library/Logs/k-ant-daily/` 에 남는다.

## 거시 일정 (`events.yml`)

시장 전체에 영향을 주는 확정 일정만 둔다(FOMC, 미 CPI·고용·PCE, 금통위, 만기일, 휴장일 등).
매일 실행 때 Claude 가 다음 두 가지를 한다. 직접 고쳐도 된다.
- 앞으로 6주 안의 확정 일정 추가(출처 URL 필수)
- 지난 일정의 `result` 채우기

사실 정리이며 투자 권유가 아니다.
