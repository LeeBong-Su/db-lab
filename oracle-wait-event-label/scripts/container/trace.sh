#!/bin/bash
# 새 세션에서 undo_usage 1회: v$session_event 요약 + 10046 트레이스의 WAIT 순서
export ORACLE_SID=LAB; PW=$(cat /lab/work/.pw)
echo "##### v\$session_event (새 세션, undo_usage 1회)"
sqlplus -s /nolog <<SQL | grep -vE "^\s*$|^UNDOTBS1|^A\.TABLESPACE"
connect mon/"$PW"
@/lab/work/sql/sessev.sql
SQL
f=$(sqlplus -s /nolog <<SQL | grep -o "^TRACE=/.*" | cut -d= -f2 | tail -1
connect mon/"$PW"
@/lab/work/sql/trace.sql
SQL
)
cur=$(awk '/^PARSING IN CURSOR/{c=$4; d=($0 ~ / dep=0 /); b=1; next} /^END OF STMT/{b=0} b && d && /dba_undo_extents/{print c; exit}' "$f")
echo "##### 10046 WAIT 순서 (undo_usage 커서 PARSING ~ CLOSE, 연속 같은 이벤트는 묶음)"
awk -v c="$cur" '
  $0 ~ "^PARSING IN CURSOR "c" " && / dep=0 / && !done {on=1; getline; while ($0 !~ /^END OF STMT/) getline; next}
  on && $0 ~ "^CLOSE "c":" {on=0; done=1; next}
  on && $0 ~ "^(PARSE|EXEC|FETCH) "c":" {print "  ["$1"]"; next}
  on && $0 ~ "^WAIT "c":" {match($0,/nam=\x27[^\x27]*/); print "  WAIT "substr($0,RSTART+5,RLENGTH-5)}
' "$f" | uniq -c
