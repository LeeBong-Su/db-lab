# MariaDB 메모리 할당자 비교: tcmalloc vs jemalloc (OS 반환과 성능 비용)

운영 중인 MariaDB 10.11.7(tcmalloc 사용) 서버에서 `top`의 RSS가 Performance Schema 메모리 합계보다 **약 9GB 컸다**.
원인을 소스와 할당자 내부 통계로 추적했더니 **할당자가 해제된 메모리를 OS에 돌려주지 않고 쥐고 있었다.**
이 폴더는 그 현상을 Docker로 재현하고, 대응 후보 네 가지를 같은 조건에서 비교한 실험이다.

- 실험일: 2026-11-12 (스크립트 재구성·재검증 2026-11-16~17)
- 버전: MariaDB **10.11.7**, **10.11.19**(실험 시점 10.11 최신 출시본), gperftools(tcmalloc) **2.9.1**, jemalloc **5.2.1**, sysbench 1.0.20
- 수치: [`results/summary-2026-11-12.json`](results/summary-2026-11-12.json), 차트: [`results/memory.png`](results/memory.png), [`results/perf.png`](results/perf.png)
- **2편 (2026-12-04)**: glibc malloc 기준선, jemalloc `dirty_decay_ms`/`narenas` 튜닝, "쉬는 스레드" 가설 소스 검증 → [`README-part2.md`](README-part2.md)

![메모리 반환](results/memory.png)
![성능 비용](results/perf.png)

---

## 1. 한눈에 보는 결론

1. **tcmalloc 기본값은 피크 이후 메모리를 거의 돌려주지 않는다.** 고부하가 끝나고 10초 뒤에도 RSS가 피크와 같았다(4,617 → 4,613 MiB). page heap에 4 GiB가 남아 있었고, OS에 반환된 건 7 MiB였다.
2. **`TCMALLOC_AGGRESSIVE_DECOMMIT=true`는 즉시 돌려주지만 비싸다.** 6라운드 모두 CPU 효율(TPS/core)이 떨어졌다(10.11.7 -8.4%, 10.11.19 -12.6%). minor page fault는 초당 2만~6만 건으로 다른 구성의 100배가 넘었다.
3. **jemalloc 기본값도 돌려주지 않는다(4.7~4.8 GiB 보유).** 백그라운드 스레드가 없으면 jemalloc의 decay(dirty 페이지 반환)는 그 arena에서 할당·해제가 일어날 때만 진행된다. thread cache에서 쉬는 스레드의 arena는 아무도 건드리지 않는다. "jemalloc으로 바꾸면 해결된다"는 말은 조건이 빠진 말이다.
4. **jemalloc + `background_thread:true`가 가장 균형이 좋았다.** 10초 안에 반환했고(RSS 626 / 871 MiB), 성능 차이는 ±2.5% 안에서 라운드마다 부호가 바뀌어 유의하지 않았다. 다만 **피크가 tcmalloc보다 18~22% 높았다.**
5. **10.11.7 → 10.11.19 업그레이드만으로는 바뀌는 게 없다.** 두 버전의 메모리 패턴이 같았다.

| 구성 | 피크 후 반환 | 성능 비용(CPU 효율) | 피크 | 판단 |
|---|---|---|---|---|
| tcmalloc 기본값 | ✗ (약 4.2 GiB 보유) | 기준 | 기준 | 현상의 원인 |
| tcmalloc + AGGRESSIVE_DECOMMIT | ◎ | **-8 ~ -13%** (매 라운드 일관) | 기준 | 효과 확실, 비용 큼 |
| jemalloc 기본값 | ✗ (약 4.7 GiB 보유) | 유의차 없음 | +18~22% | 바꾸면 오히려 악화 |
| jemalloc + background_thread | ○ (10초 내) | 유의차 없음 | +18~22% | **가장 균형적**, 피크 여유 확인 필요 |
| 10.11.19 업그레이드만 | ✗ | 판단 불가 | 같음 | 이 현상에는 효과 없음 |

---

## 2. 배경: RSS와 PFS가 9GB 차이 났다

운영 서버(메모리 62GB, MariaDB 10.11.7, 가동 79일, `mysqld_safe`로 tcmalloc 지정)에서 본 값이다.

