# glibc(ptmalloc2) 아레나 내부 — libc6-dbg(디버그 심볼)가 있어야 한다. --readnever를 쓰지 않는다.
# 출력: 동적 mmap/trim 임계값, 아레나 수, system_mem 합, 꼭대기(top) 청크 합,
#       trim_threshold 이상인 꼭대기 수, 스레드 아레나 꼭대기 중 최대값
# 사용: gdb -p PID -batch -q -nx -x scripts/gdb/glarenas.gdb
# 주의: 읽기만 한다. 다만 attach 동안 프로세스가 멈춘다.
set pagination off
set confirm off
set unwindonsignal on
printf "mmap_threshold=%lu trim_threshold=%lu no_dyn_threshold=%d n_mmaps=%d mmapped_mem=%lu\n", mp_.mmap_threshold, mp_.trim_threshold, mp_.no_dyn_threshold, mp_.n_mmaps, mp_.mmapped_mem
set $a = &main_arena
set $n = 0
set $top = 0
set $sys = 0
set $over = 0
set $maxtop = 0
while 1
  set $t = $a->top->mchunk_size & ~7
  set $top = $top + $t
  set $sys = $sys + $a->system_mem
  if $t >= mp_.trim_threshold
    set $over = $over + 1
  end
  if $a != &main_arena && $t > $maxtop
    set $maxtop = $t
  end
  set $n = $n + 1
  set $a = $a->next
  if $a == &main_arena
    loop_break
  end
end
printf "arenas=%d system_mem=%lu top_total=%lu tops_over_trim=%d max_thread_top=%lu main_top=%lu\n", $n, $sys, $top, $over, $maxtop, main_arena.top->mchunk_size & ~7
detach
quit
