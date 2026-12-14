#!/usr/bin/env python3
"""2부: THP 프로필별 처리량·메모리 측정.

사용:
  python3 scripts/bench.py setup VER                 # 데이터 볼륨 생성·적재 (버전당 1회)
  python3 scripts/bench.py run VER PROFILE [ROUND]   # 1회 측정 → results/raw/bench.jsonl

한 번 측정 = mongod 재기동 → 캐시 워밍업 → point / scan / churn 부하 → 유휴 관찰.
환경변수: N_DOCS(기본 3,000,000), CACHE_GB(5), DUR(30초), IDLE(120초), P_POINT/P_SCAN/P_CHURN(동시 클라이언트 수)
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime

from lab import CLIENT_CPUS, NET, RAW, ROOT, ThpGuard, append_jsonl, js, mongod_start, \
    mongod_stop, proc_cpu_seconds, proc_mem, sh, tcmalloc_stats, thp_apply

N_DOCS = int(os.environ.get("N_DOCS", 3_000_000))
CACHE_GB = float(os.environ.get("CACHE_GB", 5))
DUR = int(os.environ.get("DUR", 30))
IDLE = int(os.environ.get("IDLE", 120))
PAR = {"point": int(os.environ.get("P_POINT", 16)),
       "scan": int(os.environ.get("P_SCAN", 8)),
       "churn": int(os.environ.get("P_CHURN", 16))}
OUT = RAW / os.environ.get("BENCH_OUT", "bench.jsonl")
SERVER = "mthp-db"


def vol(ver):
    return f"mthp-data-{ver.replace('.', '')}"


def setup(ver):
    """빈 볼륨에 lab.t (문서 약 1KB × N_DOCS) 적재."""
    sh(f"docker volume create {vol(ver)}")
    mongod_start(SERVER, ver, volume=vol(ver), cache_gb=CACHE_GB)
    have = js(SERVER, "EJSON.stringify(db.getSiblingDB('lab').t.estimatedDocumentCount())")
    if have != N_DOCS:
        t = time.time()
        js(SERVER, f"""
          const c = db.getSiblingDB('lab').t; c.drop();
          const N = {N_DOCS}, B = 10000, pad = 'x'.repeat(900);
          for (let i = 0; i < N; i += B) {{
            const d = [];
            for (let j = i; j < Math.min(i + B, N); j++)
              d.push({{ _id: j, k: j % 1000, g: Math.floor(Math.random() * 1e6), pad: pad }});
            c.insertMany(d, {{ ordered: false }});
          }}
          print(EJSON.stringify(c.estimatedDocumentCount()));""", timeout=3600)
        print(f"[setup] {ver} 적재 {N_DOCS:,}건 {time.time() - t:.0f}s", flush=True)
    stats = js(SERVER, "EJSON.stringify(db.getSiblingDB('lab').t.stats({scale:1048576}), {relaxed:true})")
    print(f"[setup] size={stats['size']} MiB storage={stats['storageSize']} MiB", flush=True)
    mongod_stop(SERVER)


def clients(mode, t0):
    """CLIENT_CPUS에 고정한 클라이언트 컨테이너 하나에서 mongosh를 PAR[mode]개 띄운다."""
    cmd = ["docker", "run", "--rm", "--network", NET, "--cpuset-cpus", CLIENT_CPUS,
           "-v", f"{ROOT / 'scripts'}:/lab:ro",
           "-e", f"MODE={mode}", "-e", f"T0={int(t0 * 1000)}", "-e", f"DUR={DUR}",
           "-e", f"N_DOCS={N_DOCS}", "mongo:8.0", "sh", "-c",
           f"for i in $(seq {PAR[mode]}); do mongosh --quiet mongodb://{SERVER}/lab /lab/client.js & done; wait"]
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def phase(mode, pid):
    """부하 한 구간: 클라이언트 합계 + mongod CPU + 구간 중 메모리 피크."""
    t0 = time.time() + 8
    p = clients(mode, t0)
    while time.time() < t0:
        time.sleep(0.05)
    cpu0, peak = proc_cpu_seconds(pid), {"rss": 0, "anon": 0, "anon_huge": 0}
    while time.time() < t0 + DUR:
        m = proc_mem(pid)
        peak = {k: max(peak[k], m[k]) for k in peak}
        time.sleep(0.5)
    cpu = proc_cpu_seconds(pid) - cpu0
    out, _ = p.communicate(timeout=600)
    ops = docs = errors = 0
    for line in out.splitlines():
        if line.startswith("{"):
            r = json.loads(line)
            ops, docs, errors = ops + r["ops"], docs + r["docs"], errors + r["errors"]
        elif line.startswith("ERR"):
            print(f"  [{mode}] {line}", flush=True)
    res = {"ops": ops, "docs_per_s": round(docs / DUR), "ops_per_s": round(ops / DUR, 1),
           "cpu_s": round(cpu, 1), "docs_per_cpu_s": round(docs / cpu) if cpu else None,
           "errors": errors, "peak": peak, "after": proc_mem(pid), "tcmalloc": tcmalloc_stats(SERVER)}
    print(f"  {mode:5s} docs/s={res['docs_per_s']:>10,} cpu={cpu:6.1f}s errors={errors} "
          f"after rss={res['after']['rss']} huge={res['after']['anon_huge']}", flush=True)
    return res


def run(ver, profile, rnd):
    thp = thp_apply(profile)
    pid = mongod_start(SERVER, ver, volume=vol(ver), cache_gb=CACHE_GB)
    rec = {"ts": datetime.now().isoformat(timespec="seconds"), "version": ver, "profile": profile,
           "round": rnd, "thp": thp, "n_docs": N_DOCS, "cache_gb": CACHE_GB, "dur": DUR, "par": PAR}
    print(f"[run] {ver} {profile} round={rnd}", flush=True)
    # 워밍업: 컬렉션 전체를 캐시에 올린다
    t = time.time()
    for _ in range(2):
        js(SERVER, "db.getSiblingDB('lab').t.aggregate([{$match:{g:-1}},{$count:'n'}]).toArray(); print(1)")
    rec["warm_s"] = round(time.time() - t, 1)
    rec["warm"] = {"mem": proc_mem(pid), "tcmalloc": tcmalloc_stats(SERVER)}
    for mode in ("point", "scan", "churn"):
        rec[mode] = phase(mode, pid)
    # 유휴 관찰: 할당자가 돌려준 메모리가 RSS에 어떻게 반영되는지
    idle = []
    for i in range(0, IDLE + 1, 10):
        idle.append({"t": i, "mem": proc_mem(pid), "tcmalloc": tcmalloc_stats(SERVER)})
        if i < IDLE:
            time.sleep(10)
    rec["idle"] = idle
    print(f"  idle  rss {idle[0]['mem']['rss']} → {idle[-1]['mem']['rss']}, "
          f"huge {idle[0]['mem']['anon_huge']} → {idle[-1]['mem']['anon_huge']}, "
          f"unmapped {idle[0]['tcmalloc']['pageheap_unmapped']} → {idle[-1]['tcmalloc']['pageheap_unmapped']}",
          flush=True)
    mongod_stop(SERVER)
    append_jsonl(OUT, rec)


def main():
    cmd, ver = sys.argv[1], sys.argv[2]
    with ThpGuard():
        if cmd == "setup":
            setup(ver)
        elif cmd == "run":
            run(ver, sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 0)


if __name__ == "__main__":
    main()
