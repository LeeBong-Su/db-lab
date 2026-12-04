# 2편: glibc 기준선, jemalloc 튜닝, '쉬는 스레드' 가설 검증

[1편](README.md)은 "tcmalloc이 피크 이후 메모리를 OS에 돌려주지 않는다"를 재현하고 대응 후보 네 가지를 비교했다.
2편은 1편이 남긴 질문 세 가지를 같은 장비, 같은 부하로 이어서 본다.

1. **할당자를 지정하지 않으면(glibc malloc) 어떻게 되나?** 1편에서는 아예 비교하지 않았다.
2. **jemalloc + `background_thread`의 높은 피크(+18~22%)를 설정으로 낮출 수 있나?**
3. **jemalloc 기본값이 메모리를 돌려주지 않는 이유가 정말 "쉬는 스레드" 때문인가?** 1편에서는 추론만 했다.

- 실험일: 2026-12-04
- 버전: MariaDB **10.11.7**, glibc **2.35-0ubuntu3.7**, gperftools(tcmalloc) 2.9.1, jemalloc **5.2.1**, sysbench 1.0.20
- 수치: [`results/summary-part2.json`](results/summary-part2.json), 원본: [`results/part2/`](results/part2/)

![메모리 반환](results/part2-memory.png)
![성능 비용](results/part2-perf.png)

---

## 1. 한눈에 보는 결론

1. **할당자를 빼도 해결되지 않는다.** glibc malloc도 고부하 뒤 **5.1 GiB**를 쥐고 있었다(tcmalloc 4.6 GiB). glibc는 기동 중에 이미 동적 mmap 임계값을 약 19 MiB로 올려 둔다. 그래서 그보다 작은 세션 메모리 할당은 전부 아레나에서 나가고, 해제돼도 아레나 안에 남는다.
2. **`malloc_trim(0)`은 0.4초 만에 대부분 돌려주지만, 스레드 아레나의 꼭대기(top) 청크는 남긴다.** 기본값(아레나 약 90개)에서는 이 몫이 약 **0.9 GiB**였다. `MALLOC_ARENA_MAX=4`면 회수 뒤 221 MiB까지 내려간다. 대신 CPU 효율이 평균 -4% 쪽으로 기울었다.
3. **`MALLOC_MMAP_THRESHOLD_` 고정은 탈락이다.** 고부하 뒤에도 4.2 GiB를 그대로 쥐었다. 반면 성능은 매 라운드 **-16.8%**였고, minor fault는 초당 4만 건이었다.
4. **jemalloc 기본값이 안 돌려주는 원인을 소스로 확인했다.** jemalloc 5.2.1은 스레드가 끝날 때 그 아레나에 남은 스레드가 없으면 아레나 전체를 purge한다(`src/tcache.c:571-574`). `thread_cache_size=0`으로 스레드를 매번 끝내면 10초 안에 246 MiB까지 돌려줬고, 피크는 모든 구성 중 가장 낮았다. 반대로 스레드가 캐시에 살아 있으면 이 경로를 아예 타지 않는다.
5. **pool-of-threads + jemalloc 기본값은 최악이다.** 피크 **7.8 GiB**(jemalloc 기본값 대비 +42%), 고부하 뒤 6.9 GiB 보유, 스레드 141개였다.
6. **1편 추천안은 `dirty_decay_ms:1000`을 더하면 나아진다.** `background_thread:true,dirty_decay_ms:1000`은 피크를 3.6% 낮췄다. 경부하 뒤 보유량도 344 MiB에서 220 MiB로 줄었다. 성능 차이는 유의하지 않았다. `narenas:8`은 단독으로 쓰면 오히려 피크가 5% 올랐다.

