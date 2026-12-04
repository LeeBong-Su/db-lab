#!/usr/bin/env bash
# Oracle 12.2.0.1 vs 19c(RU) 대기 이벤트 이름표 재현 - 호스트에서 실행
#
#   scripts/run.sh patch19            # 19.3 이미지 + DB RU → $IMG19 이미지 만들기
#   scripts/run.sh up <122|19>        # 컨테이너 기동 (--init 필수)
#   scripts/run.sh createdb <122|19>  # non-CDB LAB 생성
#   scripts/run.sh bench <122|19>     # 측정 전부 → results/*.log
#   scripts/run.sh all <122|19>       # up + createdb + bench
#   scripts/run.sh sim <122|19>       # 동시 기동 재현만 다시 (N_SIM, 기본 100)
#   scripts/run.sh down <122|19>      # 컨테이너 삭제
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(dirname "$HERE")
RES=${RES:-$ROOT/results}
IMG122=${IMG122:-datagrip/oracle:12.2.0.1-se2-directio}
IMG19_BASE=${IMG19_BASE:-doctorkirk/oracle-19c:19.3}
IMG19=${IMG19:-oralab:19.33}
PATCH_DIR=${PATCH_DIR:-/mnt/c}                          # MOS 에서 받은 zip 이 있는 곳
RU_ZIP=${RU_ZIP:-p39922757_190000_Linux-x86-64.zip}     # 19.33 GI RU 묶음
OPATCH_ZIP=${OPATCH_ZIP:-p6880880_190000_Linux-x86-64.zip}
RU_SUB=${RU_SUB:-39922757/39915792}                     # 묶음 안의 Database Release Update 하위 패치
N_SIM=${N_SIM:-100}

name() { echo "oralab$1"; }
img()  { [ "$1" = "122" ] && echo "$IMG122" || echo "$IMG19"; }
dbver(){ [ "$1" = "122" ] && echo 12 || echo 19; }
sleepfn(){ [ "$1" = "122" ] && echo dbms_lock || echo dbms_session; }
ex()   { docker exec "$(name "$1")" "${@:2}"; }

prep() {
  mkdir -p "$ROOT/work" "$RES"
  [ -f "$ROOT/work/.pw" ] || { openssl rand -hex 12 > "$ROOT/work/.pw"; chmod 644 "$ROOT/work/.pw"; }
  python3 "$HERE/gen_sql.py" >/dev/null
}

case "${1:-}" in
  patch19)
    prep
    docker rm -f oralab-patch >/dev/null 2>&1 || true
    docker run -d --init --name oralab-patch --entrypoint sleep -v "$PATCH_DIR":/patch:ro -v "$ROOT":/lab "$IMG19_BASE" infinity >/dev/null
    docker exec -e RU_ZIP="$RU_ZIP" -e OPATCH_ZIP="$OPATCH_ZIP" -e RU_SUB="$RU_SUB" oralab-patch /lab/scripts/container/patch_home.sh | tee "$RES/patch19.log"
    docker stop oralab-patch >/dev/null
    docker commit --change 'ENTRYPOINT []' --change 'CMD ["/bin/sh","-c","exec $ORACLE_BASE/$RUN_FILE"]' oralab-patch "$IMG19" >/dev/null
    docker rm oralab-patch >/dev/null
    echo "image $IMG19 ready" ;;
  up)
    prep
    docker rm -f "$(name "$2")" >/dev/null 2>&1 || true
    # --init: PID 1 이 좀비를 거둬야 dbca 의 인스턴스 재기동이 ORA-600 [ksb_shut_detached_process3] 없이 끝난다
    docker run -d --init --shm-size=2g --name "$(name "$2")" --entrypoint sleep -v "$ROOT":/lab "$(img "$2")" infinity >/dev/null
    ex "$2" bash -c '$ORACLE_HOME/OPatch/opatch lspatches | grep -v succeeded' ;;
  createdb)
    prep; ex "$2" /lab/scripts/container/createdb.sh "$(dbver "$2")" | tee "$RES/createdb_$2.log" ;;
  bench)
    prep
    ex "$2" /lab/scripts/container/measure.sh "$2 S0 (생성 직후, fixed stats 없음)" plan > "$RES/measure_$2_s0.log"
    ex "$2" bash -c 'ORACLE_SID=LAB sqlplus -s / as sysdba <<<"exec dbms_stats.gather_fixed_objects_stats
alter system flush shared_pool;"' >/dev/null
    ex "$2" /lab/scripts/container/measure.sh "$2 S2 (gather_fixed_objects_stats 후)" plan > "$RES/measure_$2_s2.log"
    ex "$2" /lab/scripts/container/sim.sh "$N_SIM" waitevent_naive > "$RES/sim_$2_naive.log"
    ex "$2" /lab/scripts/container/sim.sh "$N_SIM" waitevent_ash   > "$RES/sim_$2_ash.log"
    ex "$2" /lab/scripts/container/sample.sh 20000 3000 "$(sleepfn "$2")" > "$RES/sample_$2.log"
    ex "$2" /lab/scripts/container/trace.sh > "$RES/trace_$2.log"
    grep -h -E "cfsr/exec|^#####|^  [A-Za-z]" "$RES"/measure_$2_s0.log "$RES"/sim_$2_*.log | sed -n "1,40p" ;;
  sim)
    # 동시 기동 재현만 다시 (다른 무거운 작업이 없을 때 돌린다 - 타이밍이 겹쳐야 잡히는 측정이라 부하에 흔들린다)
    prep
    for k in waitevent_naive waitevent_ash; do
      ex "$2" /lab/scripts/container/sim.sh "$N_SIM" "$k" > "$RES/sim_$2_${k#waitevent_}.log"
      cat "$RES/sim_$2_${k#waitevent_}.log"
    done ;;
  all)   "$0" up "$2"; "$0" createdb "$2"; "$0" bench "$2" ;;
  down)  docker rm -f -v "$(name "$2")" ;;
  *) sed -n '2,10p' "$0"; exit 1 ;;
esac
