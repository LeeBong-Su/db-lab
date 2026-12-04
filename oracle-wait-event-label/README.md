# Oracle 12.2 → 19c 이관 뒤 `control file sequential read`가 10배? (`V$SESSION.EVENT` 이름표 문제)

운영 중인 Oracle 12.2.0.1 SE2 DB를 19c(19.33)로 이관한 날부터, 분 단위 대기 이벤트 모니터링에서
**`control file sequential read`가 하루 50회대 → 650회대로 늘었다.** 같은 날 **`PGA memory operation`은 650회대 → 0회**가 됐다.
controlfile I/O가 느려진 걸까, 19c 실행계획이 controlfile을 더 읽는 걸까? 이 폴더는 그 현상을 Docker로 재현하고 원인을 가른 실험이다.

- 실험일: 2026-12-04
- 버전: Oracle **12.2.0.1** SE2(RU 없음), **19.33**(19.3 + Database Release Update 19.33.0.0.261020, 패치 39915792)
- 수치: [`results/`](results/) 로그 전부, 운영 관찰값 [`results/ops_observation.json`](results/ops_observation.json), 차트: [`results/labels.png`](results/labels.png)

![운영 관찰과 재현](results/labels.png)

---

## 1. 한눈에 보는 결론

1. **성능 문제가 아니다.** 같은 수집 쿼리의 실행당 controlfile 읽기는 12.2와 19.33이 **똑같다**(12회, 한 번에 수 µs).
2. **원인은 집계 쿼리의 이름표다.** `V$SESSION.EVENT`는 세션이 대기 중이 아니면 "가장 최근에 기다린 이벤트"를 담는다.
   `STATE`를 보지 않고 `EVENT`로 세면, CPU로 도는 세션이 직전 대기 이름으로 세진다.
3. **버전마다 '직전 대기'가 다르다.** undo 사용량 쿼리는 `DBA_DATA_FILES`(controlfile 읽기) 다음에 `DBA_UNDO_EXTENTS`(대기 없는 CPU 처리)를 돈다.
   12.2는 그 사이에 `PGA memory operation` 대기를 찍어서 CPU 구간의 이름표가 PGA였다. 19.33은 그 대기를 찍지 않아 `control file sequential read`가 남는다.
4. **수집기 동시 기동 재현이 운영 모양과 같다.** 200회 중 12.2는 cfsr 5·PGA 103, 19.33은 cfsr 53·PGA 0.
5. **고칠 곳은 집계 쿼리다.** ASH처럼 `STATE='WAITING'`일 때만 이벤트 이름을 쓰고 나머지는 `ON CPU`로 세면,
   두 버전 모두 cfsr 0~1회 수준으로 내려가고 같은 구간이 `ON CPU`로 잡힌다.

| 구분 | 12.2.0.1 | 19.33 |
|---|---|---|
| undo 쿼리 실행당 controlfile 읽기 (fixed stats 없음) | 12회 | 12회 |
| 같은 조건, 한 번 읽는 데 걸린 시간 | 1.7 µs | 1.4 µs |
| 새 세션 1회 실행 중 `PGA memory operation` 대기 (10046) | 22회 | 2회 |
| 동시 기동 200회, 원래 쿼리: cfsr / PGA | 5 / 103 | 53 / 0 |
| 동시 기동 200회, 수정본: cfsr / ON CPU | 1 / 98 | 0 / 93 |

---

## 2. 배경: 운영에서 본 것

모니터링은 매분 :00에 셸 수집기 여러 개를 동시에 띄운다. 각 수집기는 sqlplus로 붙어 쿼리 하나를 돌리고 나간다. 이번에 엮인 건 두 개다.

- 수집기 A: undo 사용량([`sql/undo_usage.sql`](sql/undo_usage.sql))과 redo 그룹 상태([`sql/redo_status.sql`](sql/redo_status.sql))
- 수집기 B: Active 세션 대기 이벤트 집계([`sql/waitevent_naive.sql`](sql/waitevent_naive.sql)). SYS와 자기 세션만 빼고 `EVENT`로 묶는다.

