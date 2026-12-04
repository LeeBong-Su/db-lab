#!/usr/bin/env python3
"""할당자 OS 반환 테스트 드라이버 (MariaDB 컨테이너)
사용법: bench.py LABEL [ENV=VAL ...] [--mysqld-option=VAL ...]
환경변수: BENCH_IMAGE(이미지), BENCH_VOL(데이터 볼륨), BENCH_ALLOC(tcmalloc|jemalloc|glibc),
          BENCH_HEAVY_SECS / BENCH_LIGHT_SECS(부하 시간, 기본 60/30), BENCH_REP(반복 번호, 기록용)
  - glibc는 LD_PRELOAD 없이 시스템 malloc(glibc ptmalloc2)을 쓴다.
  - '--'로 시작하는 인자는 mariadbd 옵션으로 넘긴다(예: --thread-cache-size=0).
  - 단계: 기준 → 고부하(60세션×60s) → 10초 유휴 → 경부하(4세션×30s) → (tcmalloc/glibc) 수동 회수
  - 단계별 RSS / smaps 분해 / PFS / 할당자 내부 통계를 $RESULTS_DIR/results.jsonl에 추가한다(기본 results/raw/).
  - 먼저 scripts/setup.sh로 이미지와 데이터 볼륨을 준비한다.
"""
import json, os, re, subprocess, sys, threading, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 실험 폴더 (scripts/의 상위)
RESULTS = os.environ.get("RESULTS_DIR", os.path.join(ROOT, "results", "raw"))
os.makedirs(RESULTS, exist_ok=True)
C = "mdb-alloc-bench"
IMAGE = os.environ.get("BENCH_IMAGE", "mdb-alloc:10.11.7")
VOL = os.environ.get("BENCH_VOL", "tcm-data")
ALLOC = os.environ.get("BENCH_ALLOC", "tcmalloc")
LIB = {"tcmalloc": "/usr/lib/x86_64-linux-gnu/libtcmalloc.so.4",
       "jemalloc": "/usr/lib/x86_64-linux-gnu/libjemalloc.so.2",
       "glibc": None}[ALLOC]  # glibc: LD_PRELOAD 없음
HEAVY = dict(sessions=60, seconds=int(os.environ.get("BENCH_HEAVY_SECS", 60)), files=["q_big_in.sql", "q_big_instr.sql"])
LIGHT = dict(sessions=4, seconds=int(os.environ.get("BENCH_LIGHT_SECS", 30)), files=["q_in.sql", "q_sort.sql", "q_join.sql"])
MiB = 1048576
# gdb가 멈추면(락 대기 등) 120초 뒤 끊는다
GDB = f"docker exec {C} timeout 120 gdb -p 1 -batch -q -nx --readnever -x /t/scripts/gdb"
RELEASE = {"tcmalloc": "tcrelease.gdb", "glibc": "gltrim.gdb"}.get(ALLOC)  # 수동 회수 스크립트


def sh(cmd, check=True, timeout=600):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError(f"{cmd}\n{r.stdout}\n{r.stderr}")
    return r.stdout


def sql(q):
    return sh(f"docker exec -i {C} mariadb -uroot -ppassword -N -e \"{q}\"").strip()


def host_pid():
    return int(sh(f"docker inspect -f '{{{{.State.Pid}}}}' {C}").strip())


def rss_mib(hp):
    for line in open(f"/proc/{hp}/status"):
        if line.startswith("VmRSS"):
            return round(int(line.split()[1]) / 1024, 1)


def proc_status(hp):
    """VmHWM(프로세스 수명 중 최대 RSS)과 스레드 수"""
    d = {}
    for line in open(f"/proc/{hp}/status"):
        k, _, v = line.partition(":")
        if k == "VmHWM":
            d["hwm"] = round(int(v.split()[0]) / 1024, 1)
        elif k == "Threads":
            d["threads"] = int(v)
    return d


def smaps_split(hp):
    """[heap] RSS와 '버퍼풀 제외 익명 RSS'(dd 플래그 없는 익명/[heap]/[stack]) 반환.
    tcmalloc은 sbrk 힙([heap]), jemalloc은 mmap 익명 영역을 쓰므로 비교는 anon_nonbp로 한다."""
    heap = anon = 0
    name, rss = "", 0
    for line in open(f"/proc/{hp}/smaps"):
        if re.match(r"^[0-9a-f]+-[0-9a-f]+ ", line):
            parts = line.split()
            name = parts[5] if len(parts) > 5 else ""
        elif line.startswith("Rss:"):
            rss = int(line.split()[1])
        elif line.startswith("VmFlags:"):
            dd = " dd" in line
            if name == "[heap]":
                heap += rss
            if (name == "" or name.startswith("[heap]") or name.startswith("[stack")) and not dd:
                anon += rss
    return round(heap / 1024, 1), round(anon / 1024, 1)