| 구성 | 피크(HWM) | 고부하 10초 뒤 비BP 익명 | 수동 회수 | CPU 효율(TPS/core) | 판단 |
|---|---|---|---|---|---|
| tcmalloc 기본값 | 4,767 (기준) | 4,608 | gdb `ReleaseFreeMemory` → 222 (0.4s) | 기준 | 1편과 같음 |
| glibc 기본값 | 5,284 (+10.9%) | **5,124** | `malloc_trim` → **1,037** (0.4s) | -0.9% (유의차 없음) | 안 돌려줌, trim도 꼭대기를 남김 |
| glibc `MALLOC_ARENA_MAX=4` | 5,081 (+6.6%) | 4,801 | `malloc_trim` → 221 (0.4s) | -4.1% [-10.1 ~ +0.2] | trim이 잘 듣지만 성능 손해 쪽으로 기움 |
| glibc `MALLOC_MMAP_THRESHOLD_=131072` | 5,216 (+9.4%) | 4,184 | `malloc_trim` → 184 | **-16.8%** (매 라운드) | 탈락 |
| jemalloc 기본값 | 5,493 (+15.2%) | 4,625 | - | (1편: 유의차 없음) | 1편과 같음 |
| jemalloc `thread_cache_size=0` | **4,485 (-5.9%)** | 246 | - | 측정 안 함 | 원인 확인용. 처방은 아님 (7장) |
| jemalloc pool-of-threads | **7,806 (+63.8%)** | **6,908** | - | 측정 안 함 | 피해야 할 조합 |
| jemalloc bg (1편 추천) | 5,335 (+11.9%) | 231 | - | -0.7% (유의차 없음) | 기준 후보 |
| jemalloc bg `narenas:8` | 5,616 (+17.8%) | 234 | - | +0.1% (유의차 없음) | 효과 없음 |
| jemalloc bg `dirty_decay_ms:1000` | 5,144 (+7.9%) | 216 | - | -0.5% (유의차 없음) | **새 추천** |
| jemalloc bg `narenas:8` + `dirty_decay_ms:1000` | 5,059 (+6.1%) | 213 | - | +0.1% (유의차 없음) | decay 1s 단독과 85 MiB 차이 |

단위는 MiB이고 2회 평균이다. 피크는 VmHWM(버퍼풀 1G 포함)이고, 괄호 안은 같은 날 잰 tcmalloc 기본값 대비다. PFS가 본 실제 비버퍼풀 사용량은 모든 구성에서 114~117 MiB였다.

---

## 2. 구성

| 이름 | 할당자 | 설정 | 무엇을 보나 |
|---|---|---|---|
| `tc_default` | tcmalloc | 기본값 | 같은 날 기준선 |
| `glibc` | glibc ptmalloc2 | 기본값 (`LD_PRELOAD` 없음, `@@version_malloc_library = system`) | 질문 1 |
| `glibc_arena4` | glibc | `MALLOC_ARENA_MAX=4` | 아레나 수를 줄이면? |
| `glibc_mmap128k` | glibc | `MALLOC_MMAP_THRESHOLD_=131072` (동적 임계값 끄기) | 큰 블록을 mmap으로 보내면? |
| `jemalloc` | jemalloc | 기본값 | 질문 3의 대조군 |
| `jemalloc_tc0` | jemalloc | `--thread-cache-size=0` | 스레드가 끝나면 돌려주나? |
| `jemalloc_pool` | jemalloc | `--thread-handling=pool-of-threads` | 스레드 모델을 바꾸면? |
| `jemalloc_bg` | jemalloc | `MALLOC_CONF=background_thread:true` | 1편 추천안 |
| `jemalloc_bg_na8` | jemalloc | `+ narenas:8` | 질문 2 |
| `jemalloc_bg_d1s` | jemalloc | `+ dirty_decay_ms:1000` | 질문 2 |
| `jemalloc_bg_na8_d1s` | jemalloc | `+ narenas:8,dirty_decay_ms:1000` | 질문 2 |

jemalloc 5.2.1의 실제 기본값은 `MALLOC_CONF=stats_print:true`로 확인했다. 22 vCPU에서 `narenas` 88, `dirty_decay_ms` 10000, `muzzy_decay_ms` **0**, `background_thread` false였다. muzzy는 이미 0이라 튜닝 대상에서 뺐다.

---

## 3. 방법

부하와 단계는 1편과 같다(고부하 60세션 × 60초 → 10초 유휴 → 경부하 4세션 × 30초 → 수동 회수). 바뀐 점은 다음과 같다.

