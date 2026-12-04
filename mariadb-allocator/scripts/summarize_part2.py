#!/usr/bin/env python3
"""2편 집계: $RESULTS_DIR(기본 results/raw/part2)의 results.jsonl / sb_results.jsonl
- 메모리: 구성별 반복 평균. 피크는 VmHWM(프로세스 최대 RSS), 비교는 버퍼풀 제외 익명 RSS(anon_nonbp)
- 성능: 라운드 번호(SB_ROUND)로 묶어서 같은 라운드 tc_default / jemalloc_bg 대비 비율(짝 비교)
- 결과 표를 stdout(마크다운)으로, 수치를 results/summary-part2.json으로 남긴다.
사용: python3 scripts/summarize_part2.py [출력 json 경로]
"""
import json, os, statistics as st, sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.environ.get("RESULTS_DIR", os.path.join(ROOT, "results", "raw", "part2"))
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "results", "summary-part2.json")
mean = lambda xs: round(st.mean(xs), 1) if xs else None
rng = lambda xs: [round(min(xs), 1), round(max(xs), 1)] if xs else None
cfg = lambda label: label.split("_", 1)[1]  # "10.11.7_glibc_arena4" → "glibc_arena4"
summary = {"memory_mib": {}, "sysbench_paired": {}}

# ── 메모리 반환
if os.path.exists(f"{D}/results.jsonl"):
    by = defaultdict(list)
    for l in open(f"{D}/results.jsonl"):
        r = json.loads(l)
        by[cfg(r["label"])].append(r)
    print("## 메모리 반환 (MiB, 반복 평균)\n")
    print("| 구성 | n | 피크 RSS(HWM) | 고부하 후 RSS | 고부하 후 비BP 익명 | 경부하 후 비BP 익명 | PFS 비BP | 할당자 보유분(고부하 후) | 수동 회수 후 비BP 익명 [정지 s] | 스레드 | 고부하 문장/s |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for c, rs in by.items():
        g = lambda ph, k: [p[k] for r in rs for p in r["phases"] if p["phase"] == ph and p.get(k) is not None]
        ga = lambda ph, k: [p["alloc"][k] for r in rs for p in r["phases"] if p["phase"] == ph and k in p.get("alloc", {})]
        alloc = rs[0]["alloc"]
        if alloc == "tcmalloc":
            held = ("page heap free", ga("3_after_heavy_idle10s", "pageheap_free"))
        elif alloc == "jemalloc":
            held = ("resident-allocated", [round(p["alloc"]["resident"] - p["alloc"]["allocated"], 1)
                                           for r in rs for p in r["phases"]
                                           if p["phase"] == "3_after_heavy_idle10s" and "resident" in p["alloc"]])
        else:
            held = ("arena free(가상)", ga("3_after_heavy_idle10s", "held"))
        row = dict(alloc=alloc, n=len(rs), env=rs[0]["env"], args=rs[0]["args"],
                   peak_hwm=mean(g("2_heavy_load", "hwm")), peak_hwm_range=rng(g("2_heavy_load", "hwm")),
                   after_rss=mean(g("3_after_heavy_idle10s", "rss")),
                   after_anon_nonbp=mean(g("3_after_heavy_idle10s", "anon_nonbp")),
                   after_anon_nonbp_range=rng(g("3_after_heavy_idle10s", "anon_nonbp")),
                   light_anon_nonbp=mean(g("5_after_light", "anon_nonbp")),
                   pfs_nonbp=mean(g("3_after_heavy_idle10s", "pfs_nonbp")),
                   held_kind=held[0], held=mean(held[1]),
                   release_anon_nonbp=mean(g("6_after_manual_release", "anon_nonbp")),
                   release_rss=mean(g("6_after_manual_release", "rss")),
                   release_sec=mean(g("6_after_manual_release", "release_gdb_sec")),
                   threads=mean(g("3_after_heavy_idle10s", "threads")),
                   heavy_stmt_per_s=mean(g("2_heavy_load", "qps")),
                   arenas=mean(ga("3_after_heavy_idle10s", "arenas")),
                   bg_threads=mean(ga("3_after_heavy_idle10s", "bg_threads")),
                   alive=all(r["alive"] for r in rs))
        summary["memory_mib"][c] = row
        rel = f"{row['release_anon_nonbp']} [{row['release_sec']}]" if row["release_anon_nonbp"] is not None else "-"
        print(f"| {c} | {row['n']} | {row['peak_hwm']} {row['peak_hwm_range']} | {row['after_rss']} | **{row['after_anon_nonbp']}** "
              f"| {row['light_anon_nonbp']} | {row['pfs_nonbp']} | {held[0]} {row['held']} | {rel} | {row['threads']} | {row['heavy_stmt_per_s']} |")

# ── 성능 (라운드 내 짝 비교)
if os.path.exists(f"{D}/sb_results.jsonl"):
    rows = [json.loads(l) for l in open(f"{D}/sb_results.jsonl")]
    rounds = defaultdict(dict)
    for x in rows:
        rounds[x["round"]][cfg(x["label"])] = x
    for base in ("tc_default", "jemalloc_bg"):
        res = defaultdict(list)
        for rd, g in rounds.items():
            if base not in g:
                continue
            b = g[base]; btpc = b["tps"] / b["cpu_cores"]
            for c, x in g.items():
                res[c].append(dict(tps=x["tps"] / b["tps"], tpc=(x["tps"] / x["cpu_cores"]) / btpc,
                                   p95=x["p95_ms"] / b["p95_ms"], flt=x["minflt_per_s"], abs_tps=x["tps"],
                                   cores=x["cpu_cores"]))
        print(f"\n## sysbench 짝 비교 — {base} 대비 (라운드 {len(rounds)})\n")
        print("| 구성 | n | TPS 평균 | 사용 코어 | TPS 대비 평균 [최소~최대] | TPS/core 대비 평균 [최소~최대] | p95 대비 | minor fault/s |")
        print("|---|---|---|---|---|---|---|---|")
        out = {}
        for c, xs in sorted(res.items(), key=lambda kv: kv[0] != base):
            f = lambda k: [round((st.mean(x[k] for x in xs) - 1) * 100, 1), round((min(x[k] for x in xs) - 1) * 100, 1),
                           round((max(x[k] for x in xs) - 1) * 100, 1)]
            t, cc, p = f("tps"), f("tpc"), f("p95")
            # 최소~최대가 모두 같은 부호면 '일관'으로 표시
            consistent = c != base and (cc[1] > 0 or cc[2] < 0)
            out[c] = dict(n=len(xs), tps_abs=round(st.mean(x["abs_tps"] for x in xs)), cores=round(st.mean(x["cores"] for x in xs), 2),
                          tps=t, tps_per_core=cc, p95=p[0], minflt_per_s=round(st.mean(x["flt"] for x in xs)),
                          consistent_sign=consistent)
            mark = " ✱" if consistent else ""
            print(f"| {c} | {len(xs)} | {out[c]['tps_abs']} | {out[c]['cores']} | {t[0]:+.1f}% [{t[1]:+.1f}~{t[2]:+.1f}] | "
                  f"{cc[0]:+.1f}% [{cc[1]:+.1f}~{cc[2]:+.1f}]{mark} | {p[0]:+.1f}% | {out[c]['minflt_per_s']} |")
        summary["sysbench_paired"][base] = out
    print("\n✱ = 모든 라운드에서 부호가 같음(유의한 차이로 본다)")

json.dump(summary, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"\n→ {OUT}")
