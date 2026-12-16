#!/bin/bash
# LaunchAgent 등록(다시 실행하면 새 설정으로 교체). 예전 k-ant-daily 작업들은 내린다.
#   briefing  평일 07:30 장전 브리핑
#   youtube   평일 09:30·10:30 아침 방송 유튜버 요약을 더해 다시 만들기
set -eu
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
mkdir -p "$AGENTS"

for old in "$AGENTS"/com.yummyummyummy.k-ant-daily.*.plist; do
    [ -e "$old" ] || continue
    launchctl bootout "gui/$(id -u)" "$old" 2>/dev/null || true
    rm -f "$old"
done

for job in briefing youtube; do
    LABEL="com.yummyummyummy.k-ant-daily.$job"
    sed "s#__REPO__#$REPO#g" "$REPO/scripts/launchd/$LABEL.plist" > "$AGENTS/$LABEL.plist"
    launchctl bootstrap "gui/$(id -u)" "$AGENTS/$LABEL.plist"
    echo "등록: $LABEL"
    launchctl print "gui/$(id -u)/$LABEL" | grep -E "state|path" | head -3
done