- `bench.py` / `sb.py`
  - `BENCH_ALLOC=glibc`를 추가했다. 이때는 `LD_PRELOAD`를 넣지 않는다.
  - `--`로 시작하는 인자는 mariadbd 옵션으로 넘긴다.
  - 단계마다 `VmHWM`(최대 RSS)과 스레드 수를 기록한다. 피크는 0.5초 샘플링 대신 `VmHWM`으로 본다.
- glibc 통계: [`scripts/gdb/glstats.gdb`](scripts/gdb/glstats.gdb)가 `malloc_stats()`를 부른다. 수동 회수는 [`scripts/gdb/gltrim.gdb`](scripts/gdb/gltrim.gdb)의 `malloc_trim(0)`이다.
- [`scripts/run_part2.sh`](scripts/run_part2.sh)
  - 메모리 실험: 11구성 × 2회.
  - sysbench: 8구성 × 5라운드. 반환 실험 전용 3구성(`jemalloc`, `tc0`, `pool`)은 뺐다.
  - 회차와 라운드마다 구성 순서를 섞었다(라운드 번호를 시드로 써서 재현 가능).
- 집계: [`scripts/summarize_part2.py`](scripts/summarize_part2.py)가 라운드 번호로 짝을 지어, 같은 라운드의 `tc_default`와 `jemalloc_bg` 대비 비율을 낸다. 최소~최대가 0을 넘지 않으면(모든 라운드에서 부호가 같으면) 유의한 차이로 본다.
- glibc 내부 검증: [`scripts/glibc_probe.sh`](scripts/glibc_probe.sh)
  - 디버그 심볼 이미지([`docker/Dockerfile.dbg`](docker/Dockerfile.dbg))에서 `main_arena`와 `mp_`를 직접 읽는다([`scripts/gdb/glarenas.gdb`](scripts/gdb/glarenas.gdb)).
  - 이 이미지는 libc6가 2.35-0ubuntu**3.18**로 올라가 있다(8장). 그래서 검증용으로만 쓴다.

```bash
cd mariadb-allocator
scripts/setup.sh 10.11.7 tcm-data
REPS=2 ROUNDS=5 RESULTS_DIR=$PWD/results/raw/part2 scripts/run_part2.sh all > part2.log 2>&1   # 약 1시간 25분
RESULTS_DIR=results/raw/part2 python3 scripts/summarize_part2.py
/usr/bin/python3 scripts/make_charts_part2.py      # matplotlib 있는 파이썬

# glibc 내부 검증 (측정용 아님)
docker build --build-arg VER=10.11.7 -f docker/Dockerfile.dbg -t mdb-alloc-dbg:10.11.7 docker/
scripts/glibc_probe.sh ; scripts/glibc_probe.sh MALLOC_ARENA_MAX=4
```

---

## 4. 결과

### 4-1. 메모리 반환 (MiB, 2회 평균)