| 항목 | 값 |
|---|---|
| `top` RES | 35.0 GB |
| `sys.memory_global_total` (PFS 합계) | 25.78 GiB |
| 그중 `memory/innodb/buf_buf_pool` | 25.00 GiB |
| `memory/sql/thd::main_mem_root` 고점 | **11.21 GiB** (현재 24 MiB) |

### 2-1. PFS가 원래 못 보는 영역부터 뺐다

MariaDB 소스(10.11.7, 12.3.3)에서 할당 경로를 따라가 보면, PFS에도 `Memory_used`에도 안 잡히는 메모리가 있다.

- InnoDB `aligned_malloc` 계열: lock_sys 해시, buf_pool page_hash, AHI 해시, trx 객체 풀, doublewrite 버퍼
- 스레드 스택, OpenSSL 등 외부 라이브러리
- 할당자 자체의 보유분과 단편화

설정값으로 계산하면 앞의 고정 구조는 다 합쳐도 **약 0.5 GiB**였다(lock_sys 약 214 MiB, page_hash 약 29 MiB 등). 9 GB를 설명하지 못한다.

### 2-2. 남은 후보는 할당자 보유분

`thd::main_mem_root`의 고점이 11 GiB였다. 한때 세션 메모리가 크게 올라갔다가 해제됐다는 뜻이다.
MariaDB는 문장이 끝날 때마다 `free_root()`로 이 메모리를 해제한다. 하지만 **`free()`는 할당자에게 돌려주는 것이지 OS에 돌려주는 것이 아니다.**

gperftools 소스(2.7 / 2.9.1 / master)로 확인한 tcmalloc의 동작은 다음과 같다.

- 해제된 span은 page heap의 free list로 간다. 256 KB를 넘는 큰 할당은 page heap에서 바로 나온다.
- OS 반환(`MADV_DONTNEED`)은 `IncrementalScavenge()`가 **해제량에 비례해서** 조금씩 한다. `TCMALLOC_RELEASE_RATE` 기본값 1.0이면 해제된 1,000 페이지당 1 페이지꼴이다.
- 부하가 끝나 해제가 멈추면 반환도 멈춘다. 그래서 피크 때 늘어난 page heap이 그대로 RSS에 남는다.
- `TCMALLOC_AGGRESSIVE_DECOMMIT`은 기본으로 꺼져 있다.

개발 DB에서 gdb로 tcmalloc 통계를 떠 보니 page heap freelist가 실제로 수백 MB 있었다. 그래서 같은 현상을 컨테이너에서 재현하고 대응책을 비교했다.

---

## 3. 환경

| 항목 | 값 |
|---|---|
| 호스트 | WSL2 (Oracle Linux 9.5), 22 vCPU / 31 GiB, Docker CE |
| 이미지 | 공식 `mariadb:<ver>`(Ubuntu 22.04) + `libgoogle-perftools4 2.9.1` + `libjemalloc2 5.2.1` + gdb 12.1 ([`docker/Dockerfile`](docker/Dockerfile)) |
| 할당자 적용 | `LD_PRELOAD`. 운영의 `mysqld_safe --malloc-lib`과 같은 방식이다. `SELECT @@version_malloc_library`로 확인했다 |
| MariaDB 설정 | 버퍼풀 1G, PFS `memory/%=ON`, sort/join buffer 4M, max_connections 300 ([`conf/test.cnf`](conf/test.cnf)) |
| 데이터 | `tcm.t` 30만 행, `tcm.t2` 2만 행, sysbench 8 테이블 × 10만 행 |

비교한 구성은 네 가지다.

| 이름 | 설정 |
|---|---|
| `tc_default` | tcmalloc 기본값 (운영과 같음) |
| `tc_aggressive` | `TCMALLOC_AGGRESSIVE_DECOMMIT=true` |
| `jemalloc` | jemalloc 기본값 |
| `jemalloc_bg` | `MALLOC_CONF=background_thread:true` |

---

## 4. 실험 방법

### 4-1. 스크립트

