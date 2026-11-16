# tcmalloc page heap 보유분을 OS로 즉시 반환 — gdb 7.x / 8.1+ 공통
# 사용: time gdb -p PID -batch -q -nx --readnever -x scripts/gdb/tcrelease.gdb
set pagination off
set confirm off
set unwindonsignal on
call ((void (*)(void)) MallocExtension_ReleaseFreeMemory)()
detach
quit