이관 전후 13일 동안 수집기 B가 본 값은 아래와 같다(하루 중 그 이벤트가 찍힌 분 수, D0 = 이관일).

| D | -6 | -5 | -4 | -3 | -2 | -1 | **0** | 1 | 2 | 3 | 4 | 5 | 6 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| PGA memory operation | 633 | 633 | 648 | 651 | 669 | 677 | **2** | 0 | 0 | 0 | 0 | 1 | 1 |
| control file sequential read | 58 | 51 | 65 | 58 | 53 | 59 | **642** | 650 | 656 | 662 | 663 | 704 | 666 |
| 합 | 691 | 684 | 713 | 709 | 722 | 736 | 644 | 650 | 656 | 662 | 663 | 705 | 667 |

몇 가지가 눈에 띄었다.

- **두 이벤트가 자리만 바꿨고 합은 그대로다.** 같은 순간을 다른 이름으로 센 것으로 보였다.
- 값은 늘 세션 1개(COUNT=1)였고, 매분 :00에만, 시간대와 상관없이 시간당 21~37회로 고르게 찍혔다. 업무 세션이 아니라 **같은 순간에 도는 다른 수집기 세션**이다.
- 계단은 새 서버에서 수집이 시작된 바로 그 분에 시작됐다. 그 뒤 controlfile 레코드 섹션 확장이나 ARCHIVELOG 전환이 있었는데, 그 시점에도 빈도는 평탄했다.
- 같은 수집 쿼리를 쓰는 12c 서버 다섯 대는 지금도 `PGA memory operation`이 위다(주 5천~9천 회).

`x$kcc*` 기반 뷰(`DBA_DATA_FILES` → `v$dbfile`(`x$kccfn`)·`x$kccfe`, `v$log`)는 controlfile을 캐시 없이 매번 읽는다.
그래서 `control file sequential read` 자체는 이 쿼리에 원래 있는 이벤트다. 문제는 "실행당 읽기가 늘었나, 아니면 이름표만 바뀌었나"였다.

## 3. 환경

| 항목 | 값 |
|---|---|
| 호스트 | WSL2(커널 6.18), 22 vCPU, 31 GiB, Docker |
| 12.2 이미지 | `datagrip/oracle:12.2.0.1-se2-directio` — SE2, RU 없음, OPatch 12.2.0.1.6 |
| 19c 이미지 | `doctorkirk/oracle-19c:19.3`(19.3 EE, Oracle docker-images slim 빌드) + DB RU 39915792 → `oralab:19.33` |
| RU·OPatch | `p39922757_190000_Linux-x86-64.zip`(19.33 GI RU 묶음) 안의 DB RU 하위 패치만 적용, OPatch 12.2.0.1.56. **MOS에서 직접 받아야 한다**(레포에 없음) |
| DB | non-CDB `LAB`, AL32UTF8, SGA 3 GiB(ASMM), `filesystemio_options=none`, `db_files=200` |
| 데이터파일 | 22개 (SYSTEM·SYSAUX·UNDOTBS1·USERS 각 1 + APP_DATA 7, APP_INDEX 3, APP2_DATA 5, APP2_INDEX 2, MON_TS 1) — 운영 구성과 같은 개수 |
| 언두 | 20만 행 테이블을 20번 갱신해 익스텐트 689개(12.2) / 1,058개(19.33) |
| 측정 계정 | `MON`(create session, select any dictionary, alter session) — 운영 수집기처럼 비SYS |

두 버전 모두 이미지 기동 스크립트를 쓰지 않고 dbca로 직접 만들었다.
공식 docker-images 빌드는 첫 기동 때 CDB를 만들고, datagrip 이미지는 `FILESYSTEMIO_OPTIONS=DIRECTIO`를 강제하기 때문이다.