| 파일 | 역할 |
|---|---|
| `scripts/setup.sh VER VOL` | 이미지 `mdb-alloc:VER`를 빌드하고 데이터 볼륨을 만든다(한 버전에 약 1분) |
| `scripts/gen_queries.py` | 부하용 SQL을 `work/`에 만든다. `q_big_in`(20만 개 IN 리스트)은 문장 하나에 `main_mem_root`를 약 53 MiB 쓴다 |
| `scripts/bench.py LABEL [ENV=VAL…]` | 메모리 반환 측정. 단계마다 RSS, smaps 분해, PFS, 할당자 내부 통계를 남긴다 |
| `scripts/sb.py run LABEL [ENV=VAL…]` | sysbench `oltp_read_write` 32스레드, 워밍업 15초 + 측정 45초. 컨테이너 CPU 시간과 minor fault를 `/proc/PID/stat`에서 읽는다 |
| `scripts/run_all.sh` | 전체 실행: 메모리 2버전×4구성 → sysbench 2버전×4구성×ROUNDS |
| `scripts/summarize.py` | 집계. sysbench는 **같은 라운드의 tc_default 대비 비율**(짝 비교)로 계산한다 |
| `scripts/make_charts.py` | `results/summary-*.json`으로 차트를 그린다 |
| `scripts/gdb/*.gdb` | 할당자 통계·회수용 gdb 스크립트 (7장) |
| `scripts/rss_breakdown.sh [PID]` | 실서버용. `/proc/PID/smaps`를 `[heap]` / 버퍼풀(DONTDUMP) / 기타 익명 / 파일 매핑으로 나눠 합산한다(읽기만 함) |

### 4-2. bench.py 단계

1. 기준: 기동 후 버퍼풀 워밍업
2. 고부하: 60세션 × 60초, `q_big_in`·`q_big_instr` 번갈아 실행 (main_mem_root 고점 약 3 GiB). 0.5초 간격으로 피크 RSS 기록
3. 10초 유휴 후 측정
4. 경부하: 4세션 × 30초 (작은 IN, 정렬, 조인)
5. 경부하 후 측정
6. (tcmalloc만) `tcrelease.gdb`로 수동 회수 후 측정

tcmalloc은 sbrk 힙(`[heap]`)을, jemalloc은 mmap 익명 영역을 쓴다. 그래서 할당자 간 비교는 **버퍼풀(`MADV_DONTDUMP`)을 뺀 익명 RSS**로 한다.

### 4-3. 실행

```bash
cd mariadb-allocator
scripts/setup.sh 10.11.7  tcm-data
scripts/setup.sh 10.11.19 tcm-data-19
ROUNDS=3 scripts/run_all.sh > run_all.log 2>&1      # 약 1시간 30분
python3 scripts/summarize.py

# 하나만
BENCH_IMAGE=mdb-alloc:10.11.19 BENCH_VOL=tcm-data-19 BENCH_ALLOC=jemalloc \
  python3 scripts/bench.py 10.11.19_jemalloc_bg MALLOC_CONF=background_thread:true
```

---

## 5. 결과

### 5-1. 메모리 반환 (MiB)

| 버전 | 구성 | 피크 RSS | 고부하 후 RSS | 고부하 후 비BP 익명 | 경부하 후 비BP 익명 | PFS 비BP | 할당자 내부 (고부하 후) |
|---|---|---|---|---|---|---|---|
| 10.11.7 | tc_default | 4,617 | **4,613** | **4,278** | 4,284 | 117 | page heap free 4,060 / released 7 |
| 10.11.7 | tc_aggressive | 4,388 | 559 | **221** | 224 | 117 | page heap free 0 / released 4,128 |
| 10.11.7 | jemalloc | 5,443 | **4,833** | **4,731** | 4,732 | 117 | resident − allocated 4,606 |
| 10.11.7 | jemalloc_bg | 5,440 | 626 | **317** | 343 | 117 | resident − allocated 80, bg 스레드 4 |
| 10.11.19 | tc_default | 4,690 | **4,687** | **4,216** | 4,221 | 117 | page heap free 3,993 / released 6 |
| 10.11.19 | tc_aggressive | 4,400 | 562 | **224** | 217 | 117 | page heap free 0 / released 4,107 |
| 10.11.19 | jemalloc | 5,730 | **5,150** | **4,815** | 4,816 | 117 | resident − allocated 4,662 |
| 10.11.19 | jemalloc_bg | 5,614 | 871 | **320** | 379 | 117 | resident − allocated 75, bg 스레드 4 |

