#!/bin/bash
# 19.3 홈에 DB RU 하위 패치를 적용한다 (컨테이너 안 oracle 유저, 패치 zip 은 /patch 에 읽기 전용 마운트)
# 환경변수: RU_ZIP, OPATCH_ZIP, RU_SUB(zip 안의 DB RU 하위 패치 경로, 예: 39922757/39915792)
set -euo pipefail
: "${RU_ZIP:?}" "${OPATCH_ZIP:?}" "${RU_SUB:?}"
STAGE=/opt/oracle/stage
echo "[1] OPatch 교체 $(date +%T)"
[ -d "$ORACLE_HOME/OPatch.orig" ] || mv "$ORACLE_HOME/OPatch" "$ORACLE_HOME/OPatch.orig"
unzip -qo "/patch/$OPATCH_ZIP" -d "$ORACLE_HOME"
"$ORACLE_HOME/OPatch/opatch" version | sed -n 1p   # head 는 pipefail 에서 SIGPIPE(141)로 실패한다
echo "[2] DB RU 하위 패치만 압축 해제 $(date +%T)"
mkdir -p "$STAGE"
unzip -qo "/patch/$RU_ZIP" "$RU_SUB/*" -d "$STAGE"
cd "$STAGE/$RU_SUB"
grep -o '<patch_description>[^<]*' etc/config/inventory.xml | sed 's/<patch_description>/    /'
echo "[3] slim 이미지에서 지워진 jar 자리 채우기 $(date +%T)"
# Oracle docker-images slim 빌드는 assistants/dbua 를 지운다 → RU 의 jar action 이 CheckApplicable 에서 실패한다
J="$ORACLE_HOME/assistants/dbua/jlib"
if [ ! -f "$J/dbma.jar" ]; then mkdir -p "$J" /tmp/emptyjar && "$ORACLE_HOME/jdk/bin/jar" cf "$J/dbma.jar" -C /tmp/emptyjar .; echo "    빈 dbma.jar 생성"; fi
echo "[4] prereq $(date +%T)"
"$ORACLE_HOME/OPatch/opatch" prereq CheckApplicable -ph ./ | grep -E "Prereq|does not exist|Cannot"
"$ORACLE_HOME/OPatch/opatch" prereq CheckConflictAgainstOHWithDetail -ph ./ | grep -E "Prereq"
echo "[5] opatch apply $(date +%T)"
"$ORACLE_HOME/OPatch/opatch" apply -silent > /tmp/apply.log 2>&1 || { tail -30 /tmp/apply.log; echo "apply 실패 - 스테이지는 남겨 둔다"; exit 1; }
tail -6 /tmp/apply.log
"$ORACLE_HOME/OPatch/opatch" lspatches
rm -rf "$STAGE"
echo "[done] $(date +%T)"
