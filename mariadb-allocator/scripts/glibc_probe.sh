#!/bin/bash
# glibc_probe.sh [ENV=VAL ...] — glibc 아레나 내부를 디버그 심볼로 들여다보는 검증 실행(측정용 아님)
#   디버그 이미지(docker/Dockerfile.dbg, libc6-dbg 포함)로 띄우고, bench.py와 같은 고부하 뒤 → glarenas.gdb → malloc_trim → glarenas.gdb
#   이미지: docker build --build-arg VER=10.11.7 -f docker/Dockerfile.dbg -t mdb-alloc-dbg:10.11.7 docker/
#   확인할 것: (1) 동적 임계값이 얼마까지 올랐나 (2) malloc_trim 뒤 남는 RSS가 스레드 아레나 꼭대기 합과 맞나
#   사용: scripts/glibc_probe.sh                       # glibc 기본값
#         scripts/glibc_probe.sh MALLOC_ARENA_MAX=4
set -e
cd "$(dirname "$0")/.."
ROOT=$PWD; C=mdb-glibc-probe; VOL=${BENCH_VOL:-tcm-data}; IMAGE=${PROBE_IMAGE:-mdb-alloc-dbg:10.11.7}
E=""; for e in "$@"; do E="$E -e $e"; done
docker rm -f $C >/dev/null 2>&1 || true
docker run -d --name $C --cap-add=SYS_PTRACE --security-opt seccomp=unconfined -e MARIADB_ROOT_PASSWORD=password $E \
  -v $VOL:/var/lib/mysql -v $ROOT/conf:/etc/mysql/conf.d:ro -v $ROOT:/t:ro $IMAGE >/dev/null
for i in $(seq 1 90); do docker exec $C mariadb -uroot -ppassword -e 'select 1' >/dev/null 2>&1 && break; sleep 1; done
# 실행 중인 libc와 디버그 심볼 버전이 같아야 한다(다르면 gdb가 엉뚱한 주소를 읽고 부른다)
V=$(docker exec $C dpkg-query -W -f '${Version} ${db:Status-Abbrev}\n' libc6 libc6-dbg | awk '{print $1}' | sort -u)
[ "$(echo "$V" | wc -l)" = 1 ] || { echo "libc6 / libc6-dbg 버전 불일치: $V"; docker rm -f $C >/dev/null; exit 1; }
HP0=$(docker inspect -f '{{.State.Pid}}' $C)
grep -q 'libc.so.6 (deleted)' /proc/$HP0/maps && { echo "실행 중 libc가 교체됨 → 중단"; docker rm -f $C >/dev/null; exit 1; }
echo "libc6 = libc6-dbg = $V"
HP=$(docker inspect -f '{{.State.Pid}}' $C)
anon() {  # 버퍼풀(dd) 제외 익명 RSS (MiB) — bench.py smaps_split과 같은 기준
  awk '/^[0-9a-f]+-[0-9a-f]+ /{n=$6} /^Rss:/{r=$2} /^VmFlags:/{if((n==""||n~/^\[heap\]/||n~/^\[stack/) && $0!~/ dd/) s+=r} END{printf "%.1f", s/1024}' /proc/$HP/smaps
}
probe() { docker exec $C timeout 120 gdb -p 1 -batch -q -nx -x /t/scripts/gdb/glarenas.gdb 2>&1 | grep -E '^(mmap_threshold|arenas)='; }
echo "env: $* | malloc=$(docker exec $C mariadb -uroot -ppassword -N -e 'select @@version_malloc_library')"
echo "[기동 직후] anon_nonbp=$(anon) MiB"; probe
docker exec $C bash /t/scripts/load.sh 60 60 q_big_in.sql q_big_instr.sql >/dev/null
sleep 10
echo "[고부하 10초 뒤] anon_nonbp=$(anon) MiB"; probe
T0=$(date +%s.%N)
docker exec $C timeout 120 gdb -p 1 -batch -q -nx --readnever -x /t/scripts/gdb/gltrim.gdb 2>&1 | grep -E 'malloc_trim=|SIG|Error' || true
echo "trim_sec=$(awk "BEGIN{printf \"%.2f\", $(date +%s.%N) - $T0}")"
echo "[malloc_trim 뒤] anon_nonbp=$(anon) MiB"; probe
docker rm -f $C >/dev/null
