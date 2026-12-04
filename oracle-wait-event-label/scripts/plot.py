#!/usr/bin/env python3
"""results/ 의 운영 관찰값과 sim 로그로 차트를 만든다 → results/labels.png"""
import json, re
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "results"
for f in ("/usr/share/fonts/truetype/nanum/NanumGothic.ttf", "/mnt/c/Windows/Fonts/malgun.ttf"):
    if Path(f).exists():
        font_manager.fontManager.addfont(f)
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=f).get_name()
        break
plt.rcParams["axes.unicode_minus"] = False

COL = {"PGA_memory_operation": "#4caf50", "control_file_sequential_read": "#9c27b0", "ON_CPU": "#1f77b4", "기타": "#bdbdbd"}


def sim(ver, kind):
    """sim 로그 → {이벤트: 세션 수}"""
    out = {}
    for line in (RES / f"sim_{ver}_{kind}.log").read_text().splitlines():
        m = re.match(r"\s+(\S+)\s+(\d+)$", line)
        if m:
            out[m.group(1)] = int(m.group(2))
    return out

ops = json.loads((RES / "ops_observation.json").read_text())["days"]
fig, (a1, a2) = plt.subplots(1, 2, figsize=(13, 4.8))
d = [x["day"] for x in ops]
a1.plot(d, [x["pga_memory_operation"] for x in ops], "o-", color=COL["PGA_memory_operation"], label="PGA memory operation")
a1.plot(d, [x["control_file_sequential_read"] for x in ops], "s-", color=COL["control_file_sequential_read"], label="control file sequential read")
a1.axvline(-0.5, color="gray", ls="--", lw=1)
a1.text(0.3, 400, "← 12.2.0.1 | 19.33 →\n     (D0 = 이관일)", fontsize=9, color="gray")
a1.set_title("운영: 하루 중 이벤트가 찍힌 분 수 (1분 수집, 최대 1440)")
a1.set_xlabel("이관일 기준 일자 (D)")
a1.set_ylim(0, 800); a1.legend(loc="upper left"); a1.grid(alpha=.3)

cases = [("122", "naive", "12.2\n원래 쿼리"), ("19", "naive", "19.33\n원래 쿼리"), ("122", "ash", "12.2\n수정본"), ("19", "ash", "19.33\n수정본")]
data = [sim(v, k) for v, k, _ in cases]
keys = ["control_file_sequential_read", "PGA_memory_operation", "ON_CPU"]
n = re.search(r"x(\d+)", (RES / "sim_122_naive.log").read_text()).group(1)
bottom = [0] * len(cases)
for k in keys + ["기타"]:
    vals = [sum(v for e, v in dd.items() if e not in keys) if k == "기타" else dd.get(k, 0) for dd in data]
    lab = "기타 (log file sync 등)" if k == "기타" else k.replace("_", " ")
    a2.bar([c[2] for c in cases], vals, bottom=bottom, color=COL[k], label=lab)
    bottom = [b + v for b, v in zip(bottom, vals)]
a2.set_title(f"Docker 재현: 수집기 동시 기동 {n}회에서 본 이벤트")
a2.set_ylabel("세션 수 합"); a2.set_ylim(0, max(bottom) * 1.35)
a2.legend(loc="upper center", ncol=2, fontsize=8); a2.grid(axis="y", alpha=.3)
fig.tight_layout()
fig.savefig(RES / "labels.png", dpi=110)
print("saved", RES / "labels.png")