def tcstats():
    t0 = time.time()
    out = sh(f"{GDB}/tcstats.gdb", check=False)
    keys = {"in_use": "in use by application", "pageheap_free": "page heap freelist",
            "central_free": "central cache freelist", "thread_free": "thread cache freelists",
            "actual": "Actual memory used", "released": "released to OS"}
    st = {}
    for line in out.splitlines():
        for k, pat in keys.items():
            if line.startswith("MALLOC:") and pat in line:
                st[k] = round(int(re.search(r"(\d+)\s+\(", line).group(1)) / MiB, 1)
    st["gdb_sec"] = round(time.time() - t0, 2)
    st["abort"] = "ABORT" in out
    return st


def jestats():
    # jestats.gdb → malloc_stats_print 결과는 mariadbd stderr(docker logs)에 기록됨
    t0 = time.time()
    out = sh(f"{GDB}/jestats.gdb", check=False)
    sec = round(time.time() - t0, 2)
    time.sleep(0.5)
    logs = sh(f"docker logs --tail 200 {C} 2>&1").splitlines()
    lines = [l for l in logs if l.startswith("Allocated:")]
    bg = [l for l in logs if l.startswith("Background threads:")]
    st = {"gdb_sec": sec, "abort": "ABORT" in out}
    if bg:
        st["bg_threads"] = int(re.search(r"Background threads: (\d+)", bg[-1]).group(1))
    if lines:
        for k, v in re.findall(r"(\w+): (\d+)", lines[-1]):
            if k in ("Allocated", "active", "metadata", "resident", "mapped", "retained"):
                st[k.lower()] = round(int(v) / MiB, 1)
    return st


def glstats():
    # glstats.gdb → glibc malloc_stats() 결과도 mariadbd stderr(docker logs)에 기록됨
    n0 = len(sh(f"docker logs {C} 2>&1").splitlines())
    t0 = time.time()
    out = sh(f"{GDB}/glstats.gdb", check=False)
    sec = round(time.time() - t0, 2)
    time.sleep(0.5)
    new = sh(f"docker logs {C} 2>&1").splitlines()[n0:]
    # 주의: glibc 2.35 malloc_stats()는 'Total' 합계를 unsigned int로 더해서 4 GiB에서 넘친다.
    #       아레나별 값(각각 4 GiB 미만)을 직접 더하고, mmap 몫은 (Total - 아레나 합) mod 2^32로 구한다.
    ar_sys = ar_use = 0
    tot, section = {}, None
    for l in new:
        if re.match(r"^Arena \d+:", l):
            section = "arena"
        elif l.startswith("Total (incl. mmap):"):
            section = "total"
        elif "=" in l and section:
            k, _, v = l.partition("=")
            k, n = k.strip(), int(v.strip())
            if section == "arena":
                ar_sys += n if k == "system bytes" else 0
                ar_use += n if k == "in use bytes" else 0
            else:
                tot[k] = n
    st = {"gdb_sec": sec, "abort": "ABORT" in out,
          "arenas": sum(1 for l in new if re.match(r"^Arena \d+:", l))}
    if "system bytes" in tot:
        mmapped = (tot["system bytes"] - ar_sys) % 2**32  # 현재 mmap 청크 합(4 GiB 미만 가정)
        st.update(arena_system=round(ar_sys / MiB, 1), arena_in_use=round(ar_use / MiB, 1),
                  mmapped=round(mmapped / MiB, 1),
                  max_mmap_regions=tot.get("max mmap regions"),
                  max_mmap=round(tot.get("max mmap bytes", 0) / MiB, 1))
        st["held"] = round((ar_sys - ar_use) / MiB, 1)  # 아레나가 쥔 빈 공간(가상 크기, RSS와 같지 않음)
    return st


def alloc_stats():
    return {"tcmalloc": tcstats, "jemalloc": jestats, "glibc": glstats}[ALLOC]()


def pfs():
    r = sql("select round(sum(current_number_of_bytes_used)/1048576,1),"
            " round(sum(if(event_name='memory/innodb/buf_buf_pool',current_number_of_bytes_used,0))/1048576,1),"
            " round(max(if(event_name='memory/sql/thd::main_mem_root',high_number_of_bytes_used,0))/1048576,1)"
            " from performance_schema.memory_summary_global_by_event_name")
    tot, bp, mr_high = map(float, r.split())
    mu = float(sql("show global status like 'Memory_used'").split()[1]) / MiB
    return dict(pfs_total=tot, pfs_bufpool=bp, pfs_nonbp=round(tot - bp, 1),
                mainmemroot_high=mr_high, memory_used=round(mu, 1))