| 구성 | 피크(HWM) [2회] | 고부하 후 RSS | 고부하 후 비BP 익명 | 경부하 후 비BP 익명 | 할당자 보유분 (고부하 후) | 수동 회수 후 비BP 익명 [정지] | 스레드 | 고부하 문장/s |
|---|---|---|---|---|---|---|---|---|
| tc_default | 4,767 [4,743 / 4,790] | 4,762 | **4,608** | 4,615 | page heap free 4,352 | 222 [0.4s] | 68 | 19.2 |
| glibc | 5,284 [5,284 / 5,284] | 5,277 | **5,124** | 5,124 | 아레나 빈 공간 4,961 | **1,037** [0.4s] | 70 | 20.3 |
| glibc_arena4 | 5,081 [5,053 / 5,109] | 4,953 | **4,801** | 4,801 | 아레나 빈 공간 4,629 | 221 [0.4s] | 71 | 19.7 |
| glibc_mmap128k | 5,216 [5,166 / 5,266] | 4,337 | **4,184** | 4,184 | 아레나 빈 공간 4,015 | 184 [0.5s] | 72 | 19.1 |
| jemalloc | 5,493 [5,491 / 5,495] | 4,779 | **4,625** | 4,629 | resident − allocated 4,560 | - | 68 | 19.6 |
| jemalloc_tc0 | **4,485** [4,439 / 4,531] | 399 | **246** | 231 | resident − allocated 77 | - | 9 | 18.5 |
| jemalloc_pool | **7,806** [7,695 / 7,917] | 7,081 | **6,908** | 6,766 | resident − allocated 6,873 | - | 142 | 19.9 |
| jemalloc_bg | 5,335 [5,333 / 5,337] | 384 | **231** | 344 | resident − allocated 70 | - | 72 | 19.7 |
| jemalloc_bg_na8 | 5,616 [5,600 / 5,632] | 388 | **234** | 287 | resident − allocated 69 | - | 73 | 19.7 |
| jemalloc_bg_d1s | 5,144 [5,125 / 5,163] | 369 | **216** | 220 | resident − allocated 56 | - | 73 | 19.6 |
| jemalloc_bg_na8_d1s | 5,059 [5,007 / 5,110] | 366 | **213** | 216 | resident − allocated 49 | - | 74 | 19.2 |

- glibc의 "아레나 빈 공간"은 `malloc_stats()`의 아레나별 system − in use 합이다. 가상 크기라 RSS와 같지 않다.
- 22회 모두 서버가 살아 있었다. `malloc_trim`은 매번 1(무언가 돌려줌)을 반환했다.

### 4-2. 성능 비용 (sysbench `oltp_read_write` 32스레드, 5라운드 짝 비교)

| 구성 | TPS 평균 | TPS 대비 평균 [최소 ~ 최대] | **TPS/core 대비 평균 [최소 ~ 최대]** | p95 대비 | minor fault/s |
|---|---|---|---|---|---|
| tc_default | 4,356 | 기준 | 기준 | 기준 | 179 |
| glibc | 4,302 | -1.1% [-12.8 ~ +7.0] | -0.9% [-7.9 ~ +4.2] | +7.3% | 167 |
| glibc_arena4 | 4,113 | -5.4% [-16.6 ~ +2.1] | -4.1% [-10.1 ~ +0.2] | +8.9% | 99 |
| glibc_mmap128k | 3,639 | -16.4% [-18.9 ~ -14.5] | **-16.8% [-18.2 ~ -15.8]** | +19.8% | **40,144** |
| jemalloc_bg | 4,330 | -0.4% [-14.9 ~ +9.0] | -0.7% [-8.8 ~ +5.0] | +5.5% | 395 |
| jemalloc_bg_na8 | 4,413 | +1.4% [-2.3 ~ +4.5] | +0.1% [-2.3 ~ +1.8] | -2.7% | 690 |
| jemalloc_bg_d1s | 4,365 | +0.2% [-1.3 ~ +4.5] | -0.5% [-1.4 ~ +2.3] | -0.3% | 3,040 |
| jemalloc_bg_na8_d1s | 4,421 | +1.6% [-1.5 ~ +8.5] | +0.1% [-1.8 ~ +4.0] | -2.6% | 2,338 |

- 모든 라운드에서 부호가 같았던 건 `glibc_mmap128k`뿐이다.
- `glibc_arena4`는 tcmalloc 대비 4라운드가 음수, 1라운드가 +0.2%였다. `jemalloc_bg` 대비로는 5라운드 모두 음수였다(-3.4% [-5.8 ~ -1.3]).
- `dirty_decay_ms:1000`은 minor fault를 초당 395에서 3,040으로 늘렸다. 그래도 CPU 효율은 평균 -0.5%였고 라운드별로 -1.4%에서 +2.3% 사이였다.

### 4-3. glibc 내부 (디버그 심볼, `glibc_probe.sh`)

