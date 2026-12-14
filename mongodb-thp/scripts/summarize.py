#!/usr/bin/env python3
"""results/raw/{warnings,bench}.jsonl → results/summary.json + 표(마크다운) 출력.

처리량은 같은 라운드·같은 버전의 never 대비 비율(짝 비교)로 본다.
"""
import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "results" / "raw"
SRC_W = Path(sys.argv[1]) if len(sys.argv) > 1 else RAW / "warnings.jsonl"
SRC_B = Path(sys.argv[2]) if len(sys.argv) > 2 else RAW / "bench.jsonl"
OUT = ROOT / "results" / "summary.json"
PROFILES = ["never", "madvise", "always", "tcm"]


def load(p):
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def warnings_table(rows):
    """프로필 × 버전 → 경고 요약 (접근 제어·rlimit처럼 THP와 무관한 것은 따로 표시)."""
    out = []
    for r in rows:
        thp_w = []
        for w in r["warnings"]:
            a = w["attr"]
            if w["id"] == 9068900:
                f = a["sysfsFile"].replace("/sys/kernel/mm/transparent_hugepage", "thp")
                thp_w.append(f"{f}: {a['currentValue']} → {a['desiredValue']}")
            elif w["id"] == 8640302:
                thp_w.append(f"thp/khugepaged/max_ptes_none: {a['currentValue']} → 0")
        out.append({"profile": r["profile"], "version": r["version"], "allocator": r["allocator"],
                    "ids": [w["id"] for w in r["warnings"]], "thp_warnings": thp_w,
                    "idle_rss": r["mem"]["rss"], "idle_anon_huge": r["mem"]["anon_huge"],
                    "per_cpu_caches": r["tcmalloc"]["per_cpu"]})
    return out


def span(xs):
    return {"mean": round(st.mean(xs), 2), "min": round(min(xs), 2), "max": round(max(xs), 2), "n": len(xs)}


def bench_table(rows):
    by = {}
    for r in rows:
        by.setdefault((r["version"], r["profile"]), {})[r["round"]] = r
    res = []
    for (ver, prof), rr in sorted(by.items(), key=lambda kv: (kv[0][0], PROFILES.index(kv[0][1]))):
        recs = list(rr.values())
        row = {"version": ver, "profile": prof, "rounds": sorted(rr)}
        row["warm_rss"] = round(st.mean(x["warm"]["mem"]["rss"] for x in recs))
        row["warm_huge"] = round(st.mean(x["warm"]["mem"]["anon_huge"] for x in recs))
        row["huge_pct"] = round(100 * row["warm_huge"] / row["warm_rss"], 1)
        for m in ("point", "scan", "churn"):
            row[f"{m}_docs_per_s"] = round(st.mean(x[m]["docs_per_s"] for x in recs))
            row[f"{m}_docs_per_cpu_s"] = round(st.mean(x[m]["docs_per_cpu_s"] for x in recs))
        row["churn_peak_rss"] = round(st.mean(x["churn"]["peak"]["rss"] for x in recs))
        row["idle_end_rss"] = round(st.mean(x["idle"][-1]["mem"]["rss"] for x in recs))
        row["idle_end_allocated"] = round(st.mean(x["idle"][-1]["tcmalloc"]["allocated"] for x in recs))
        row["idle_end_unmapped"] = round(st.mean(x["idle"][-1]["tcmalloc"]["pageheap_unmapped"] for x in recs))
        row["idle_overhead"] = row["idle_end_rss"] - row["idle_end_allocated"]
        # 짝 비교: 같은 라운드·같은 버전의 never 대비 %
        base = by.get((ver, "never"), {})
        for m, k in (("point", "docs_per_s"), ("scan", "docs_per_s"), ("point", "docs_per_cpu_s"),
                     ("scan", "docs_per_cpu_s"), ("churn", "docs_per_s")):
            xs = [100 * (rr[n][m][k] / base[n][m][k] - 1) for n in rr if n in base]
            if prof != "never" and xs:
                row[f"vs_never_{m}_{k}"] = span(xs)
        res.append(row)
    return res


def pct(s):
    return f"{s['mean']:+.1f}% [{s['min']:+.1f} ~ {s['max']:+.1f}]"


def main():
    summary = {}
    if SRC_W.exists():
        summary["warnings"] = warnings_table(load(SRC_W))
        print("\n### 기동 경고 (THP 관련만)\n")
        print("| THP 프로필 | 버전 | 할당자 | THP 경고 | 유휴 RSS / AnonHugePages (MiB) |")
        print("|---|---|---|---|---|")
        for w in summary["warnings"]:
            tw = "<br>".join(f"`{x}`" for x in w["thp_warnings"]) or "없음"
            print(f"| {w['profile']} | {w['version']} | {w['allocator']} | {tw} | {w['idle_rss']} / {w['idle_anon_huge']} |")
    if SRC_B.exists():
        summary["bench"] = bench_table(load(SRC_B))
        print("\n### 메모리 (MiB, 라운드 평균)\n")
        print("| 버전 | THP | 워밍업 후 RSS | AnonHugePages | huge 비율 | churn 피크 RSS | 유휴 끝 RSS | 할당자 사용 중 | RSS − 사용 중 |")
        print("|---|---|---|---|---|---|---|---|---|")
        for r in summary["bench"]:
            print(f"| {r['version']} | {r['profile']} | {r['warm_rss']:,} | {r['warm_huge']:,} | {r['huge_pct']}% | "
                  f"{r['churn_peak_rss']:,} | {r['idle_end_rss']:,} | {r['idle_end_allocated']:,} | {r['idle_overhead']:,} |")
        print("\n### 처리량 (라운드 평균) / never 대비 [최소 ~ 최대]\n")
        print("| 버전 | THP | point docs/s | scan docs/s | point docs/CPU초 대비 | scan docs/CPU초 대비 | churn docs/s 대비 |")
        print("|---|---|---|---|---|---|---|")
        for r in summary["bench"]:
            g = lambda k: pct(r[k]) if k in r else "기준"
            print(f"| {r['version']} | {r['profile']} | {r['point_docs_per_s']:,} | {r['scan_docs_per_s']:,} | "
                  f"{g('vs_never_point_docs_per_cpu_s')} | {g('vs_never_scan_docs_per_cpu_s')} | {g('vs_never_churn_docs_per_s')} |")
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n")
    print(f"\n→ {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
