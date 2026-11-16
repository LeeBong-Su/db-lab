#!/bin/bash
# load.sh SESSIONS SECONDS FILE...  — 컨테이너 안에서 실행(/t = 실험 폴더, 읽기 전용 마운트). 세션별로 FILE들을 번갈아 실행, 총 실행 문장 수 출력
S=$1; T=$2; shift 2; FILES=("$@")
end=$(( $(date +%s) + T ))
worker() {
  local i=$1 n=0
  while [ "$(date +%s)" -lt "$end" ]; do
    f=${FILES[$(( (i + n) % ${#FILES[@]} ))]}
    mariadb -uroot -ppassword -N tcm < "/t/work/$f" >/dev/null 2>&1 && n=$((n + 1))
  done
  echo "$n" > "/tmp/w.$i"
}
for i in $(seq 1 "$S"); do worker "$i" & done
wait
cat /tmp/w.* | awk '{s+=$1} END{print s+0}'
rm -f /tmp/w.*