| 시점 | 구성 | mmap / trim 임계값 | 아레나 | 아레나 system_mem 합 | 꼭대기(top) 청크 합 | trim 임계값 넘는 꼭대기 | 비BP 익명 RSS |
|---|---|---|---|---|---|---|---|
| 기동 직후 | 기본값 | **19.0 / 38.0 MiB** | 13 | 10 MiB | 1.3 MiB | 0 | 154 |
| 고부하 10초 뒤 | 기본값 | 19.0 / 38.0 MiB | 89 | 4,980 MiB | **963 MiB** (스레드 아레나 최대 16.3) | 0 | 5,119 |
| `malloc_trim` 뒤 (0.33s) | 기본값 | 그대로 | 89 | 4,976 MiB | **959 MiB** | 0 | **1,128** |
| 고부하 10초 뒤 | `ARENA_MAX=4` | 19.0 / 38.0 MiB | 4 | 4,647 MiB | 49 MiB | 0 | 4,794 |
| `malloc_trim` 뒤 (0.36s) | `ARENA_MAX=4` | 그대로 | 4 | 4,647 MiB | 49 MiB | 0 | **230** |

본 측정(libc 3.7)과 검증 실행(libc 3.18)의 회수 결과는 각각 1,037 / 1,128 MiB(기본값)와 221 / 230 MiB(`ARENA_MAX=4`)로 같은 패턴이었다.

---

## 5. 분석

### glibc는 왜 안 돌려주나 (glibc 2.35 소스)

- **동적 임계값.** mmap으로 받은 청크를 해제할 때, 그 크기가 현재 임계값보다 크고 32 MiB 이하면 `mmap_threshold`를 그 크기로 올린다. `trim_threshold`는 그 두 배가 된다(`malloc/malloc.c:3372-3377`). 이번 실험에서는 mariadbd가 **기동하는 동안** 이미 19 MiB / 38 MiB로 올라가 있었다(4-3). 그 뒤로는 19 MiB 미만 할당이 전부 아레나에서 나온다. 어떤 할당이 임계값을 올렸는지는 확인하지 않았다.
- **free()는 꼭대기만 줄인다.** 스레드 아레나는 꼭대기 청크가 `trim_threshold` 이상일 때만 힙을 줄인다(`malloc/arena.c:691-694`의 `heap_trim`). 임계값은 38 MiB인데, 꼭대기 중 가장 큰 것도 16 MiB였다. 힙 중간에 있는 빈 청크는 애초에 대상이 아니다. 그래서 4.9 GiB가 그대로 남았다.
- **`malloc_trim`도 스레드 아레나의 꼭대기는 못 줄인다.** `mtrim`은 bin에 있는 빈 청크의 페이지를 `MADV_DONTNEED`로 돌려준다. 꼭대기를 줄이는 `systrim`은 메인 아레나에서만 부른다(`malloc/malloc.c:5087`). 아레나가 89개면 꼭대기 합 약 0.96 GiB가 남는다. 남은 RSS(1,128 MiB)는 사용 중 메모리 + mmap 청크 147 MiB + 꼭대기 959 MiB로 설명된다.
- **`MALLOC_ARENA_MAX=4`가 trim을 살리는 이유**도 같다. 꼭대기가 4개뿐이라 남는 양이 49 MiB다. 반대로 아레나 락 경합이 늘어서 CPU 효율이 떨어지는 쪽으로 기운 것으로 보인다.
- **`MALLOC_MMAP_THRESHOLD_` 고정이 안 통한 이유.** 128 KB 이상만 mmap으로 가는데, 고부하 뒤에도 4.2 GiB가 아레나에 남았다. 세션 메모리의 대부분이 128 KB보다 작은 할당이었던 것으로 보인다. 그러면서 큰 할당은 매번 mmap/munmap을 거쳐 페이지 폴트가 초당 4만 건이 됐다.

### jemalloc 기본값은 왜 안 돌려주나 (jemalloc 5.2.1 소스)

```c
/* src/tcache.c:571-577, tcache_destroy() — 스레드가 끝날 때 불린다 */
if (arena_nthreads_get(arena, false) == 0 &&
    !background_thread_enabled()) {
	/* Force purging when no threads assigned to the arena anymore. */
	arena_decay(tsd_tsdn(tsd), arena, false, true);
} else {
	arena_decay(tsd_tsdn(tsd), arena, false, false);
}
```

