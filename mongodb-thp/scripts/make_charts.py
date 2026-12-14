#!/usr/bin/env python3
"""results/summary.json → results/hugepages.png, results/perf.png
필요: matplotlib (한글 라벨은 Noto Sans CJK KR / NanumGothic이 있으면 사용)
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results"
S = json.loads((OUT / "summary.json").read_text(encoding="utf-8"))

for name in ["Noto Sans CJK KR", "NanumGothic", "Malgun Gothic", "Noto Sans CJK JP", "Noto Sans CJK SC"]:
    if any(f.name == name for f in font_manager.fontManager.ttflist):
        plt.rcParams["font.family"] = name
        break
plt.rcParams["axes.unicode_minus"] = False

ORDER = [("7.0", "never"), ("7.0", "always"), ("8.0", "never"), ("8.0", "madvise"), ("8.0", "always"), ("8.0", "tcm")]
LABEL = {"never": "never", "madvise": "madvise\n(Ubuntu 기본)", "always": "always\n(RHEL 기본)", "tcm": "8.0 권고\n(always+defer\n+madvise+0)"}
C_HUGE, C_SMALL = "#2f5f98", "#c9d6e8"
C_VER = {"7.0": "#7f7f7f", "8.0": "#00798c"}
rows = {(r["version"], r["profile"]): r for r in S["bench"]}
keys = [k for k in ORDER if k in rows]
xl = [f"{v}\n{LABEL[p]}" for v, p in keys]

# ── 1) 워밍업 후 RSS 중 huge page 비율
fig, ax = plt.subplots(figsize=(11, 4.8))
huge = [rows[k]["warm_huge"] for k in keys]
small = [rows[k]["warm_rss"] - rows[k]["warm_huge"] for k in keys]
ax.bar(range(len(keys)), huge, color=C_HUGE, label="AnonHugePages (2 MiB 페이지)")
ax.bar(range(len(keys)), small, bottom=huge, color=C_SMALL, label="나머지 (4 KiB 페이지)")
for i, k in enumerate(keys):
    ax.text(i, rows[k]["warm_rss"] + 40, f"{rows[k]['huge_pct']:.0f}%", ha="center", fontweight="bold")
ax.set_xticks(range(len(keys)), xl, fontsize=9)
ax.set_ylabel("MiB")
ax.set_title("WiredTiger 캐시 3GB 워밍업 후 mongod RSS 중 huge page 비율")
ax.axvline(1.5, color="#999", lw=0.8, ls="--")
ax.legend(loc="upper left", fontsize=9)
ax.set_ylim(0, max(r["warm_rss"] for r in rows.values()) * 1.15)
fig.tight_layout()
fig.savefig(OUT / "hugepages.png", dpi=120)

# ── 2) never 대비 CPU 효율 (docs / CPU초), 라운드 최소~최대
fig, axes = plt.subplots(1, 2, figsize=(12, 4.6), sharey=True)
for ax, (m, title) in zip(axes, [("scan", "컬렉션 스캔"), ("point", "_id 100개씩 point 조회")]):
    ks = [k for k in keys if k[1] != "never"]
    for i, k in enumerate(ks):
        s = rows[k][f"vs_never_{m}_docs_per_cpu_s"]
        ax.bar(i, s["mean"], color=C_VER[k[0]], alpha=0.9)
        ax.errorbar(i, s["mean"], yerr=[[s["mean"] - s["min"]], [s["max"] - s["mean"]]], color="k", capsize=4)
        ax.text(i, s["max"] + 0.6 if s["mean"] >= 0 else s["min"] - 0.6, f"{s['mean']:+.1f}%",
                ha="center", va="bottom" if s["mean"] >= 0 else "top", fontsize=9)
    ax.axhline(0, color="k", lw=0.8)
    ax.set_xticks(range(len(ks)), [f"{v}\n{LABEL[p]}" for v, p in ks], fontsize=8)
    ax.set_title(f"{title}: 같은 버전 never 대비 docs/CPU초", fontsize=11)
# 값 라벨이 잘리지 않게 위아래 여백
ext = [rows[k][f"vs_never_{m}_docs_per_cpu_s"] for m in ("scan", "point") for k in keys if k[1] != "never"]
axes[0].set_ylim(min(s["min"] for s in ext) - 3, max(s["max"] for s in ext) + 3)
axes[0].set_ylabel("%  (막대 = 3라운드 평균, 선 = 최소~최대)")
fig.text(0.5, 0.005, "8.0 madvise는 huge page 0%로 never와 메모리 상태가 같다 → 이 막대의 흔들림이 측정 노이즈 수준이다",
         ha="center", fontsize=9, color="#555")
fig.tight_layout(rect=(0, 0.04, 1, 1))
fig.savefig(OUT / "perf.png", dpi=120)
print("→ results/hugepages.png, results/perf.png")
