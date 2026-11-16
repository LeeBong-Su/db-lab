#!/usr/bin/env python3
"""results/summary-2026-11-12.json → results/memory.png, results/perf.png
필요: matplotlib (한글 라벨은 Noto Sans CJK KR / NanumGothic이 있으면 사용)
"""
import json, os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "results")
S = json.load(open(os.path.join(OUT, "summary-2026-11-12.json"), encoding="utf-8"))

# 한글 폰트: 설치된 것 중 첫 번째
for name in ["Noto Sans CJK KR", "NanumGothic", "Malgun Gothic"]:
    if any(f.name == name for f in font_manager.fontManager.ttflist):
        plt.rcParams["font.family"] = name
        break
plt.rcParams["axes.unicode_minus"] = False

VERS = ["10.11.7", "10.11.19"]
CFGS = ["tc_default", "tc_aggressive", "jemalloc", "jemalloc_bg"]
LABEL = {"tc_default": "tcmalloc\n기본값", "tc_aggressive": "tcmalloc\nAGGRESSIVE", "jemalloc": "jemalloc\n기본값",
         "jemalloc_bg": "jemalloc\nbackground_thread"}
C_PEAK, C_AFTER = "#c9d6e8", "#2f5f98"
C_CFG = {"tc_default": "#7f7f7f", "tc_aggressive": "#d1495b", "jemalloc": "#edae49", "jemalloc_bg": "#00798c"}


def row(table, v, c):
    return next(r for r in table if r["ver"] == v and r["cfg"] == c)


# ── 1) 메모리: 피크 RSS vs 고부하 끝난 뒤 RSS
mem = S["memory_mib"]["rows"]
fig, axes = plt.subplots(1, 2, figsize=(12, 4.8), sharey=True)
for ax, v in zip(axes, VERS):
    xs = range(len(CFGS))
    peak = [row(mem, v, c)["peak_rss"] for c in CFGS]
    after = [row(mem, v, c)["after_rss"] for c in CFGS]
    ax.bar([x - 0.2 for x in xs], peak, 0.4, color=C_PEAK, label="부하 중 피크 RSS")
    ax.bar([x + 0.2 for x in xs], after, 0.4, color=C_AFTER, label="부하 끝나고 10초 뒤 RSS")
    for x, a in zip(xs, after):
        ax.text(x + 0.2, a + 60, f"{a:,}", ha="center", va="bottom", fontsize=9, color=C_AFTER, fontweight="bold")
    for x, p in zip(xs, peak):
        ax.text(x - 0.2, p + 60, f"{p:,}", ha="center", va="bottom", fontsize=8, color="#555")
    ax.set_xticks(list(xs), [LABEL[c] for c in CFGS], fontsize=9)
    ax.set_title(f"MariaDB {v}", fontsize=12)
    ax.grid(axis="y", alpha=0.3)
    ax.set_ylim(0, 6500)
axes[0].set_ylabel("RSS (MiB)")
axes[0].legend(loc="upper left", fontsize=9)
fig.suptitle("피크 이후 메모리를 OS에 돌려주는가 (버퍼풀 1GB, 60세션 대형 IN 쿼리 60초)", fontsize=13)
fig.tight_layout()
fig.savefig(os.path.join(OUT, "memory.png"), dpi=110)
plt.close(fig)

# ── 2) 성능: TPS/CPU core 변화 (같은 라운드 tcmalloc 기본값 대비) + minor fault
perf = S["sysbench_paired"]["rows"]
cfgs = CFGS[1:]
fig, (a1, a2) = plt.subplots(1, 2, figsize=(12, 4.8), gridspec_kw={"width_ratios": [1.3, 1]})
w = 0.38
for i, v in enumerate(VERS):
    ys = [k + (i - 0.5) * w for k in range(len(cfgs))]
    mean = [row(perf, v, c)["tps_per_core"][0] for c in cfgs]
    lo = [m - row(perf, v, c)["tps_per_core"][1] for m, c in zip(mean, cfgs)]
    hi = [row(perf, v, c)["tps_per_core"][2] - m for m, c in zip(mean, cfgs)]
    a1.barh(ys, mean, w, color=[C_CFG[c] for c in cfgs], alpha=0.55 if i == 0 else 0.95,
            xerr=[lo, hi], capsize=3, error_kw={"elinewidth": 1, "ecolor": "#333"})
    for y, m in zip(ys, mean):
        # 라벨은 오류 막대(최대 +10.2%)와 겹치지 않게 오른쪽 여백에
        a1.text(11.2, y, f"{v}  {m:+.1f}%", va="center", fontsize=8.5,
                fontweight="bold" if abs(m) >= 5 else "normal")
a1.axvline(0, color="black", lw=1)
a1.set_xlim(-16, 19)
a1.set_yticks(range(len(cfgs)), [LABEL[c].replace("\n", " ") for c in cfgs], fontsize=9)
a1.invert_yaxis()
a1.set_xlabel("TPS / CPU core 변화 (%) — 막대: 6라운드 평균, 선: 최소~최대")
a1.set_title("CPU 효율 (tcmalloc 기본값 대비)", fontsize=12)
a1.grid(axis="x", alpha=0.3)

xs = range(len(CFGS))
for i, v in enumerate(VERS):
    vals = [row(perf, v, c)["minflt_per_s"] for c in CFGS]
    a2.bar([x + (i - 0.5) * w for x in xs], vals, w, color=[C_CFG[c] for c in CFGS], alpha=0.55 if i == 0 else 0.95,
           label=v)
    for x, val in zip(xs, vals):
        a2.text(x + (i - 0.5) * w, val * 1.15, f"{val:,}", ha="center", fontsize=7.5, rotation=90, va="bottom")
a2.set_yscale("log")
a2.set_ylim(30, 1e6)
a2.set_xticks(list(xs), [LABEL[c] for c in CFGS], fontsize=8.5)
a2.set_ylabel("minor page fault / 초 (로그)")
a2.set_title("페이지 폴트 (연한 막대 10.11.7, 진한 막대 10.11.19)", fontsize=11)
a2.grid(axis="y", alpha=0.3)
fig.suptitle("sysbench oltp_read_write 32스레드 · 6라운드 짝 비교", fontsize=13)
fig.tight_layout()
fig.savefig(os.path.join(OUT, "perf.png"), dpi=110)
plt.close(fig)
print("saved:", os.path.join(OUT, "memory.png"), os.path.join(OUT, "perf.png"))