- background thread가 없으면 jemalloc이 시간과 상관없이 dirty 페이지를 다 비우는 경로는 **"아레나의 마지막 스레드가 끝날 때"** 하나다. 그 외에는 그 아레나에서 할당이나 해제가 일어날 때 decay가 조금씩 진행된다.
- MariaDB는 연결이 끝나도 스레드를 thread cache(`thread_cache_size=64`)에 남긴다. 스레드가 끝나지 않으니 위 경로를 타지 않는다. 캐시에서 쉬는 스레드는 할당도 하지 않으니 decay도 멈춘다. 1편의 추론이 맞았다.
- `thread_cache_size=0`이면 이 실험의 부하는 문장마다 새 연결을 맺는다(`load.sh`가 문장 파일마다 `mariadb`를 새로 띄움). 그래서 **부하 도중에도** 스레드가 계속 끝나고 아레나가 비워진다. 고부하 뒤에 돌려준 것뿐 아니라 피크가 가장 낮았던 이유도 이것이다.
- pool-of-threads에서는 작업 스레드가 연결과 상관없이 살아 있다. 스레드 수도 68개에서 119~164개로 늘었다. 쓰는 아레나는 늘었는데 비워 주는 스레드 종료는 없어서 피크와 보유량이 모두 커진 것으로 보인다. 스레드 풀의 유휴 스레드는 `thread_pool_idle_timeout`(기본 60초) 뒤에 끝나므로 그때는 돌려줄 수 있다. 이번 측정은 10초와 40초 시점이라 그 효과는 보지 않았다.

### jemalloc 피크 줄이기

- `dirty_decay_ms:1000`은 dirty 페이지를 10초 대신 1초에 걸쳐 돌려준다. 고부하 중 이미 해제된 페이지를 더 빨리 놓으니 피크가 내려갔고(5,335 → 5,144), 경부하 뒤 보유량도 344에서 220 MiB로 줄었다. 대가는 minor fault가 초당 3천 건으로 늘어나는 것이다. 이 부하에서는 CPU 효율이 평균 -0.5%(라운드별 -1.4 ~ +2.3%)로 유의한 차이가 없었다.
- `narenas:8`은 아레나를 88개에서 8개로 줄인다. 아레나가 적으면 빈 페이지를 나눠 쓸 수 있으니 피크가 줄 것으로 기대했다. 실제로는 +5%(5,335 → 5,616)였다. 원인은 확인하지 않았다. decay 1초와 같이 쓰면 5,059로 decay 단독(5,144)보다 85 MiB 낮았지만, 2회 범위(5,007~5,110 / 5,125~5,163)를 보면 차이가 작다.
- 그래서 피크 차이(tcmalloc 대비)는 +11.9%(bg)에서 **+7.9%(bg + decay 1s)**로 줄어든다. 1편의 +18~22%는 그때의 tcmalloc 측정 대비 값이다. 이번에는 같은 날 같은 순서 섞기로 다시 쟀다.

---

## 6. 운영 적용 판단 (1편 결론 갱신)

| 상황 | 판단 |
|---|---|
| jemalloc으로 바꾼다면 | **`MALLOC_CONF=background_thread:true,dirty_decay_ms:1000`**. `narenas`는 건드리지 않는다. 피크가 tcmalloc보다 8% 정도 높아도 되는지 먼저 본다 |
| tcmalloc을 유지한다면 | 1편과 같다. 한가한 시간에 gdb `ReleaseFreeMemory`(0.4초 정지)를 쓰거나, 비용을 받아들이고 `AGGRESSIVE_DECOMMIT`을 쓴다 |
| malloc-lib을 빼서 glibc로 간다면 | **해결책이 아니다.** 똑같이 쥐고 있는다. `malloc_trim`으로 대부분 회수할 수 있지만 아레나 수만큼 꼭대기가 남는다 |
| pool-of-threads 서버를 jemalloc으로 바꾼다면 | background_thread 없이는 쓰지 않는다. bg를 켠 조합은 시험하지 않았다 |
| `thread_cache_size=0` | 원인을 확인하는 데 쓴 설정이지 처방이 아니다. 연결마다 스레드를 만들기 때문에 고부하 처리량이 jemalloc 기본값보다 약 5% 낮았다(18.5 vs 19.6 문장/s, 2회 모두 낮음). 커넥션 풀처럼 연결이 오래 사는 환경에서는 스레드가 끝나지 않으니 효과도 없다 |

