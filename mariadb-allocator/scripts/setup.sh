#!/bin/bash
# setup.sh VER VOL — 테스트 이미지 빌드 + 데이터 볼륨 준비 (tcm 스키마 30만 행 + sysbench 8×10만 행)
#   예) scripts/setup.sh 10.11.7 tcm-data ; scripts/setup.sh 10.11.19 tcm-data-19
#   환경변수: SB(sysbench 실행 파일, 기본 sysbench), SB_LUA(oltp_read_write.lua 경로)
set -e
VER=$1; VOL=$2
[ -n "$VER" ] && [ -n "$VOL" ] || { echo "사용법: $0 VER VOLUME"; exit 1; }
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SB=${SB:-sysbench}
SB_LUA=${SB_LUA:-/usr/share/sysbench/oltp_read_write.lua}
[ -f "$ROOT/work/q_big_in.sql" ] || python3 "$ROOT/scripts/gen_queries.py"
docker build -q --build-arg VER="$VER" -t "mdb-alloc:$VER" "$ROOT/docker" >/dev/null
docker run --rm --entrypoint bash "mdb-alloc:$VER" -c 'mariadbd --version | grep -oE "Ver [^ ]+"; dpkg -l | awk "/libgoogle-perftools4|libjemalloc2/{print \$2, \$3}"'
if docker volume inspect "$VOL" >/dev/null 2>&1; then echo "볼륨 $VOL 이미 있음 -> 데이터 준비 생략"; exit 0; fi
docker volume create "$VOL" >/dev/null
C=setup-$VOL
docker rm -f "$C" >/dev/null 2>&1 || true
docker run -d --name "$C" -e MARIADB_ROOT_PASSWORD=password -v "$VOL":/var/lib/mysql -v "$ROOT/conf":/etc/mysql/conf.d:ro "mdb-alloc:$VER" >/dev/null
for i in $(seq 1 90); do docker exec "$C" mariadb -uroot -ppassword -e 'select 1' >/dev/null 2>&1 && break; sleep 2; done
docker exec -i "$C" mariadb -uroot -ppassword -e "create database tcm; use tcm;
create table t (id int primary key, c varchar(100), k int, pad char(60)) engine=innodb;
insert into t select seq, md5(seq), seq%1000, repeat('x',60) from seq_1_to_300000;
create table t2 (id int primary key, k int, v varchar(64)) engine=innodb;
insert into t2 select seq, seq%500, md5(seq) from seq_1_to_20000;
analyze table t, t2; create database sbtest;" >/dev/null
IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$C")
"$SB" "$SB_LUA" --db-driver=mysql --mysql-host="$IP" --mysql-port=3306 \
  --mysql-user=root --mysql-password=password --mysql-db=sbtest --tables=8 --table-size=100000 --threads=8 prepare >/dev/null
docker exec "$C" mariadb -uroot -ppassword -N -e "select concat('tcm.t=',count(*)) from tcm.t; select concat('sbtest tables=',count(*)) from information_schema.tables where table_schema='sbtest'"
docker rm -f "$C" >/dev/null
echo "볼륨 $VOL 준비 완료"