## 4. 실험 방법

### 4-1. 스크립트

| 파일 | 하는 일 |
|---|---|
| [`scripts/run.sh`](scripts/run.sh) | 호스트에서 실행. `patch19` → `up` → `createdb` → `bench` |
| [`scripts/gen_sql.py`](scripts/gen_sql.py) | `sql/*.sql`로 반복 측정·실행계획·샘플러·트레이스용 SQL을 `work/sql/`에 만든다 |
| [`scripts/container/patch_home.sh`](scripts/container/patch_home.sh) | 19.3 홈에 DB RU 적용(OPatch 교체, slim 이미지 jar 자리 채우기, prereq, apply) |
| [`scripts/container/createdb.sh`](scripts/container/createdb.sh) | non-CDB 생성, 데이터파일 22개, `MON` 계정, 언두 부하 |
| [`scripts/container/measure.sh`](scripts/container/measure.sh) | 문장마다 새 세션에서 50회 실행 → 실행당 cfsr 횟수·시간·경과 + `ALLSTATS LAST` 실행계획 |
| [`scripts/container/sim.sh`](scripts/container/sim.sh) | 수집기 A·B를 같은 순간에 띄우는 걸 N회 반복 → 수집기 B가 본 이벤트 분포 |
| [`scripts/container/sample.sh`](scripts/container/sample.sh) | undo 쿼리를 반복하는 세션을 5 ms 간격으로 샘플링 → `EVENT`·`STATE` 분포 |
| [`scripts/container/trace.sh`](scripts/container/trace.sh) | 새 세션에서 undo 쿼리 1회 → `v$session_event` + 10046 WAIT 순서 |
| [`scripts/plot.py`](scripts/plot.py) | `results/labels.png` |

### 4-2. 실행

```bash
cd oracle-wait-event-label
# MOS 에서 받은 zip 위치와 이름 (기본값은 run.sh 상단)
export PATCH_DIR=/mnt/c RU_ZIP=p39922757_190000_Linux-x86-64.zip \
       OPATCH_ZIP=p6880880_190000_Linux-x86-64.zip RU_SUB=39922757/39915792
scripts/run.sh patch19        # oralab:19.33 이미지 (약 6분)
scripts/run.sh all 122        # 12.2: 기동 + DB 생성(약 13분) + 측정
scripts/run.sh all 19         # 19.33: 기동 + DB 생성(datapatch 포함 약 15분) + 측정
python3 scripts/plot.py
scripts/run.sh down 122; scripts/run.sh down 19
```

`bench`는 fixed object 통계가 없는 생성 직후(S0)에 한 번 재고, `dbms_stats.gather_fixed_objects_stats` + shared pool flush 뒤(S2)에 한 번 더 잰다.

## 5. 결과

### 5-1. 실행당 controlfile 읽기 ([`results/measure_*.log`](results/))

문장마다 새 세션에서 워밍업 1회 뒤 50회를 돌린 평균이다. `cfsr`은 `control file sequential read`.

| 문장 | 12.2 S0 | 19.33 S0 | 12.2 S2 | 19.33 S2 |
|---|---|---|---|---|
| `undo_usage` (전체) | 12회 / 20.8 µs | 12회 / 16.2 µs | 8회 / 16.4 µs | 8회 / 11.5 µs |
| └ `DBA_DATA_FILES` 부분 | 12회 / 15.2 µs | 12회 / 11.7 µs | 8회 / 19.6 µs | 8회 / 7.5 µs |
| └ `DBA_UNDO_EXTENTS` 부분 | 0회 | 0회 | 0회 | 0회 |
| `redo_status` (`v$log`) | 16회 / 13.4 µs | 16회 / 18.4 µs | 16회 / 17.4 µs | 16회 / 18.0 µs |
| `undo_usage` 실행 1회 경과 | 1.4 ms | 1.4 ms | 1.0 ms | 1.0 ms |

