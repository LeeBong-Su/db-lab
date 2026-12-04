# glibc(ptmalloc2) 통계 — malloc_stats() 결과는 대상 프로세스의 stderr(에러로그/docker logs)에 기록됨
# 아레나별 system/in use bytes와 'Total (incl. mmap)' 합계가 나온다. system bytes는 RSS가 아니라 아레나 크기다.
# 사용: gdb -p PID -batch -q -nx --readnever -x scripts/gdb/glstats.gdb ; 그다음 에러로그에서 'Total (incl. mmap):' 확인
# 주의: 모든 아레나 락을 잡는다. 부하 중에는 쓰지 않는다(정지한 스레드가 락을 쥐고 있으면 멈출 수 있음).
set pagination off
set confirm off
# 호출한 함수 안에서 시그널이 나면 프레임을 되돌리고 레지스터를 복구 (프로세스 보호)
set unwindonsignal on
# 함수 포인터 캐스팅: 구버전 gdb가 심볼 없는 함수의 반환형을 int로 가정하는 문제 방지
call ((void (*)(void)) malloc_stats)()
printf "GLSTATS_DONE\n"
detach
quit
