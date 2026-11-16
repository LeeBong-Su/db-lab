# jemalloc 요약 통계 출력 — 결과는 대상 프로세스의 stderr(에러로그/docker logs)에 기록됨
# 문자열 리터럴 없이 옵션 버퍼를 직접 채움 (gdb 7.x / 8.1+ 공통, 함수 포인터 캐스팅)
# 사용: gdb -p PID -batch -q -nx --readnever -x scripts/gdb/jestats.gdb ; 그다음 에러로그에서 'Allocated:' 줄 확인
set pagination off
set confirm off
set unwindonsignal on
set $o = ((char *(*)(unsigned long)) malloc)(16)
if ((unsigned long)$o == 0 || (unsigned long)$o > 0x7fffffffffff)
  printf "ABORT: malloc 결과 포인터 이상 -> 중단\n"
  detach
  quit
end
# 옵션 "gmdablxe": 일반정보/병합/소멸/아레나별/bin/large/mutex/extent 생략 → 전체 합계 줄만 남김
set $o[0] = 'g'
set $o[1] = 'm'
set $o[2] = 'd'
set $o[3] = 'a'
set $o[4] = 'b'
set $o[5] = 'l'
set $o[6] = 'x'
set $o[7] = 'e'
set $o[8] = 0
call ((void (*)(void *, void *, const char *)) malloc_stats_print)(0, 0, $o)
call ((void (*)(void *)) free)($o)
printf "JESTATS_DONE\n"
detach
quit
