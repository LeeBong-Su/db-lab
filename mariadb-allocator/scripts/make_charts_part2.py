#!/usr/bin/env python3
"""results/summary-part2.json → results/part2-memory.png, results/part2-perf.png
필요: matplotlib. 한글 폰트는 설치된 Noto/Nanum/맑은 고딕, 없으면 WSL의 C:\\Windows\\Fonts\\malgun.ttf를 등록해서 쓴다.
"""
import json, os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "results")
S = json.load(open(os.path.join(OUT, "summary-part2.json"), encoding="utf-8"))

# 한글 폰트
if os.path.exists("/mnt/c/Windows/Fonts/malgun.ttf"):
    font_manager.fontManager.addfont("/mnt/c/Windows/Fonts/malgun.ttf")
for name in ["Noto Sans CJK KR", "NanumGothic", "Malgun Gothic"]:
    if any(f.name == name for f in font_manager.fontManager.ttflist):
        plt.rcParams["font.family"] = name
        break
plt.rcParams["axes.unicode_minus"] = False
n0 = lambda v: f"{int(v + 0.5):,}"  # 사사오입 (:,.0f는 .5를 짝수로 반올림해 표와 1 차이가 남)

# 그룹 순서: 기준 → glibc → jemalloc 스레드 가설 → jemalloc 튜닝
ORDER = ["tc_default", "glibc", "glibc_arena4", "glibc_mmap128k",
         "jemalloc", "jemalloc_tc0", "jemalloc_pool",
         "jemalloc_bg", "jemalloc_bg_na8", "jemalloc_bg_d1s", "jemalloc_bg_na8_d1s"]
LABEL = {"tc_default": "tcmalloc 기본값", "glibc": "glibc 기본값", "glibc_arena4": "glibc ARENA_MAX=4",
         "glibc_mmap128k": "glibc MMAP_THRESHOLD=128K", "jemalloc": "jemalloc 기본값",
         "jemalloc_tc0": "jemalloc thread_cache_size=0", "jemalloc_pool": "jemalloc pool-of-threads",
         "jemalloc_bg": "jemalloc bg", "jemalloc_bg_na8": "jemalloc bg narenas:8",
         "jemalloc_bg_d1s": "jemalloc bg decay 1s", "jemalloc_bg_na8_d1s": "jemalloc bg narenas:8 decay 1s"}
COLOR = {"tc": "#7f7f7f", "glibc": "#6a4c93", "jemalloc": "#edae49", "jemalloc_bg": "#00798c"}
col = lambda c: COLOR["jemalloc_bg"] if c.startswith("jemalloc_bg") else COLOR["tc"] if c.startswith("tc") \
    else COLOR["glibc"] if c.startswith("glibc") else COLOR["jemalloc"]

# ── 1) 메모리: 피크(HWM) / 고부하 10초 뒤 비BP 익명 / 수동 회수 후 비BP 익명
mem = S["memory_mib"]
cfgs = [c for c in ORDER if c in mem]
fig, ax = plt.subplots(figsize=(12, 6.4))
ys = range(len(cfgs))
h = 0.27
peak = [mem[c]["peak_hwm"] for c in cfgs]
after = [mem[c]["after_anon_nonbp"] for c in cfgs]
rel = [mem[c]["release_anon_nonbp"] for c in cfgs]
ax.barh([y - h for y in ys], peak, h, color="#c9d6e8", label="부하 중 피크 RSS (VmHWM, 버퍼풀 포함)")
ax.barh(list(ys), after, h, color=[col(c) for c in cfgs], label="부하 끝나고 10초 뒤, 버퍼풀 제외 익명 RSS")
ax.barh([y + h for y in ys], [r or 0 for r in rel], h, color="white", edgecolor=[col(c) for c in cfgs],
        hatch="///", label="수동 회수(gdb) 직후, 버퍼풀 제외 익명 RSS")
