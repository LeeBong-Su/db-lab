#!/usr/bin/env python3
"""$RESULTS_DIR(기본 results/raw/)의 results.jsonl / sb_results.jsonl 집계
- 메모리: 단계별 RSS / 비BP 익명 / 할당자 보유분
- 성능: 같은 라운드 안의 tc_default 대비 비율(짝 비교) — 호스트 노이즈 상쇄
"""
import json, os, statistics as st
from collections import defaultdict

D = os.environ.get("RESULTS_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "results", "raw"))

if os.path.exists(f"{D}/results.jsonl"):
    print("## 메모리 반환 (MiB)\n")
    print("| 버전/구성 | 피크 RSS | 고부하 후 RSS | 고부하 후 비BP 익명 | 경부하 후 비BP 익명 | PFS 비BP | 할당자 보유분 | 수동회수 후 RSS |")
    print("|---|---|---|---|---|---|---|---|")
    for l in open(f"{D}/results.jsonl"):
        r = json.loads(l)
        ph = {p["phase"]: p for p in r["phases"]}
        ld, h, lt = ph["2_heavy_load"], ph["3_after_heavy_idle10s"], ph["5_after_light"]
        a = h["alloc"]
        held = (f"page heap {a.get('pageheap_free')} / 반환 {a.get('released')}" if "pageheap_free" in a
                else f"resident-allocated {round(a.get('resident', 0) - a.get('allocated', 0), 1)} (bg {a.get('bg_threads')})")
        rel = ph.get("6_after_manual_release", {}).get("rss", "-")
        print(f"| {r['label']} | {ld['peak_rss']} | {h['rss']} | **{h['anon_nonbp']}** | {lt['anon_nonbp']} | {h['pfs_nonbp']} | {held} | {rel} |")

if os.path.exists(f"{D}/sb_results.jsonl"):
    rows = [json.loads(l) for l in open(f"{D}/sb_results.jsonl")]
    # 라운드 묶기: 같은 버전의 tc_default가 나올 때마다 새 그룹 시작
    groups, cur = [], None
    for x in rows:
        if x["label"].endswith("_tc_default"):
            cur = [x]; groups.append(cur)
        elif cur is not None:
            cur.append(x)
    res = defaultdict(list)
    for g in groups:
        base = g[0]; btpc = base["tps"] / base["cpu_cores"]
        for x in g:
            res[x["label"]].append(dict(tps=x["tps"] / base["tps"], tpc=(x["tps"] / x["cpu_cores"]) / btpc,
                                        p95=x["p95_ms"] / base["p95_ms"], flt=x["minflt_per_s"], abs_tps=x["tps"]))
    print(f"\n## sysbench 짝 비교 (라운드 {len(groups)//2 if groups else 0})\n")
    print("| 버전/구성 | n | TPS 평균 | TPS 대비 평균 [최소~최대] | TPS/core 대비 평균 [최소~최대] | p95 대비 | minor fault/s |")
    print("|---|---|---|---|---|---|---|")
    for lab, xs in res.items():
        f = lambda k: ((st.mean(x[k] for x in xs) - 1) * 100, (min(x[k] for x in xs) - 1) * 100, (max(x[k] for x in xs) - 1) * 100)
        t, c, p = f("tps"), f("tpc"), f("p95")
        print(f"| {lab} | {len(xs)} | {st.mean(x['abs_tps'] for x in xs):.0f} | {t[0]:+.1f}% [{t[1]:+.1f}~{t[2]:+.1f}] | "
              f"{c[0]:+.1f}% [{c[1]:+.1f}~{c[2]:+.1f}] | {p[0]:+.1f}% | {st.mean(x['flt'] for x in xs):.0f} |")
