#!/bin/bash
# 평일 장전 브리핑.
#   run-briefing.sh          07:30 — 수집 → Claude 글쓰기 → 유튜버 요약 → 렌더 → 커밋·푸시
#   run-briefing.sh youtube  09:30·10:30 — 아침 방송까지 유튜버 요약만 더해 오늘 페이지를 다시 만든다
# launchd 에서 돌 때는 로그 파일로, 터미널에서 직접 돌리면 화면으로 출력한다.
# NO_PUSH=1 이면 커밋·푸시를 건너뛴다(시험용).
set -u

MODE="${1:-briefing}"
case "$MODE" in briefing|youtube) ;; *) echo "사용법: $0 [briefing|youtube]"; exit 64 ;; esac

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
LOG_DIR="$HOME/Library/Logs/k-ant-daily"
mkdir -p "$LOG_DIR"
if [ ! -t 1 ]; then
    exec >"$LOG_DIR/$MODE-$(date +%Y-%m-%d_%H%M%S).log" 2>&1
fi
echo "=== k-ant-daily $MODE @ $(date) ==="

# launchd 는 셸 PATH 를 물려받지 않는다. claude 는 Homebrew 경로에 있다.
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
cd "$REPO" || exit 1
TODAY="$(TZ=Asia/Seoul date +%F)"

git pull --ff-only -q origin main || echo "! git pull 실패 — 로컬 상태로 진행"
[ -x .venv/bin/python ] || python3 -m venv .venv
# yt-dlp 는 유튜브가 바뀔 때마다 고쳐지므로 매번 최신으로 올린다.
.venv/bin/python -m pip install -q -U -r requirements.txt

if [ "$MODE" = "briefing" ]; then
    .venv/bin/python scripts/fetch.py || { echo "FATAL: 수집 실패"; exit 1; }

    # Claude 는 글(.tmp/briefing.json)과 거시 일정(events.yml)만 쓴다. git·셸 권한은 주지 않는다.
    rm -f .tmp/briefing.json
    # 지시서 머리말(---)은 떼고, 프롬프트는 표준입력으로 넘긴다("---"로 시작하면 옵션으로 읽힌다).
    {
        awk 'NR==1 && /^---$/ {f=1; next} f && /^---$/ {f=0; next} !f' .claude/commands/briefing.md
        printf '\n위 지시대로 오늘 브리핑을 작성하라. 사람에게 묻지 말고 끝까지 진행한다.\n'
    } | claude -p \
        --allowedTools "Read" "Glob" "Grep" "WebSearch" "WebFetch" "Edit(./.tmp/briefing.json)" "Write(./.tmp/briefing.json)" "Edit(./events.yml)" \
        --output-format json > .tmp/claude-result.json
    echo "claude exit $? · $(.venv/bin/python -c 'import json;d=json.load(open(".tmp/claude-result.json"));print(d.get("subtype"),"turns",d.get("num_turns"),"·",(d.get("result") or "")[:200].replace("\n"," "))' 2>&1)"
elif ! grep -q "\"date\": \"$TODAY\"" .tmp/input.json 2>/dev/null; then
    # 07:30 수집이 없을 때 지금 수집하면 장중 숫자가 섞인다. 요약만 쌓아 두고 다음 렌더 때 싣는다.
    NO_RENDER=1
    echo "! 오늘 07:30 수집 자료가 없다 — 유튜버 요약만 저장하고 페이지는 다시 만들지 않는다"
fi

# 유튜버 요약은 실패해도 브리핑은 그대로 낸다.
.venv/bin/python scripts/youtube.py || echo "! 유튜버 요약 실패"

RENDER=0
if [ "${NO_RENDER:-0}" != "1" ]; then
    # 글이 없거나 깨졌어도 숫자만으로 페이지를 만든다(렌더 exit 2).
    .venv/bin/python scripts/render.py
    RENDER=$?
    [ $RENDER -le 2 ] || { echo "FATAL: 렌더 실패"; exit 1; }
fi

if [ "${NO_PUSH:-0}" = "1" ]; then
    echo "NO_PUSH=1 — 커밋·푸시 생략"
    exit 0
fi
git add docs events.yml data
if [ "$MODE" = "briefing" ]; then
    MSG="briefing: $TODAY$([ $RENDER -eq 2 ] && echo ' (숫자만)')"
else
    MSG="youtube: $TODAY"
fi
git commit -q -m "$MSG" || echo "변경 없음"
git push -q origin main && echo "푸시 완료" || { echo "FATAL: 푸시 실패"; exit 1; }
echo "=== 끝 @ $(date) ==="