---

## 7. 시행착오

- **루프의 표준입력을 `docker exec -i`가 먹었다.** `run_part2.sh`는 `while read`로 구성 목록을 읽는다. 그런데 `bench.py`의 `docker exec -i`가 그 입력을 같이 읽어 버려서 메모리 실험이 첫 구성만 돌고 끝났다. 각 실행에 `< /dev/null`을 붙여 고쳤다. 버린 2회분은 [`results/part2/results_discarded_stdin_bug.jsonl`](results/part2/results_discarded_stdin_bug.jsonl)에 있다. sysbench 쪽은 `-i`를 쓰지 않아 영향이 없었다.
- **실행 중인 bash 스크립트는 제자리에서 고치지 않는다.** bash는 스크립트를 실행하면서 파일을 읽는다. 위 버그는 측정 도중에 발견해서, 고친 내용을 새 파일로 쓰고 `rename`으로 바꿨다(새 inode). 돌고 있던 bash는 옛 파일을 계속 읽는다.
- **glibc 2.35 `malloc_stats()`의 합계는 4 GiB에서 넘친다.** `Total (incl. mmap)`을 `unsigned int`로 더한다(`malloc/malloc.c:5268`). 처음에는 아레나 합이 948 MiB로 나왔는데 익명 RSS는 5,036 MiB였다. 차이가 정확히 4,096 MiB였다. 지금은 아레나별 줄을 직접 더하고, mmap 몫은 `(Total − 아레나 합) mod 2^32`로 구한다.
- **실행 중인 컨테이너에 `libc6-dbg`를 설치하면 안 된다.** apt가 의존성 때문에 libc6를 3.7에서 3.18로 올린다. mariadbd는 옛 libc(`/proc/PID/maps`에 `(deleted)`)를 쓰고, gdb는 디스크의 새 libc로 심볼 주소를 계산한다. 그래서 `malloc_trim`을 부르자 엉뚱한 주소로 가서 **SIGSEGV**가 났다. `set unwindonsignal on` 덕분에 서버는 살아 있었다. 그때 읽은 아레나 값은 버렸고, 디버그 심볼을 이미지 빌드 단계에서 넣도록 바꿨다(`docker/Dockerfile.dbg`). `glibc_probe.sh`는 실행 전에 libc6와 libc6-dbg의 버전이 같은지, libc가 `(deleted)`가 아닌지 확인한다.

## 8. 한계

- 10.11.7 한 버전만, WSL 한 대에서 합성 부하로 쟀다. 절대 수치보다 구성 간 비율과 패턴을 본다.
- 메모리 실험은 구성마다 2회다. 피크 차이가 100 MiB 안팎인 구성끼리는 순위를 단정하지 않는다.
- 부하는 "문장마다 새 연결 + 큰 IN 리스트" 하나다. 커넥션 풀처럼 연결이 오래 사는 환경에서는 스레드 관련 결과(`tc0`, `pool`)가 달라질 수 있다.
- `jemalloc_tc0`와 `jemalloc_pool`은 sysbench 성능을 재지 않았다.
- glibc 내부 검증은 libc 3.18 이미지에서 했다. 본 측정(3.7)과 회수 결과 패턴은 같았다.

## 9. 다음에 해볼 것

- pool-of-threads + jemalloc `background_thread:true` 조합, 그리고 `thread_pool_idle_timeout` 이후의 반환
- 연결을 계속 유지하는 부하(커넥션 풀 형태)로 같은 비교
- 1편에서 넘어온 것: 개발 DB에 jemalloc 추천안을 며칠 적용, tcmalloc 주기적 `ReleaseFreeMemory`의 효과
- MariaDB 11.4 / 12.x에서 같은 실험
