# MongoDB 8.0은 왜 THP를 켜라고 할까: 7.0 vs 8.0 기동 경고·huge page·성능 비교

MongoDB 8.0을 새로 설치하고 mongosh로 붙었더니 기동 경고가 세 줄 떴다. 하나는 인증이 꺼져 있다는 경고였고, 나머지 둘은 THP(Transparent Huge Pages) 커널 설정을 바꾸라는 경고였다.
7.0까지는 공식 문서가 **"THP를 끄라"** 고 했는데, 8.0은 반대로 **"켜고 세부 값을 맞추라"** 고 한다.
이 폴더는 7.0과 8.0을 THP 설정별로 Docker에서 띄워서, 경고가 어떻게 나오는지와 huge page 사용량·메모리·처리량이 실제로 어떻게 달라지는지 비교한 실험이다.

- 실험일: 2026-12-14
- 버전: MongoDB **7.0.50**, **8.0.40** (공식 Docker 이미지), mongosh 2.14.3
- 수치: [`results/summary.json`](results/summary.json), 원본: [`results/2026-12-14/`](results/2026-12-14/), 차트: [`results/hugepages.png`](results/hugepages.png), [`results/perf.png`](results/perf.png)

![huge page 비율](results/hugepages.png)
![처리량](results/perf.png)

---

## 1. 한눈에 보는 결론

1. **경고는 커널 THP 값만 바꿔도 그대로 재현된다.** RHEL 계열 커널 기본값(`enabled=always`, `defrag=madvise`, `max_ptes_none=511`)에서 8.0은 `defrag`와 `max_ptes_none`을 바꾸라는 경고 두 줄을 띄운다. 처음 본 화면과 같다. 같은 설정에서 7.0은 **THP를 `never`로 바꾸라고** 경고한다. 두 버전이 같은 커널 설정을 두고 정반대로 경고한다.
2. **권고가 뒤집힌 이유는 메모리 할당기다.** THP `always`에서 WiredTiger 캐시를 3GB 채우면 **8.0은 RSS의 97%가 huge page였고, 7.0은 2%였다.** 8.0의 새 TCMalloc은 2MB로 정렬된 1GB 영역을 잡아서 처음부터 huge page로 채운다. 7.0의 gperftools TCMalloc은 `[heap]` 하나를 늘려 가며 쓰는데, 이 영역은 THP를 켜도 거의 4KB 페이지로 남는다.
3. **Ubuntu 기본값(`madvise`)에서는 8.0도 huge page를 하나도 쓰지 못한다(0%).** mongod가 `MADV_HUGEPAGE`를 요청하지 않으니 `never`와 같은 상태다. 8.0 경고는 `madvise`를 `"never"`로 표시하는데, 소스에 값이 고정돼 있어서 생기는 표시다. 실제 동작만 보면 틀린 말도 아니다.
4. **8.0에서 THP를 켜면 RSS가 약 290MiB(약 +10%) 늘었다.** 할당기가 실제로 쓰는 양은 3,205MiB로 같았다. 할당기가 비워 둔 공간까지 2MB 단위로 실제 메모리가 붙기 때문이다.
5. **처리량 이득은 이 환경에서 노이즈와 구분되지 않았다.** point 조회 때 mongod CPU가 THP를 켠 6회 모두 1~2% 적긴 했다. 하지만 `never`와 메모리 상태가 똑같은 `madvise`도 never 대비 -2.6~-4.7% 흔들렸다. 캐시 3GB, 8코어, 20초 측정 규모에서는 구글이 보고한 수 % 수준의 이득을 가려낼 수 없었다.
6. **8.0 권고값(`defer+madvise`, `max_ptes_none=0`)과 RHEL 기본값(`always`)의 차이는 보이지 않았다.** 메모리와 처리량이 같았다. 이 두 값은 메모리가 조각나고 압박받는 장시간 운영을 위한 설정이라 이번 실험 범위 밖이다.
7. 덤으로, **부하가 끝난 뒤 할당기가 쥐고 있는 메모리는 7.0이 훨씬 컸다.** 7.0은 page heap free가 469~503MiB였고 60초 동안 OS에 돌려준 양이 0이었다. 8.0은 253~273MiB였고 60초 동안 약 40~75MiB를 돌려줬다. [mariadb-allocator](../mariadb-allocator/)에서 본 gperftools TCMalloc의 "돌려주지 않는" 동작이 MongoDB 7.0에서도 보인다.