S0 = 생성 직후(fixed object 통계 없음), S2 = `gather_fixed_objects_stats` 뒤.

- **두 버전의 횟수가 같다.** controlfile 읽기는 전부 `DBA_DATA_FILES` 쪽에서 나오고, `DBA_UNDO_EXTENTS`는 하나도 안 읽는다.
- 실행계획도 X$ 연산 단위까지 같다. `DBA_DATA_FILES`의 UNION ALL 두 가지에서 `X$KCCFN`을 FULL로 한 번씩 읽는다(Starts=1).
  fixed stats를 모으면 첫 가지의 `X$KCCFN`이 Starts=0이 돼서 12회가 8회로 준다. 이것도 두 버전이 같다.
- 한 번 읽는 데 1~2 µs다. 이 환경은 `filesystemio_options=none`이라 controlfile이 OS 페이지 캐시에 있다.

### 5-2. 수집기 동시 기동 재현 ([`results/sim_*.log`](results/))

수집기 A(undo → redo)와 수집기 B(대기 이벤트 집계)를 같은 순간에 띄우는 걸 200회 반복하고, B가 본 이벤트를 세션 수로 합쳤다.

| 이벤트 | 12.2 원래 쿼리 | 19.33 원래 쿼리 | 12.2 수정본 | 19.33 수정본 |
|---|---|---|---|---|
| `PGA memory operation` | 103 | 0 | 3 | 1 |
| `control file sequential read` | 5 | 53 | 1 | 0 |
| `ON CPU` | 0 | 0 | 98 | 93 |
| `log file sync` | 18 | 18 | 15 | 17 |
| 기타 | 2 | 4 | 5 | 2 |
| **수집기 A 세션 합 (PGA + cfsr + ON CPU)** | 108 | 53 | 102 | 94 |

`log file sync`는 두 버전·두 쿼리에서 비슷하게(15~18) 나온다. 새로 붙은 수집기 세션이 로그온 직후 기다리는 커밋 대기로 보이고, 이번 비교와는 상관없다.

**원래 쿼리는 19.33에서 수집기 세션을 덜 센다.** 12.2는 원래 쿼리(PGA+cfsr 108)와 수정본(ON CPU 98)이 비슷한데, 19.33은 원래 쿼리 53, 수정본 93이다.
원래 쿼리의 `EVENT NOT LIKE 'SQL*Net message%'` 때문이다. 쿼리 호출을 막 받아 CPU로 도는 구간은 직전 대기가 `SQL*Net message from client`라서
원래 쿼리에서는 아예 빠진다. 12.2는 파스·실행 초반에도 `PGA memory operation`을 찍어서 이 구간이 PGA로 잡혔고, 19.33은 그게 없어서 빠진다.
운영에서는 이관 전후 하루 평균 합이 709 → 664로 6%쯤만 줄었다. 운영 쪽 `DBA_UNDO_EXTENTS` CPU 구간이 더 길어서 이 앞부분 비중이 작았던 것으로 본다.

원래 쿼리로 세면 같은 수집기 세션이 12.2에선 `PGA memory operation`, 19.33에선 `control file sequential read`로 잡힌다.
수정본으로 세면 두 버전 모두 `ON CPU`로 잡힌다. 운영에서 이관 전후로 본 모양 그대로다.

포착 횟수 자체는 실행마다 꽤 흔들린다. 두 수집기의 타이밍이 겹쳐야 잡히는 측정이라 그렇다(옆에서 패치 작업이 돌 때 돌린 100회 예비 실행은 20~55회).
그래서 비교는 같은 실행 안에서 **어떤 이름으로 잡혔나**만 본다.

### 5-3. 반복 실행 세션 샘플링 ([`results/sample_*.log`](results/))

한 세션이 `undo_usage`를 2만 번 돌리는 동안 다른 세션에서 5 ms 간격으로 `v$session`을 봤다.