- PFS 기준 비버퍼풀 메모리는 모든 구성에서 117 MiB로 같다. **MariaDB가 실제로 쓰는 양은 같고, 차이는 전부 할당자가 쥐고 있는 양이다.** 운영에서 본 RSS와 PFS의 차이가 바로 이것이다.
- tc_default에서 `tcrelease.gdb`(`MallocExtension_ReleaseFreeMemory`)를 실행하면 0.24~0.43초 정지로 RSS가 559~691 MiB까지 내려갔다. 모든 구성에서 서버는 살아 있었다.
- 1차 측정(10.11.7, tcmalloc만)에서는 `TCMALLOC_RELEASE_RATE=10`도 시험했다. 유휴 RSS가 4,487에서 4,458 MiB로 거의 그대로여서 후보에서 뺐다. 반환이 해제량에 비례하므로, 해제가 멈춘 뒤에는 비율을 올려도 소용이 없다.

### 5-2. 성능 비용 (sysbench, 6라운드 짝 비교)

한 라운드에서 같은 버전의 4구성을 연달아 돌리고, 이를 6라운드 반복했다. 호스트 노이즈 때문에 라운드 간 절대 TPS의 변동계수가 최대 8.7%였다. 그래서 **같은 라운드 tc_default 대비 비율**을 보고, 최소~최대 범위가 0을 넘나드는지로 유의차를 판단했다.

| 버전 | 구성 | TPS 대비 평균 [최소 ~ 최대] | **TPS/core 대비 평균 [최소 ~ 최대]** | p95 대비 | minor fault/s |
|---|---|---|---|---|---|
| 10.11.7 | tc_default | 기준 | 기준 | 기준 | 142 |
| 10.11.7 | tc_aggressive | -7.7% [-15.2 ~ +2.7] | **-8.4% [-11.8 ~ -6.5]** | +9.5% | **22,745** |
| 10.11.7 | jemalloc | -4.3% [-8.6 ~ +0.9] | -0.7% [-4.6 ~ +2.3] | +2.3% | 210 |
| 10.11.7 | jemalloc_bg | +1.8% [-11.9 ~ +27.3] | +0.2% [-9.2 ~ +10.2] | +0.6% | 512 |
| 10.11.19 | tc_default | 기준 | 기준 | 기준 | 343 |
| 10.11.19 | tc_aggressive | -3.5% [-17.5 ~ +5.6] | **-12.6% [-14.4 ~ -10.3]** | +6.2% | **59,416** |
| 10.11.19 | jemalloc | +0.6% [-12.3 ~ +26.4] | -1.3% [-5.7 ~ +7.3] | -0.2% | 71 |
| 10.11.19 | jemalloc_bg | -4.5% [-22.2 ~ +15.3] | -2.5% [-10.6 ~ +8.8] | +5.7% | 175 |

- tc_aggressive만 TPS/core가 **모든 라운드에서 음수**였다. 해제할 때마다 madvise로 돌려주고, 다음 할당 때 페이지 폴트로 다시 받아 오는 비용이다.
- 처리량이 낮을 때(1차 측정, 약 750 TPS)는 tc_aggressive의 TPS 손해가 -3.2%였다. 처리량이 높아질수록 비용이 커진다.
- 10.11.7과 10.11.19 사이의 절대 성능 차이는 데이터셋과 라운드에 따라 부호가 바뀌어서 결론을 내지 않았다.

### 5-3. 원본 데이터에 대해

2026-11-12 측정의 원본 jsonl은 측정 환경(WSL 배포판)을 다시 설치하면서 사라졌다. `results/summary-2026-11-12.json`은 당시 집계 보고서의 수치를 옮긴 것이다.
재구성한 스크립트로 다시 돌린 확인 실행은 `results/smoke/`에 원본 그대로 있다. 같은 패턴이 재현됐다.

- 10.11.7 tc_default: 고부하 후 page heap free 4,343 MiB → 수동 회수 0.23초 → RSS 498 MiB
- 10.11.19 jemalloc_bg: 고부하 후 비BP 익명 251 MiB, background thread 4개

`run_all.sh`를 돌리면 `results/raw/`에 새 원본이 쌓인다.

---

## 6. 분석

### jemalloc 기본값은 왜 안 돌려주나