| 구성 | THP 경고 | 캐시 3GB 후 huge page 비율 | 워밍업 후 RSS | 처리량 (never 대비) | 판단 |
|---|---|---|---|---|---|
| 7.0 never | 없음 | 0% | 2,906 MiB | 기준 | 7.0 권고 |
| 7.0 always | `never`로 바꾸라 | 2% | 2,908 MiB | 유의차 없음 | 짧은 측정에서는 무해. huge page도 거의 안 씀 |
| 8.0 never | 3줄 | 0% | 2,937 MiB | 기준 | 경고만 남음 |
| 8.0 madvise (Ubuntu 기본) | 3줄 (`enabled`를 `never`로 표시) | 0% | 2,937 MiB | 노이즈 폭 (-3 ~ -5%) | 사실상 never |
| 8.0 always (RHEL 기본) | 2줄 (`defrag`, `max_ptes_none`) | 97% | 3,226 MiB | 유의차 없음 | **처음 본 경고 화면** |
| 8.0 권고 (`always`+`defer+madvise`+`0`) | 없음 | 97% | 3,227 MiB | 유의차 없음 | 공식 권고. RSS 약 +10%는 감안 |

---

## 2. 배경: 권고가 뒤집힌 이유

### 2-1. 7.0까지: THP를 끄라

