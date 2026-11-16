# tcmalloc 내부 통계 덤프 — gdb 7.x / 8.1+ 공통, 실패 시 상태 복구
# 사용: gdb -p PID -batch -q -nx --readnever -x scripts/gdb/tcstats.gdb | grep -aE '^buf=|^ABORT|^MALLOC:'
set pagination off
set confirm off
# 호출한 함수 안에서 시그널이 나면 프레임을 되돌리고 레지스터를 복구 (프로세스 보호)
set unwindonsignal on
# 함수 포인터 캐스팅: 구버전 gdb가 반환형을 int로 가정해 포인터를 자르는 문제 방지
set $buf = ((char *(*)(unsigned long)) malloc)(65536)
printf "buf=%p\n", $buf
# 포인터가 정상 사용자 공간 주소가 아니면 아무것도 하지 않고 분리
if ((unsigned long)$buf == 0 || (unsigned long)$buf > 0x7fffffffffff)
  printf "ABORT: malloc 결과 포인터 이상 -> 중단\n"
  detach
  quit
end
call ((void (*)(char *, int)) MallocExtension_GetStats)($buf, 65536)
printf "%s\n", $buf
call ((void (*)(void *)) free)($buf)
detach
quit
