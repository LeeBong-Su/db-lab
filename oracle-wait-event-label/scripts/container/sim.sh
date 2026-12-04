#!/bin/bash
# 분 단위 수집기 두 개가 같은 순간에 뜨는 상황 재현 (cron 등이 :00 에 수집기 여러 개를 동시에 실행하는 경우)
#   수집기 A: undo_usage → redo_status (문장마다 새 sqlplus 세션)
#   수집기 B: <waitevent sql> 로 Active 세션 이벤트 집계
# 사용: sim.sh <반복수> <waitevent_naive|waitevent_ash>
export ORACLE_SID=LAB; PW=$(cat /lab/work/.pw); N=$1; WE=$2; out=$(mktemp)
run_sql() { sqlplus -s /nolog <<SQL
connect mon/"$PW"
set head off feedback off pages 1000 lines 2000
@/lab/work/sql/$1.sql
exit
SQL
}
collector_a() { ps -ef | grep -c "ora_pmon_$ORACLE_SID" >/dev/null; run_sql undo_usage >/dev/null; run_sql redo_status >/dev/null; }
collector_b() { ps -ef | grep -c "ora_pmon_$ORACLE_SID" >/dev/null; run_sql "$WE"; }
for i in $(seq 1 "$N"); do
  collector_a &
  collector_b | sed '/^$/d' >> "$out"
  wait
  sleep 0.3
done
echo "##### sim $WE x$N (수집기 B 가 본 이벤트별 횟수, 세션 수 합)"
awk -F'|' '{c[$1]+=$2} END{for(k in c) printf "  %-32s %d\n", k, c[k]}' "$out" | sort -k2 -nr
rm -f "$out"