jemalloc 5.x는 dirty 페이지를 `dirty_decay_ms`(기본 10초)에 걸쳐 muzzy → 반환 순으로 줄인다. 그런데 **이 decay를 진행시키는 주체가 없으면 시간이 지나도 줄지 않는다.**
`background_thread`가 꺼져 있으면, decay는 해당 arena에서 할당이나 해제가 일어날 때 같이 처리된다. MariaDB의 연결 스레드는 부하가 끝나면 thread cache에서 대기한다. 그 스레드들이 쓰던 arena(22 vCPU × 4 = 88개)는 아무도 건드리지 않고, dirty 페이지가 그대로 남는다.
`background_thread:true`를 주면 전용 스레드가 시간 기준으로 decay를 진행한다. `jestats.gdb` 출력의 `Background threads: 4`로 켜졌는지 확인할 수 있다.

### 왜 jemalloc의 피크가 더 높나

arena가 많고, decay 시간 동안 dirty 페이지를 들고 있기 때문으로 보인다. 피크 동시성이 큰 서버에서 jemalloc으로 바꿀 때는, 피크가 지금보다 20% 정도 높아져도 여유가 있는지 먼저 봐야 한다.

---

## 7. gdb로 할당자 들여다보기 (운영 주의)

`scripts/gdb/`의 스크립트는 운영 투입 전에 개발 DB에서 리허설하는 걸 전제로 만들었다.

```bash
# tcmalloc 통계 (MallocExtension_GetStats)
gdb -p $(pidof mariadbd) -batch -q -nx --readnever -x scripts/gdb/tcstats.gdb | grep -aE '^buf=|^ABORT|^MALLOC:'

# tcmalloc page heap 즉시 반환 — time의 real 값이 mariadbd 정지 시간의 상한이다
time gdb -p $(pidof mariadbd) -batch -q -nx --readnever -x scripts/gdb/tcrelease.gdb

# jemalloc 통계 (malloc_stats_print) — 출력은 mariadbd의 stderr, 즉 에러 로그에 남는다
gdb -p $(pidof mariadbd) -batch -q -nx --readnever -x scripts/gdb/jestats.gdb
```

- **gdb 8.1 미만의 함정**: 디버그 심볼이 없는 함수는 반환형을 `int`로 가정한다. `call malloc(65536)`의 64비트 포인터가 32비트로 잘려 `0xffffffffe26c2000` 같은 값이 되고, 그 주소에 쓰면 SIGSEGV와 "Attempt to free invalid pointer"가 난다. 실제로 한 개발 DB에서 겪었다(gdb NEWS 8.1 참고). 그래서 스크립트는 모든 호출을 **함수 포인터로 캐스팅**한다. `set unwindonsignal on`을 켜고, 포인터가 이상하면 아무것도 하지 않고 detach한다. gdb 7.11(심볼 없음)과 12.1에서 검증했다.
- **`--readnever`**: 심볼 로딩을 건너뛰어 attach 시간을 줄인다. 개발 DB에서 통계·회수가 각각 약 1초였다.
- **page heap freelist ≠ RSS**: freelist에는 한 번도 터치되지 않은 가상 영역도 포함된다. 개발 DB에서 freelist가 약 360 MiB(측정 시점에 따라 355~372)였는데 회수 후 RSS는 102 MiB만 줄었다. 300 MB를 할당해 30 MB만 쓰고 해제하면 RSS는 31 MB만 줄어드는 것으로 재현된다.
- attach하는 동안 mariadbd 전체가 멈춘다. 운영에서는 한가한 시간에, `gdb --version`을 확인한 뒤에 한다.

---

## 8. 시행착오