def snap(hp, phase):
    heap, anon = smaps_split(hp)
    s = dict(phase=phase, rss=rss_mib(hp), heap=heap, anon_nonbp=anon, **proc_status(hp), **pfs())
    s["alloc"] = alloc_stats()
    print(json.dumps(s, ensure_ascii=False), flush=True)
    return s


def run_load(hp, spec, label):
    peak = [0.0]
    stop = threading.Event()

    def sampler():
        while not stop.is_set():
            peak[0] = max(peak[0], rss_mib(hp) or 0)
            time.sleep(0.5)

    th = threading.Thread(target=sampler, daemon=True)
    th.start()
    t0 = time.time()
    n = sh(f"docker exec {C} bash /t/scripts/load.sh {spec['sessions']} {spec['seconds']} {' '.join(spec['files'])}",
           timeout=spec['seconds'] + 300).strip()
    el = time.time() - t0
    stop.set(); th.join()
    r = dict(phase=f"{label}_load", statements=int(n), sec=round(el, 1),
             qps=round(int(n) / el, 2), peak_rss=peak[0], **proc_status(hp))
    print(json.dumps(r, ensure_ascii=False), flush=True)
    return r


def main():
    label = sys.argv[1]
    envs = [a for a in sys.argv[2:] if not a.startswith("--")]
    margs = [a for a in sys.argv[2:] if a.startswith("--")]  # mariadbd 옵션
    sh(f"docker rm -f {C}", check=False)
    pre = [f"LD_PRELOAD={LIB}"] if LIB else []
    eflags = " ".join(f"-e {e}" for e in pre + ["MARIADB_ROOT_PASSWORD=password"] + envs)
    sh(f"docker run -d --name {C} --cap-add=SYS_PTRACE --security-opt seccomp=unconfined "
       f"{eflags} -v {VOL}:/var/lib/mysql -v {ROOT}/conf:/etc/mysql/conf.d:ro -v {ROOT}:/t:ro {IMAGE} {' '.join(margs)}")
    for _ in range(90):
        if subprocess.run(f"docker exec {C} mariadb -uroot -ppassword -e 'select 1'", shell=True,
                          capture_output=True).returncode == 0:
            break
        time.sleep(1)
    hp = host_pid()
    meta = dict(label=label, image=IMAGE, version=sql("select version()"),
                malloc=sql("select @@version_malloc_library"),
                env=sh(f"tr '\\0' '\\n' < /proc/{hp}/environ | grep -E '^(LD_PRELOAD|TCMALLOC_|MALLOC_)' || true").split(),
                args=margs, alloc=ALLOC, rep=os.environ.get("BENCH_REP"),
                thread_handling=sql("select @@thread_handling"), thread_cache_size=sql("select @@thread_cache_size"))
    print(json.dumps(meta, ensure_ascii=False), flush=True)
    # 버퍼풀 워밍업
    sql("select count(*), sum(length(pad)) from tcm.t; select count(*) from tcm.t2")
    res: dict = dict(meta, phases=[])
    res["phases"].append(snap(hp, "1_baseline"))
    res["phases"].append(run_load(hp, HEAVY, "2_heavy"))
    time.sleep(10)
    res["phases"].append(snap(hp, "3_after_heavy_idle10s"))
    res["phases"].append(run_load(hp, LIGHT, "4_light"))
    res["phases"].append(snap(hp, "5_after_light"))
    if RELEASE:
        # 수동 회수 (tcmalloc: tcrelease.gdb / glibc: gltrim.gdb) — 정지 시간과 RSS 변화
        t0 = time.time()
        out = sh(f"{GDB}/{RELEASE}", check=False)
        res["release_out"] = [l for l in out.splitlines() if re.search(r"malloc_trim=|ABORT|rror", l)]
        rel = round(time.time() - t0, 2)
        s = snap(hp, "6_after_manual_release")
        s["release_gdb_sec"] = rel
        res["phases"].append(s)
    res["alive"] = subprocess.run(f"docker exec {C} mariadb -uroot -ppassword -e 'select 1'", shell=True,
                                  capture_output=True).returncode == 0
    with open(os.path.join(RESULTS, "results.jsonl"), "a") as f:
        f.write(json.dumps(res, ensure_ascii=False) + "\n")
    sh(f"docker rm -f {C}", check=False)
    print("ALIVE" if res["alive"] else "DEAD", flush=True)


if __name__ == "__main__":
    main()