for y, p, a, r in zip(ys, peak, after, rel):
    ax.text(p + 40, y - h, n0(p), va="center", fontsize=7.5, color="#555")
    ax.text(a + 40, y, n0(a), va="center", fontsize=8.5, fontweight="bold")
    if r:
        ax.text(r + 40, y + h, n0(r), va="center", fontsize=7.5)
pfs = round(sum(mem[c]["pfs_nonbp"] for c in cfgs) / len(cfgs))
ax.axvline(pfs, color="#d1495b", ls="--", lw=1)
ax.text(pfs + 30, len(cfgs) - 0.35, f"PFS가 본 실제 사용량(비BP) 약 {pfs} MiB", color="#d1495b", fontsize=8.5)
ax.set_yticks(list(ys), [LABEL[c] for c in cfgs], fontsize=9)
ax.invert_yaxis()
ax.set_xlabel("MiB")
ax.grid(axis="x", alpha=0.3)
ax.legend(loc="lower right", fontsize=8.5)
ax.set_title("2편: 피크 이후 메모리 반환 (MariaDB 10.11.7, 60세션 대형 IN 쿼리 60초, 2회 평균)", fontsize=12)
fig.tight_layout()
fig.savefig(os.path.join(OUT, "part2-memory.png"), dpi=110)
plt.close(fig)

# ── 2) 성능: TPS/core (tcmalloc 기본값 대비) + minor fault/s
perf = S["sysbench_paired"]["tc_default"]
pc = [c for c in ORDER if c in perf and c != "tc_default"]
fig, (a1, a2) = plt.subplots(1, 2, figsize=(12, 4.8), gridspec_kw={"width_ratios": [1.5, 1]})
m = [perf[c]["tps_per_core"][0] for c in pc]
lo = [mm - perf[c]["tps_per_core"][1] for mm, c in zip(m, pc)]
hi = [perf[c]["tps_per_core"][2] - mm for mm, c in zip(m, pc)]
a1.barh(range(len(pc)), m, 0.6, color=[col(c) for c in pc], xerr=[lo, hi], capsize=3,
        error_kw={"elinewidth": 1, "ecolor": "#333"})
lim = max(abs(perf[c]["tps_per_core"][k]) for c in pc for k in (1, 2)) + 4
for y, c, mm in zip(range(len(pc)), pc, m):
    mark = " *" if perf[c]["consistent_sign"] else ""
    a1.text(lim - 0.5, y, f"{mm:+.1f}%{mark}", va="center", ha="right", fontsize=8.5,
            fontweight="bold" if perf[c]["consistent_sign"] else "normal")
a1.axvline(0, color="black", lw=1)
a1.set_xlim(-lim, lim)
a1.set_yticks(range(len(pc)), [LABEL[c] for c in pc], fontsize=9)
a1.invert_yaxis()
n = perf[pc[0]]["n"]
a1.set_xlabel(f"TPS / CPU core 변화 (%) — 막대: {n}라운드 평균, 선: 최소~최대, *: 모든 라운드 같은 부호")
a1.set_title("CPU 효율 (같은 라운드 tcmalloc 기본값 대비)", fontsize=11)
a1.grid(axis="x", alpha=0.3)
allc = ["tc_default"] + pc
a2.barh(range(len(allc)), [perf[c]["minflt_per_s"] for c in allc], 0.6, color=[col(c) for c in allc])
a2.set_xscale("log")
a2.set_yticks(range(len(allc)), [LABEL[c] for c in allc], fontsize=8)
a2.invert_yaxis()
a2.set_xlabel("minor page fault / s (로그 축)")
a2.set_title("페이지 폴트", fontsize=11)
a2.grid(axis="x", alpha=0.3)
fig.suptitle("sysbench oltp_read_write 32스레드 (MariaDB 10.11.7)", fontsize=12)
fig.tight_layout()
fig.savefig(os.path.join(OUT, "part2-perf.png"), dpi=110)
plt.close(fig)
print("saved part2-memory.png, part2-perf.png")
