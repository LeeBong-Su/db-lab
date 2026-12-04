#!/bin/bash
# undo_usage 를 반복 실행하는 세션을 5ms 간격으로 샘플링해 EVENT·STATE 분포를 본다
# 사용: sample.sh <runner 반복수> <샘플 수> <dbms_lock|dbms_session>
export ORACLE_SID=LAB; PW=$(cat /lab/work/.pw)
echo "##### sample runner=$1 samples=$2"
(sqlplus -s /nolog <<SQL
connect mon/"$PW"
@/lab/work/sql/runner.sql $1
SQL
) > /tmp/runner.out 2>&1 &
sqlplus -s / as sysdba <<SQL
@/lab/work/sql/sampler_$3.sql $2
SQL
wait; grep runner /tmp/runner.out
