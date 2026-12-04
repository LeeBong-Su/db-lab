# glibc(ptmalloc2) 수동 회수 — malloc_trim(0)
# glibc 2.8+는 힙 꼭대기뿐 아니라 모든 아레나의 빈 페이지를 madvise(MADV_DONTNEED)로 돌려준다.
# 반환값 1 = 무언가 돌려줌, 0 = 돌려줄 게 없었음
# 사용: time gdb -p PID -batch -q -nx --readnever -x scripts/gdb/gltrim.gdb  (real 값이 정지 시간의 상한)
# 주의: 모든 아레나 락을 잡고 빈 청크를 훑는다. 아레나가 크면 그동안 malloc이 막힌다.
set pagination off
set confirm off
set unwindonsignal on
set $r = ((int (*)(unsigned long)) malloc_trim)(0)
printf "malloc_trim=%d\n", $r
detach
quit
