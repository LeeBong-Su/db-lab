#!/bin/bash
# 실행당 control file sequential read 횟수·시간 (문장마다 새 세션, 비SYS 계정 MON)
# 사용: measure.sh <라벨> [plan]
export ORACLE_SID=LAB; PW=$(cat /lab/work/.pw)
echo "##### $1"
sqlplus -s / as sysdba <<SQL
set lines 200 pages 100 feedback off
col table_name for a10
select table_name, num_rows, to_char(last_analyzed,'YYYY-MM-DD HH24:MI') analyzed from dba_tab_statistics
 where owner='SYS' and table_name in ('X\$KCCFE','X\$KCCFN','X\$KTFBUE','X\$KCCLE','X\$KCCRT','X\$KTFBHC') order by 1;
select name, value from v\$parameter where name='filesystemio_options';
SQL
for k in undo_usage undo_part_datafiles undo_part_extents redo_status; do
  sqlplus -s /nolog <<SQL
connect mon/"$PW"
@/lab/work/sql/loop_$k.sql
SQL
done
if [ "${2:-}" = "plan" ]; then
  for k in undo_usage redo_status; do
    echo "----- plan $k"
    sqlplus -s /nolog <<SQL
connect mon/"$PW"
@/lab/work/sql/plan_$k.sql
SQL
  done
fi