7.0 문서는 "DB 워크로드는 메모리 접근이 연속적이지 않고 흩어져 있어서 THP를 켜면 성능이 나빠지는 경우가 많다"며 `enabled`와 `defrag`를 모두 `never`로 두라고 했다([MongoDB 7.0 문서](https://www.mongodb.com/docs/v7.0/tutorial/transparent-huge-pages/)).
실제로 문제가 된 건 할당기와 커널이 서로 반대로 움직이는 구조였다.

- 구버전 TCMalloc은 huge page를 고려하지 않고 작은 페이지 단위로 `MADV_DONTNEED`를 써서 메모리를 OS에 돌려준다. 구글도 이 `madvise()` 때문에 RAM 대부분이 huge page로 온전히 남지 못했다고 적었다([Temeraire 설계 문서](https://github.com/google/tcmalloc/blob/master/docs/temeraire.md)).
- 반대로 커널의 khugepaged는 기본값 `max_ptes_none=511` 때문에, 2MB 구간에 4KB 페이지가 한 장만 남아 있어도 다시 2MB huge page로 합친다. 할당기는 메모리를 돌려줬다고 보고하는데 RSS가 다시 차오르는 현상이 gperftools 이슈로 보고돼 있다([gperftools #1073](https://github.com/gperftools/gperftools/issues/1073)).

### 2-2. 8.0부터: THP를 켜고 세부 값을 맞추라

8.0은 TCMalloc을 스레드별 캐시를 쓰는 구버전에서 CPU별 캐시를 쓰는 신버전(tcmalloc-google)으로 바꿨다. 릴리스 노트에도 이 변경이 기존 THP 권고에 직접 영향을 준다고 적혀 있다([8.0 릴리스 노트](https://www.mongodb.com/docs/manual/release-notes/8.0/)).
신버전에는 huge page를 고려해서 설계한 할당기(Temeraire)가 들어 있다. 작은 할당은 이미 쓰고 있는 huge page 안에 채우고, 메모리를 돌려줄 때도 huge page 단위로 통째로 돌려준다. 구글 전사에 적용했을 때 애플리케이션 RPS는 7.7% 올랐고, TLB miss로 멈추는 시간은 6%, 단편화로 버려지는 메모리는 26% 줄었다([OSDI '21](https://www.usenix.org/conference/osdi21/presentation/hunter)).

8.0이 요구하는 값은 MongoDB가 따로 정한 게 아니다. 구글 TCMalloc 문서가 "TCMalloc heavily relies on Transparent Huge Pages"라며 이 환경에서 빌드·테스트한다고 적은 값과 같다([TCMalloc tuning](https://google.github.io/tcmalloc/tuning.html), [MongoDB 8.0 문서](https://www.mongodb.com/docs/manual/administration/tcmalloc-performance/)).

| 파일 | 7.0 권고 | 8.0 권고 |
|---|---|---|
| `/sys/kernel/mm/transparent_hugepage/enabled` | `never` | `always` |
| `/sys/kernel/mm/transparent_hugepage/defrag` | `never` | `defer+madvise` |
| `/sys/kernel/mm/transparent_hugepage/khugepaged/max_ptes_none` | (언급 없음) | `0` |
| `/proc/sys/vm/overcommit_memory` | (언급 없음) | `1` (경고 대상은 아님) |

### 2-3. 경고가 나오는 조건 (소스)

- 8.0 ([`startup_warnings_mongod.cpp` r8.0.4](https://github.com/mongodb/mongo/blob/r8.0.4/src/mongo/db/startup_warnings_mongod.cpp)): tcmalloc-google을 쓸 때 `enabled`가 `always`가 아니면 경고 9068900을 낸다. 이때 현재 값은 실제 값과 상관없이 `"never"`로 고정 출력된다. `defrag`가 `defer+madvise`가 아니면 9068900을 한 줄 더 내고, `max_ptes_none`이 0이 아니면 8640302를 낸다.
- 7.0 ([`startup_warnings_mongod.cpp` r7.0.28](https://github.com/mongodb/mongo/blob/r7.0.28/src/mongo/db/startup_warnings_mongod.cpp)): `enabled`가 `always`면 9068900 "For customers running MongoDB 7.0 … desiredValue: never"를 낸다. 같은 ID를 쓰지만 권고 방향은 반대다.

---

## 3. 환경

| 항목 | 값 |
|---|---|
| 호스트 | WSL2 (Oracle Linux 9.5), 커널 6.18.58.1-microsoft-standard-WSL2, 22 vCPU / 31 GiB, Docker 29.9.3 |
| 이미지 | 공식 `mongo:7.0`(7.0.50, glibc 2.35, allocator `tcmalloc`), `mongo:8.0`(8.0.40, glibc 2.39, allocator `tcmalloc-google`) |
| per-CPU 캐시 | 8.0 이미지는 `GLIBC_TUNABLES=glibc.pthread.rseq=0`이 기본으로 들어 있고, `serverStatus().tcmalloc.usingPerCPUCaches: true`를 확인했다 |
| mongod | `--wiredTigerCacheSizeGB 5`, CPU 0-7(8코어)에 고정, 인증 없음(실험용) |
| 부하 클라이언트 | `mongo:8.0` 이미지의 mongosh, CPU 8-21에 고정. 같은 도커 네트워크에서 컨테이너 이름으로 직접 붙었다(포트 매핑 없음) |
| 데이터 | `lab.t` 300만 건 × 약 1KB. 캐시 안 크기 2,684 MiB (디스크 약 180 MiB) |

> 8.0 릴리스 노트에는 리눅스 커널 6.19~7.0.13에서 지금 들어 있는 TCMalloc 때문에 MongoDB가 크래시할 수 있고 7.0.14부터 해결됐다는 경고가 있다. 이 실험의 커널(6.18)은 해당 범위가 아니다.

---

## 4. 실험 방법

### 4-1. 스크립트

| 파일 | 역할 |
|---|---|
| `scripts/lab.py` | 공통 헬퍼. THP 프로필 적용/복원(`ThpGuard`), mongod 기동, mongosh 실행, `/proc` 측정 |
| `scripts/warnings.py` | 1부. THP 프로필 4개 × 버전 2개마다 빈 DB로 띄워서 `getLog: "startupWarnings"`를 그대로 남긴다 |
| `scripts/bench.py setup VER` | 데이터 볼륨을 만들고 300만 건을 넣는다(버전당 약 20초) |
| `scripts/bench.py run VER PROFILE ROUND` | 2부 1회 측정. 재기동 → 워밍업 → point / scan / churn → 유휴 60초 관찰 |
| `scripts/client.js` | mongosh 부하 클라이언트. 모든 프로세스가 같은 시각(`T0`)에 시작하고 끝난다 |
| `scripts/run_all.sh` | 2부 전체. 6개 구성 × `ROUNDS`. 라운드마다 시작 구성을 한 칸씩 민다 |
| `scripts/vma_check.py` / `vma_top.py` | 캐시를 채운 뒤 mongod 메모리 영역(VMA)별 RSS·AnonHugePages를 본다. `vma_top.py PID`는 실서버에서도 읽기만 한다 |
| `scripts/summarize.py` | 집계. 처리량은 **같은 라운드·같은 버전 never 대비 비율**(짝 비교)로 계산한다 |
| `scripts/make_charts.py` | `results/summary.json` → 차트 |

### 4-2. THP 프로필

| 이름 | `enabled` | `defrag` | `max_ptes_none` | 의미 |
|---|---|---|---|---|
| `never` | never | never | 511 | MongoDB 7.0 이하 권고 |
| `madvise` | madvise | madvise | 511 | Ubuntu·WSL 커널 기본값 |
| `always` | always | madvise | 511 | RHEL 계열 커널 기본값 |
| `tcm` | always | defer+madvise | 0 | MongoDB 8.0 권고 (= TCMalloc 테스트 환경) |

THP는 커널 전역 설정이라 호스트에서 바꾼다. 컨테이너 안에서는 바꿀 수 없다. 측정마다 값을 적용하고, 같은 조건에서 huge page를 확보할 수 있도록 `compact_memory`를 한 번 실행한다. 스크립트가 끝나면(실패해도) 원래 값으로 되돌린다.

### 4-3. bench.py 한 회

1. THP 프로필 적용 → mongod 재기동(캐시가 빈 상태)
2. 워밍업: 컬렉션 전체 스캔 2회. 이 시점의 RSS·AnonHugePages를 기록한다
3. `point` 20초: 클라이언트 16개가 임의의 `_id` 100개씩 `$in` 조회(프로젝션 `g`라 문서 본문까지 읽는다)
4. `scan` 20초: 클라이언트 8개가 일치하는 문서가 없는 조건으로 컬렉션 전체를 스캔
5. `churn` 20초: 클라이언트 16개가 20만 건 범위를 5만 그룹으로 `$group` + `$push`(서버 힙을 크게 잡았다 놓는다, 디스크 spill 금지)
6. 유휴 60초: 10초마다 RSS·AnonHugePages·`serverStatus().tcmalloc`를 기록

부하 구간마다 mongod 누적 CPU 시간(`/proc/PID/stat`)을 재서 **docs/CPU초**도 계산한다. point 구간에서는 서버가 8코어 중 약 7코어를 썼다. mongosh 클라이언트가 처리량 상한일 수 있어서, 처리량과 CPU 효율을 같이 본다.

### 4-4. 실행

```bash
cd mongodb-thp
# 호스트 THP를 바꾸므로 root로 실행한다
python3 scripts/warnings.py                                  # 1부, 약 1분
python3 scripts/bench.py setup 8.0 && python3 scripts/bench.py setup 7.0
ROUNDS=3 DUR=20 IDLE=60 scripts/run_all.sh > results/raw/run_all.log 2>&1   # 2부, 약 55분
python3 scripts/vma_check.py always                          # VMA 모양
python3 scripts/summarize.py                                 # results/raw/*.jsonl → summary.json
python3 scripts/make_charts.py                               # matplotlib 필요

# 커밋한 원본으로 다시 집계
python3 scripts/summarize.py results/2026-12-14/warnings.jsonl results/2026-12-14/bench.jsonl
```

---

## 5. 결과

### 5-1. 기동 경고

THP 관련 경고만 추렸다(원본: [`results/2026-12-14/warnings.jsonl`](results/2026-12-14/warnings.jsonl)). `thp/`는 `/sys/kernel/mm/transparent_hugepage/`를 줄인 것이다.

| THP 프로필 | 버전 | THP 경고 (현재 → 권고) | 유휴 RSS / AnonHugePages (MiB) |
|---|---|---|---|
| never | 7.0.50 | 없음 | 151 / 0 |
| never | 8.0.40 | `thp/enabled: never → always`<br>`thp/defrag: never → defer+madvise`<br>`thp/khugepaged/max_ptes_none: 511 → 0` | 182 / 0 |
| madvise | 7.0.50 | 없음 | 151 / 0 |
| madvise | 8.0.40 | `thp/enabled: never → always` ← **실제 값은 madvise**<br>`thp/defrag: madvise → defer+madvise`<br>`thp/khugepaged/max_ptes_none: 511 → 0` | 183 / 0 |
| always | 7.0.50 | `thp: always → never` | 161 / 54 |
| always | 8.0.40 | `thp/defrag: madvise → defer+madvise`<br>`thp/khugepaged/max_ptes_none: 511 → 0` | 200 / 98 |
| tcm | 7.0.50 | `thp: always → never` | 161 / 56 |
| tcm | 8.0.40 | 없음 | 200 / 96 |

THP와 무관한 경고도 같이 나왔다.

- `22120` Access control is not enabled: 모든 조합. 인증을 켜면 사라진다.
- `22184` Soft rlimits for open file descriptors too low (1024 < 64000): 모든 조합. Docker 기본 `nofile`이 1024라서 나온다. `--ulimit nofile=64000:64000`으로 띄우면 된다.
- `8386700` We suggest setting swappiness to 0 or 1: **8.0만** 낸다(호스트 `vm.swappiness=60`).

### 5-2. huge page 비율과 메모리 영역 모양

캐시 3GB를 채운 뒤 `always`에서 본 VMA 상위 항목이다(원본: [`vma_always.txt`](results/2026-12-14/vma_always.txt), 8.0 권고값: [`vma_tcm.txt`](results/2026-12-14/vma_tcm.txt)).

```
===== mongo 7.0 / THP always / 워밍업 직후 / THP_enabled: 1
VMA 291개, RSS 2,908 MiB, AnonHugePages 56 MiB
  size MiB   rss MiB  huge MiB   2M정렬 THPelig  name
   2,861.2   2,820.0      54.0      N       1  [heap]

===== mongo 8.0 / THP always / 워밍업 직후 / THP_enabled: 1
VMA 316개, RSS 3,227 MiB, AnonHugePages 3,118 MiB
  size MiB   rss MiB  huge MiB   2M정렬 THPelig  name
   1,024.0   1,024.0   1,024.0      Y       1  [anon:tcmalloc_region_NORMAL]
   1,022.0   1,022.0   1,022.0      Y       1  [anon:tcmalloc_region_NORMAL]
   1,026.0     996.0     996.0      Y       1  [anon:tcmalloc_region_NORMAL]
      72.0      72.0      72.0      Y       1  [anon:tcmalloc_region_NORMAL]
```

- 7.0은 힙이 `[heap]`(brk 영역) 하나다. THP 대상(`THPeligible 1`)이고 프로세스 단위로 THP를 끄지도 않았는데(`THP_enabled: 1`) huge page는 2.8GB 중 54MB뿐이다.
- 8.0은 TCMalloc이 이름을 붙인 1GB짜리 영역(`tcmalloc_region_NORMAL`)을 2MB 경계에 맞춰 잡고, 거의 전부 huge page로 채운다.
- 두 버전 모두 `madvise`와 `never`에서는 huge page가 0이었다. mongod가 `MADV_HUGEPAGE`를 요청하지 않는다는 뜻이다.

### 5-3. 메모리 (MiB, 3라운드 평균)

| 버전 | THP | 워밍업 후 RSS | AnonHugePages | huge 비율 | churn 피크 RSS | 유휴 끝 RSS | 할당자 사용 중 | RSS − 사용 중 |
|---|---|---|---|---|---|---|---|---|
| 7.0 | never | 2,906 | 0 | 0.0% | 3,512 | 3,510 | 2,910 | 600 |
| 7.0 | always | 2,908 | 53 | 1.8% | 3,530 | 3,530 | 2,909 | 621 |
| 8.0 | never | 2,937 | 0 | 0.0% | 3,299 | 3,248 | 3,208 | 40 |
| 8.0 | madvise | 2,937 | 0 | 0.0% | 3,297 | 3,241 | 3,205 | 36 |
| 8.0 | always | **3,226** | 3,118 | 96.7% | 3,586 | **3,539** | 3,205 | **334** |
| 8.0 | tcm | **3,227** | 3,119 | 96.7% | 3,588 | **3,536** | 3,205 | **331** |

"할당자 사용 중"은 `serverStatus().tcmalloc.generic.current_allocated_bytes`다. "RSS − 사용 중"에는 바이너리·스택 같은 힙 밖 메모리(수십 MiB)도 섞여 있으니, 절댓값보다 같은 버전 안에서 비교한다.

유휴 60초 동안 할당자가 쥐고 있던 메모리(라운드별 범위)는 다음과 같다.

| 버전 | page heap free | OS에 돌려준 양 (unmapped) |
|---|---|---|
| 7.0 (never/always) | 469 ~ 503 MiB, 변화 없음 | 0.5 ~ 1.3 MiB, 변화 없음 |
| 8.0 (전 구성) | 253 ~ 273 MiB → 60초 뒤 226 ~ 254 MiB | 4.8 MiB → 60초 뒤 46 ~ 80 MiB |

### 5-4. 처리량 (3라운드 짝 비교)

한 라운드에서 6개 구성을 연달아 돌리고, 라운드마다 순서를 한 칸씩 밀어 3라운드를 반복했다. 절대값은 라운드 평균이고, 비율은 **같은 라운드·같은 버전 never 대비** 평균 [최소 ~ 최대]다.

| 버전 | THP | point docs/s | scan docs/s | point docs/CPU초 | scan docs/CPU초 | churn docs/s |
|---|---|---|---|---|---|---|
| 7.0 | never | 548,406 | 23,250,000 | 기준 | 기준 | 기준 |
| 7.0 | always | 539,709 | 23,300,000 | -1.5% [-3.9 ~ +2.1] | +1.0% [-1.5 ~ +4.5] | +2.0% [-2.9 ~ +4.6] |
| 8.0 | never | 474,959 | 33,050,000 | 기준 | 기준 | 기준 |
| 8.0 | madvise | 461,041 | 31,500,000 | -2.6% [-4.4 ~ -0.5] | -4.7% [-12.6 ~ +1.0] | -1.2% [-13.8 ~ +8.6] |
| 8.0 | always | 481,467 | 31,850,000 | +3.0% [+0.6 ~ +4.8] | -3.9% [-8.7 ~ +1.4] | -6.6% [-28.5 ~ +9.5] |
| 8.0 | tcm | 474,247 | 33,350,000 | +1.5% [-0.6 ~ +3.7] | +0.7% [-2.4 ~ +2.5] | +2.4% [-3.9 ~ +10.3] |

- `madvise`는 huge page가 0%라 메모리 상태가 `never`와 같다. 그런데도 never 대비 -2.6~-4.7%가 나왔다. **이 정도가 이 환경의 측정 노이즈**다. 원래 Ubuntu 기본값을 보려고 넣은 구성이었는데, 결과적으로 노이즈를 재는 대조군 역할을 했다.
- 이 노이즈를 넘는 차이는 없었다. 그나마 일관된 신호는 point 구간의 mongod CPU다. THP를 켠 6회(always·tcm)가 136.8~138.2초, 끈 6회(never·madvise)가 139.2~140.1초로 범위가 겹치지 않았다(평균 -1.5%). 처리량은 거의 같았다.
- scan 구간은 모든 구성에서 8코어를 다 썼고(약 160 CPU초), 처리량이 라운드마다 ±7% 흔들렸다.
- 7.0과 8.0의 절대 처리량 차이(scan 23M vs 33M, churn 2.6M vs 1.2M docs/s)는 쿼리 엔진 차이라서 이 실험에서는 비교하지 않는다.

---

## 6. 분석

### 7.0은 왜 THP를 켜도 huge page를 거의 못 받나 (추정)

커널은 페이지 폴트가 났을 때, 그 주소를 포함한 2MB 정렬 구간 전체가 VMA 안에 있어야 huge page를 준다. 7.0의 gperftools TCMalloc은 brk로 `[heap]`을 조금씩 늘려 가며 바로 쓴다. 새로 쓰는 주소는 늘 힙 끝 근처라서 2MB 구간이 힙 밖으로 삐져나가 4KB 페이지로 채워지는 것으로 보인다. 한 번 4KB로 채워진 곳은 khugepaged가 나중에 합치기 전까지 그대로 남는다.
그래서 7.0에서 THP 효과는 khugepaged의 백그라운드 병합으로만 들어온다. 그 병합이 2-1의 "할당기는 쪼개고 커널은 합치는" 충돌 지점이다. 이번처럼 짧은 측정에서는 병합이 거의 일어나지 않아 7.0 `always`가 `never`와 같은 결과를 냈다. brk 증가 단위는 strace로 확인하지 못했다(이 호스트에 strace가 없다).

### 8.0 + THP는 왜 RSS가 10% 가까이 늘었나

8.0에서 할당자가 쓰는 양(3,205MiB)과 page heap free(약 240MiB)는 THP 설정과 상관없이 같았다. 다른 건 RSS뿐이다. `never`에서는 free 공간 중 한 번도 건드리지 않은 4KB 페이지가 RSS에 잡히지 않는다. `always`에서는 2MB 구간의 첫 폴트 때 2MB 전체가 붙어서, free 공간까지 RSS가 된다. 그래서 "RSS − 사용 중"이 40MiB에서 330MiB로 늘었다.
huge page를 쓰는 대가로 빈 공간까지 메모리를 내주는 것이고, 운영에서는 캐시 크기를 정할 때 이만큼 여유를 둬야 한다.

### 처리량 차이는 왜 작았나

huge page의 이득은 TLB miss가 줄어드는 데서 나온다. 이번 부하는 다음 이유로 그 비중이 작았던 것으로 본다.

- point 조회는 요청마다 쿼리 파싱, 플랜, BSON 처리 비용이 크다.
- scan은 순차 접근이라 하드웨어 prefetch가 TLB miss를 가린다.
- 워킹셋이 3GB 남짓이다.

구글의 수치는 수천 대 규모 측정에서 나온 값이고, 측정 단위도 애플리케이션 RPS다. 20초 × 3라운드로 그 크기의 차이를 노이즈와 구분하기는 어렵다.

### 그럼 7.0 시절 권고는 틀렸나

이번 측정에서 7.0 `always`는 무해했다. huge page를 거의 쓰지 않아서 RSS도 처리량도 `never`와 같았다. 7.0 시절 권고가 경계한 건 khugepaged 병합, 메모리가 조각난 상태에서의 compaction 지연, 그리고 그에 따른 RSS 부풀음이다. 셋 다 오래 돌려야 나타나는 현상이라 이 실험으로는 판단할 수 없다.
분명한 건 두 가지다. 7.0 할당기는 THP 덕을 볼 구조가 아니고, 8.0 할당기는 THP를 켜야 설계대로 huge page를 쓴다. 권고가 뒤집힌 근거는 이것으로 충분하다.

---

## 7. 운영에 적용할 때

- **8.0은 공식 권고대로 맞춘다.** [MongoDB 문서의 systemd 유닛](https://www.mongodb.com/docs/manual/administration/tcmalloc-performance/)을 쓰고, 적용한 뒤 **mongod를 재시작해야** 경고가 사라진다. 경고는 기동할 때 한 번만 판정한다.
- **RHEL 계열은 `enabled`가 이미 `always`다.** `defrag`와 `max_ptes_none` 두 값만 바꾸면 THP 경고가 없어진다. tuned를 쓰면 부팅 때 값이 덮어써지니 커스텀 프로필도 같이 만든다.
- **Docker로 띄웠다면 호스트에서 바꾼다.** 컨테이너 안에서는 바꿀 수 없다. Ubuntu·WSL 기본값(`madvise`)이면 mongod는 huge page를 전혀 쓰지 못한다.
- **메모리 예산을 다시 본다.** 이번 실험에서는 THP를 켜자 RSS가 약 10% 늘었다(2,937 → 3,227 MiB). WiredTiger 캐시를 메모리에 빠듯하게 잡았다면 여유를 확인한다.
- **한 호스트에 7.0 이하와 8.0을 같이 두지 않는다.** THP는 프로세스별로 나눌 수 없어서, 7.0 경고와 8.0 경고 중 하나는 반드시 남는다.
- 커널 6.19~7.0.13은 8.0 크래시 이슈가 있으니 `uname -r`을 확인한다(8.0 릴리스 노트).

---

## 8. 시행착오

- **`madvise`인데 경고가 `never`라고 했다.** 처음에는 스크립트가 THP 값을 잘못 읽은 줄 알았다. `/sys` 값을 다시 확인하고 소스를 보니, 8.0은 `enabled`가 `always`가 아니면 현재 값을 `"never"`로 고정해서 출력한다. 경고 문구만 보고 호스트 설정을 판단하면 안 된다.
- **노이즈 대조군이 필요했다.** `always`가 point에서 +3.0%로 나와서 THP 효과처럼 보였다. 하지만 상태가 같은 `madvise`가 -2.6%로 나와서 그 정도는 노이즈라고 판단했다. 짝 비교만으로는 부족하고, "차이가 없어야 하는 구성"을 하나 넣어 두는 게 좋다.
- **클라이언트를 컨테이너 네트워크로 붙였다.** [mariadb-allocator](../mariadb-allocator/)에서 docker-proxy가 병목이 됐던 경험 때문에, 포트 매핑 없이 같은 도커 네트워크에서 컨테이너 이름으로 붙었다. 서버와 클라이언트는 CPU를 나눠 고정했다.
- **THP는 호스트 전역이다.** 실험 중에는 같은 WSL의 다른 프로세스도 영향을 받는다. 그래서 `ThpGuard`로 실패해도 원래 값을 되돌리게 했고, 실험 동안 다른 DB 컨테이너는 띄우지 않았다.

## 9. 한계

- WSL 한 대에서 합성 부하로 잰 값이다. 절대 수치는 참고만 하고, 구성 간 **패턴**을 본다.
- 측정이 짧다(구간당 20초, 유휴 60초, 3라운드). 장시간 단편화, khugepaged 병합, compaction 지연, `max_ptes_none`이 막아 주는 RSS 부풀음은 보지 못했다. 8.0 권고값과 `always`의 차이가 안 보인 것도 이 때문일 수 있다.
- 워킹셋이 3GB다. 수십 GB 캐시를 쓰는 운영 서버에서는 TLB 효과가 더 클 수 있다.
- point 처리량은 mongosh 클라이언트가 상한일 수 있다. 그래서 CPU 효율을 같이 봤다.
- WSL 커널(6.18)의 메모리 관리 동작은 배포판 커널과 다를 수 있다.

## 10. 다음에 해볼 것

- 캐시 20GB 이상, 랜덤 접근 위주 부하에서 THP 효과 다시 재기(가능하면 `perf stat -e dTLB-load-misses`로 TLB miss를 직접 센다)
- 몇 시간 동안 churn을 반복하면서 `always`(511)와 8.0 권고(0)의 RSS 추이, khugepaged CPU 비교
- 7.0 `[heap]` 증가 단위를 strace로 확인하고, khugepaged 스캔을 빠르게 했을 때 7.0 `always`의 병합량·RSS·지연 보기

---

## 디렉터리 구조

```
mongodb-thp/
├── README.md
├── scripts/
│   ├── lab.py            # 공통: THP 적용/복원, mongod 기동, /proc 측정
│   ├── warnings.py       # 1부: 기동 경고 수집
│   ├── bench.py          # 2부: setup / run (point·scan·churn·유휴)
│   ├── client.js         # mongosh 부하 클라이언트
│   ├── run_all.sh        # 2부 전체 실행
│   ├── vma_check.py      # 캐시 채운 뒤 VMA 모양 (7.0 / 8.0)
│   ├── vma_top.py        # PID의 VMA별 RSS·AnonHugePages (읽기만)
│   ├── summarize.py      # 집계 (짝 비교) → results/summary.json
│   └── make_charts.py    # 차트
└── results/
    ├── summary.json
    ├── hugepages.png, perf.png
    └── 2026-12-14/       # 원본: warnings.jsonl, bench.jsonl, run_all.log, vma_*.txt
```

## 참고 자료

- [MongoDB 7.0: Disable Transparent Huge Pages (THP)](https://www.mongodb.com/docs/v7.0/tutorial/transparent-huge-pages/)
- [MongoDB 8.0: TCMalloc Performance Optimization for a Self-Managed Deployment](https://www.mongodb.com/docs/manual/administration/tcmalloc-performance/)
- [MongoDB 8.0 Release Notes](https://www.mongodb.com/docs/manual/release-notes/8.0/)
- [mongo r8.0.4 `startup_warnings_mongod.cpp`](https://github.com/mongodb/mongo/blob/r8.0.4/src/mongo/db/startup_warnings_mongod.cpp), [r7.0.28](https://github.com/mongodb/mongo/blob/r7.0.28/src/mongo/db/startup_warnings_mongod.cpp)
- [Google TCMalloc: Performance Tuning (System-Level Optimizations)](https://google.github.io/tcmalloc/tuning.html)
- [Google TCMalloc: Temeraire, Hugepage-Aware Allocator](https://github.com/google/tcmalloc/blob/master/docs/temeraire.md)
- [Hunter et al., "Beyond malloc efficiency to fleet efficiency: a hugepage-aware memory allocator", OSDI '21](https://www.usenix.org/conference/osdi21/presentation/hunter)
- [gperftools #1073: max_ptes_none brokenness](https://github.com/gperftools/gperftools/issues/1073)