| | 12.2 | 19.33 |
|---|---|---|
| Active로 잡힌 샘플 | 1,710 | 2,174 |
| `EVENT = control file sequential read`, `STATE = WAITED SHORT TIME` | 98.7% | 98.9% |
| `EVENT = control file sequential read`, `STATE = WAITING` | 1.3% | 1.1% |

`EVENT`만 보면 이 세션은 거의 내내 controlfile을 기다리는 것처럼 보인다. 실제로 기다리는 중이었던 건 1% 남짓이다.
나머지는 "마지막 대기가 0.01초 미만이었다(`WAITED SHORT TIME`)"는 뜻이고, 그 시간에 세션은 CPU에서 `DBA_UNDO_EXTENTS`를 처리하고 있었다.
같은 PGA를 계속 쓰는 반복 실행이라 여기서는 12.2도 `PGA memory operation`이 끼지 않는다.

### 5-4. 새 세션 1회 실행의 대기 순서 ([`results/trace_*.log`](results/))

수집기처럼 새로 붙은 세션에서 `undo_usage`를 한 번 돌리고 10046 level 8로 본 대기 순서다(연속된 같은 이벤트는 묶음, 커서 PARSING ~ CLOSE 구간).

```
12.2.0.1                                  19.33
  [PARSE]                                   [PARSE]
  PGA memory operation                      [EXEC]
  [EXEC]                                    SQL*Net message to client
  SQL*Net message to client                 asynch descriptor resize
  PGA memory operation x13                  Disk file operations I/O x2
  asynch descriptor resize                  control file sequential read x8   ← 마지막 대기
  Disk file operations I/O x2               (CPU: DBA_UNDO_EXTENTS 처리)
  PGA memory operation                      [FETCH]
  control file sequential read x4           PGA memory operation
  PGA memory operation                      SQL*Net message from client
  control file sequential read x4
  PGA memory operation x4                 ← 마지막 대기
  (CPU: DBA_UNDO_EXTENTS 처리)
  [FETCH]
  PGA memory operation
  SQL*Net message from client
```

10046에서 WAIT 줄은 그 대기가 속한 호출(PARSE/EXEC/FETCH) 줄보다 먼저 찍힌다. 그래서 `[EXEC]` 뒤에 나오는 대기들은 첫 FETCH 호출 안에서 일어난 것이다.
`v$session_event`로 보면 같은 1회 실행에서 'Other' 클래스 대기(`PGA memory operation`이 속한 클래스)가 12.2는 32회, 19.33은 3회였다.

## 6. 분석

### `EVENT`는 "지금 기다리는 것"이 아니다

