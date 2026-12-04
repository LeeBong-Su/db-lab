#!/bin/bash
# non-CDB 'LAB' 생성 + 데이터파일 22개 구성 + 비SYS 모니터링 계정 MON + 언두 익스텐트 만들기
# 사용: createdb.sh <12|19>
set -euo pipefail
VER=$1
export ORACLE_SID=LAB
PW=$(cat /lab/work/.pw)
D=/opt/oracle/oradata/LAB
if [ "$VER" = "19" ]; then MEM="-memoryMgmtType AUTO_SGA -totalMemory 3072"; else MEM="-automaticMemoryManagement false -totalMemory 3072"; fi
echo "[dbca] $(date +%T)"
dbca -silent -createDatabase -templateName General_Purpose.dbc -gdbName LAB -sid LAB \
  -createAsContainerDatabase false -characterSet AL32UTF8 -nationalCharacterSet AL16UTF16 \
  -sysPassword "$PW" -systemPassword "$PW" -datafileDestination /opt/oracle/oradata -storageType FS \
  $MEM -emConfiguration NONE -initParams "audit_trail=none,filesystemio_options=none,db_files=200" 2>&1 \
  | grep -vi password | grep -E "complete|fail|error|ORA-" | tail -5
echo "[post] $(date +%T)"
sqlplus -s / as sysdba <<SQL
set feedback off lines 200
whenever sqlerror exit failure
create tablespace APP_DATA   datafile '$D/app_data01.dbf'   size 20m autoextend on next 10m maxsize 10g;
create tablespace APP_INDEX  datafile '$D/app_index01.dbf'  size 20m autoextend on next 10m maxsize 10g;
create tablespace APP2_DATA  datafile '$D/app2_data01.dbf'  size 20m autoextend on next 10m maxsize 10g;
create tablespace APP2_INDEX datafile '$D/app2_index01.dbf' size 20m autoextend on next 10m maxsize 10g;
create tablespace MON_TS     datafile '$D/mon_ts01.dbf'     size 20m autoextend on next 10m maxsize 7g;
begin
  for i in 2..7 loop execute immediate 'alter tablespace APP_DATA add datafile ''$D/app_data0'||i||'.dbf'' size 20m autoextend on next 10m maxsize 10g'; end loop;
  for i in 2..3 loop execute immediate 'alter tablespace APP_INDEX add datafile ''$D/app_index0'||i||'.dbf'' size 20m autoextend on next 10m maxsize 10g'; end loop;
  for i in 2..5 loop execute immediate 'alter tablespace APP2_DATA add datafile ''$D/app2_data0'||i||'.dbf'' size 20m autoextend on next 10m maxsize 10g'; end loop;
  execute immediate 'alter tablespace APP2_INDEX add datafile ''$D/app2_index02.dbf'' size 20m autoextend on next 10m maxsize 10g';
end;
/
create user mon identified by "$PW" default tablespace MON_TS quota unlimited on MON_TS;
grant create session, select any dictionary, create table, alter session to mon;
create table mon.t_undo tablespace MON_TS as select level id, rpad('x',200,'x') pad from dual connect by level <= 200000;
begin for i in 1..20 loop update mon.t_undo set pad = rpad(to_char(i),200,'y'); commit; end loop; end;
/
set heading on
select (select count(*) from dba_data_files) datafiles, (select count(*) from dba_undo_extents) undo_extents,
       (select version from v\$instance) version from dual;
select patch_id, action, status from dba_registry_sqlpatch order by action_time;
SQL
echo "[done] $(date +%T)"