- **할당자를 먼저 확인하지 않았다.** 처음에는 glibc malloc으로 가정하고 `MALLOC_ARENA_MAX`나 `malloc_trim`을 검토했다. 실제로는 tcmalloc이었다. `SELECT @@version_malloc_library`, `/proc/PID/maps`의 라이브러리, `mysqld_safe`의 `malloc-lib`부터 본다.
- **docker-proxy 병목**: 처음 sysbench는 `-p 3310:3306` 포트 매핑으로 붙였다. docker-proxy가 CPU 330%를 쓰며 약 700 TPS에서 막혔다. 컨테이너 IP로 직접 붙자 3,000 TPS 이상이 나왔다. 할당자 비용은 처리량에 따라 달라지므로 이 차이가 결론을 바꾼다(tc_aggressive의 손해가 TPS -3% 수준에서 CPU 효율 -8~13%로 커졌다).
- **호스트 노이즈**: 같은 호스트에 다른 클러스터가 떠 있어 부하 평균이 20 안팎이었고, TPS가 라운드마다 ±10% 흔들렸다. 그 클러스터를 내린 뒤에도 WSL 자체의 변동이 남았다. 그래서 라운드 내 짝 비교와 TPS/CPU core를 주 지표로 썼다.
- **jemalloc 통계 출력 위치**: `malloc_stats_print(NULL, NULL, opts)`는 대상 프로세스의 stderr로 쓴다. gdb 화면에는 아무것도 안 나오고 에러 로그에 남는다. 옵션 문자열은 구버전 gdb를 위해 리터럴 대신 malloc한 버퍼에 한 글자씩 채웠다.

## 9. 한계

- WSL 한 대에서 합성 부하로 잰 값이다. 절대 수치는 참고용이고, 구성 간 **비율과 패턴**을 봐야 한다.
- 부하는 "큰 IN 리스트로 세션 메모리를 크게 썼다가 놓는" 패턴 하나다. 운영의 실제 피크 패턴과 다를 수 있다.
- 할당자 버전은 Ubuntu 22.04 패키지(tcmalloc 2.9.1, jemalloc 5.2.1) 기준이다. 다른 버전은 기본 동작이 다를 수 있다.
- 장시간 단편화(며칠~몇 주 가동)는 보지 않았다.

## 10. 다음에 해볼 것

- 개발 DB 한 대에 jemalloc + `background_thread:true`를 적용해 며칠 동안 RSS와 성능 보기 (`mysqld_safe`의 `malloc-lib` + `MALLOC_CONF` 환경변수). 2편 결과로 `dirty_decay_ms:1000`을 더한 설정을 추천한다
- ~~jemalloc `dirty_decay_ms` / `muzzy_decay_ms`와 `narenas`로 피크를 낮출 수 있는지~~ → [2편](README-part2.md)에서 확인했다. `muzzy_decay_ms`는 5.2.1 기본값이 이미 0이다
- tcmalloc을 유지할 경우 한가한 시간대 주기적 `ReleaseFreeMemory`의 정지 시간과 효과
- MariaDB에서 할당자 반환을 다루는 이슈(예: MDEV-35700) 추적

---

## 디렉터리 구조

```
mariadb-allocator/
├── README.md
├── README-part2.md            # 2편
├── docker/Dockerfile          # mariadb:<ver> + tcmalloc + jemalloc + gdb
├── docker/Dockerfile.dbg      # 2편 검증용: + libc6-dbg
├── conf/test.cnf              # 컨테이너 /etc/mysql/conf.d
├── scripts/
│   ├── setup.sh               # 이미지 빌드 + 데이터 볼륨
│   ├── gen_queries.py         # 부하 SQL → work/ (git 제외)
│   ├── load.sh                # 컨테이너 안에서 N세션 부하
│   ├── bench.py               # 메모리 반환 측정
│   ├── sb.py                  # sysbench 성능 측정
│   ├── run_all.sh             # 전체 실행
│   ├── summarize.py           # 집계 (짝 비교)
│   ├── make_charts.py         # 차트
│   ├── rss_breakdown.sh       # 실서버 smaps 분해
│   ├── run_part2.sh           # 2편 전체 실행 (glibc / jemalloc 튜닝 / 스레드 가설)
│   ├── summarize_part2.py     # 2편 집계 (라운드 번호로 짝 비교)
│   ├── make_charts_part2.py   # 2편 차트
│   ├── glibc_probe.sh         # 2편 glibc 아레나 내부 검증 (디버그 심볼 이미지)
│   └── gdb/{tcstats,tcrelease,jestats,glstats,gltrim,glarenas}.gdb
└── results/
    ├── summary-2026-11-12.json  # 본 실험 수치
    ├── memory.png, perf.png
    ├── summary-part2.json, part2-memory.png, part2-perf.png   # 2편
    ├── part2/                   # 2편 원본(jsonl, 실행 로그, glibc 검증 로그)
    └── smoke/                   # 재구성 후 확인 실행 원본(jsonl)
```