Oracle 문서의 `V$SESSION.EVENT` 정의는 이렇다. *"If the session is currently waiting, then the resource or event for which the session is waiting.
If the session is not in a wait, then the resource or event for which the session most recently waited."*
`STATE`가 `WAITING`이 아니면(`WAITED SHORT TIME`, `WAITED KNOWN TIME` …) 그 세션은 대기 중이 아니고 CPU에서 돌고 있다
([Oracle 19c Reference: V$SESSION](https://docs.oracle.com/en/database/oracle/oracle-database/19/refrn/V-SESSION.html)).
ASH가 `SESSION_STATE`로 `ON CPU`와 `WAITING`을 나누는 것도 이 때문이다.

`EVENT`로만 묶는 집계는 CPU로 도는 Active 세션을 "직전에 기다린 이벤트"로 센다. 그 세션이 직전에 무엇을 기다렸는지는
쿼리 모양과 Oracle 내부 구현에 달려 있다. 그래서 같은 쿼리라도 버전이 바뀌면 이름이 바뀔 수 있다.

### 왜 하필 이 수집기 세션인가

수집기 B는 매분 :00에 다른 수집기들과 같이 뜬다. sqlplus 기동과 로그온 시간이 비슷해서, B의 집계 쿼리가 도는 순간에
수집기 A가 `undo_usage`를 실행하고 있는 경우가 많다. 그 쿼리는 controlfile 읽기(수 µs씩 8~12번) 뒤에 대기 없이 CPU로
`DBA_UNDO_EXTENTS`를 처리하는 구간이 대부분이다. B가 보는 순간은 거의 이 CPU 구간이고, 그때 `EVENT`에는 직전 대기가 남아 있다.

- 12.2.0.1은 controlfile을 읽은 뒤 CPU 구간에 들어가기 직전에 `PGA memory operation`을 찍는다(작업 영역 할당으로 보인다). 그래서 이름표가 PGA다.
- 19.33은 그 자리에 `PGA memory operation`을 찍지 않는다. 직전 대기가 `control file sequential read`로 남는다.

운영 수치에서 두 이벤트의 합이 이관 전후로 그대로였던 게 이 설명과 맞는다. 같은 순간을 다른 이름으로 센 것이다.
controlfile I/O가 느려졌거나 실행계획이 바뀐 게 아니라는 건 5-1이 보여준다.

### 12c 서버들의 `PGA memory operation`도 같은 이름표다

같은 수집 쿼리를 쓰는 12c 서버들에서 `PGA memory operation`이 상위에 있는 것도 같은 현상이다. 이 서버들을 19c로 올리면
같은 날 `control file sequential read`로 자리가 바뀔 것이다. 미리 알고 있으면 이관 당일에 놀랄 일이 하나 준다.

### 수정 방향

[`sql/waitevent_ash.sql`](sql/waitevent_ash.sql)처럼 `STATE='WAITING'`일 때만 `EVENT`를 쓰고 나머지는 `ON CPU`로 센다.
SQL*Net 대기 제외도 `STATE='WAITING'`일 때만 적용해야 한다. 원래 쿼리는 `EVENT NOT LIKE 'SQL*Net message%'`라서,
클라이언트 호출을 막 받아 CPU로 도는 세션(직전 대기가 `SQL*Net message from client`)까지 빼 버린다.

바꾸면 그래프에 `ON CPU` 계열이 새로 생기고, 12c 서버의 `PGA memory operation`도 대부분 사라진다.
이력 비교를 위해서는 모든 서버를 한 번에 바꾸는 게 낫다. 수집기 자기 계정 세션을 아예 빼고 싶으면 `USERNAME` 조건에 그 계정을 넣는다.

## 7. 시행착오

1. **`--init` 없이 띄운 컨테이너에서 dbca가 ORA-600으로 죽었다.** `--entrypoint sleep ... infinity`로 띄우면 PID 1(sleep)이
   좀비를 거두지 않는다. dbca가 인스턴스를 내렸다 올릴 때 SMCO가 좀비로 남았고, Oracle은 그걸 아직 살아 있다고 보고
   `ORA-00600 [ksb_shut_detached_process3], [SMCO], [30], [300]`을 냈다. `docker run --init`(tini)으로 해결했다.
2. **slim 이미지에 RU가 안 올라갔다.** Oracle docker-images의 slim 빌드는 `assistants/dbua` 등을 지운다. 19.33 RU의 jar action이
   `dbma.jar does not exists or is not writeable`로 `CheckApplicable`에서 실패했다. 재현과 무관한 DBUA라서 빈 jar로 자리만 채웠다.
3. **받은 RU는 GI RU 묶음이었다.** DB 홈에는 하위 패치 중 `Database Release Update`(39915792)만 올렸다. OCW·ACFS·DBWLM·Tomcat은 GI 홈용이다.
4. **datagrip 12.2 이미지는 `FILESYSTEMIO_OPTIONS=DIRECTIO`를 강제한다.** 기동 스크립트(`runOracle.sh`)를 쓰지 않고 dbca로 직접 만들어
   두 버전의 I/O 설정을 맞췄다.
5. **처음에 12c 버전을 잘못 짚었다.** "12c"만 듣고 12.1.0.2 이미지를 받았는데, 운영은 12.2.0.1이었다. 재현은 릴리스·RU·에디션을
   먼저 확인하고 시작해야 한다.
6. **`set -o pipefail`에서 `| head`가 스크립트를 죽였다.** `opatch version | head -1`에서 head가 먼저 닫히자 opatch가 SIGPIPE를 받아
   exit 141이 됐다. 끝까지 읽는 `sed -n 1p`로 바꿨다.
7. **운영에서 세션 녹화로는 못 잡았다.** 5초 간격 Active 세션 녹화를 :00에 맞춰 걸었지만, 수집기 세션은 수 ms만 살아서 샘플이 비켜 갔다.
   문장 식별은 이런 녹화보다 재현 쪽이 빠르다.
8. **PL/SQL 연관 배열 카운터에서 NO_DATA_FOUND가 났다.** 없는 키를 `nvl(c(k),0)`로 읽으면 예외가 난다. `c.exists(k)`로 확인하고 올린다.
9. **처음 가설(fixed object 통계, controlfile I/O 경로)은 틀렸다.** 둘 다 실행당 횟수·시간을 바꾸는 가설인데, 5-1에서 버전 간 차이가 없었다.
   운영 수치에서 다른 이벤트가 같은 폭으로 줄어든 걸 먼저 봤으면 더 빨리 갔을 것이다.

## 8. 한계

- 19c 이미지는 **EE**다. 운영은 SE2다. 대기 계측은 커널 쪽 동작이라 에디션 영향은 작다고 보지만, SE2에서 직접 확인하지 않았다.
- 19c 홈의 OCW는 19.3 그대로고, DBUA jar 자리는 빈 jar다. DB RU 이외 구성요소는 운영과 다르다.
- 12.2.0.1은 RU 없는 기본 릴리스다. 운영 12.2의 RU 수준과 다를 수 있다.
- **`PGA memory operation`을 언제부터 안 찍게 됐는지는 확인하지 않았다.** 19.3 원본이나 18c에서 이미 바뀌었는지, 19.x 어느 RU에서 바뀌었는지 모른다.
  이 동작 변화를 설명한 Oracle 문서도 찾지 못했다. 여기서는 트레이스로 관찰한 사실만 적었다.
- WSL2 위 Docker라서 controlfile이 페이지 캐시에 있다. 실제 디스크 지연은 반영되지 않는다(이번 결론에는 영향 없음).
- 언두 익스텐트는 700~1,100개 수준이다. 운영보다 적어서 `DBA_UNDO_EXTENTS` CPU 구간이 짧다. 운영에서는 이 구간이 더 길어 포착률이 더 높았을 수 있다.

## 9. 다음에 해볼 것

- [ ] 19.3 원본(RU 없음)으로 같은 트레이스를 떠서 `PGA memory operation`이 언제 사라졌는지 좁히기
- [ ] 12.2.0.1에 RU(예: 2019-10)를 올려 같은 모양인지 확인
- [ ] 19c SE2 이미지로 재확인
- [ ] `filesystemio_options=setall`(direct I/O)에서 실행당 controlfile 읽기 시간 비교

## 디렉터리 구조

```
oracle-wait-event-label/
├── README.md
├── sql/                     # 측정 대상 쿼리 (수집 쿼리 패턴 + 수정본)
├── scripts/
│   ├── run.sh               # 호스트 실행 진입점
│   ├── gen_sql.py           # work/sql/ 생성
│   ├── plot.py              # results/labels.png
│   └── container/           # 컨테이너 안에서 도는 스크립트 (/lab 마운트)
├── results/                 # 측정 로그, 운영 관찰값, 차트
└── work/                    # (gitignore) 생성 SQL, 비밀번호 파일, 실행 로그
```
