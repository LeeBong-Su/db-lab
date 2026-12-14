#!/usr/bin/env python3
"""프로세스의 큰 메모리 영역(VMA)별 RSS·AnonHugePages를 보여준다 (읽기만 함).

사용: python3 scripts/vma_top.py PID [개수]
할당자가 힙을 어떤 모양(크기·정렬)으로 잡는지, 그 영역이 huge page로 잡혔는지 볼 때 쓴다.
"""
import sys
from pathlib import Path


def vmas(pid):
    cur = None
    for line in Path(f"/proc/{pid}/smaps").read_text().splitlines():
        head = line.split()
        if "-" in head[0] and ":" not in head[0]:          # 새 VMA 헤더 줄
            if cur:
                yield cur
            lo, hi = (int(x, 16) for x in head[0].split("-"))
            cur = {"start": lo, "size_mib": (hi - lo) / 2**20,
                   "name": head[5] if len(head) > 5 else "[anon]", "aligned_2m": lo % (2 << 20) == 0}
        elif cur and head[0] in ("Rss:", "AnonHugePages:", "THPeligible:"):
            cur[head[0][:-1]] = int(head[1])
    if cur:
        yield cur


def main():
    pid, n = int(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 10
    rows = sorted(vmas(pid), key=lambda v: v.get("Rss", 0), reverse=True)
    tot_rss = sum(v.get("Rss", 0) for v in rows) / 1024
    tot_huge = sum(v.get("AnonHugePages", 0) for v in rows) / 1024
    print(f"VMA {len(rows)}개, RSS {tot_rss:,.0f} MiB, AnonHugePages {tot_huge:,.0f} MiB")
    print(f"{'size MiB':>10} {'rss MiB':>9} {'huge MiB':>9} {'2M정렬':>6} {'THPelig':>7}  name")
    for v in rows[:n]:
        print(f"{v['size_mib']:>10,.1f} {v.get('Rss', 0) / 1024:>9,.1f} {v.get('AnonHugePages', 0) / 1024:>9,.1f} "
              f"{'Y' if v['aligned_2m'] else 'N':>6} {v.get('THPeligible', '-'):>7}  {v['name']}")
    # 작은 익명 VMA가 얼마나 많은지 (2 MiB보다 작으면 huge page를 못 쓴다)
    small = [v for v in rows if v["name"] == "[anon]" and v["size_mib"] < 2 and v.get("Rss", 0)]
    print(f"2 MiB 미만 익명 VMA: {len(small)}개, RSS {sum(v['Rss'] for v in small) / 1024:,.1f} MiB")


if __name__ == "__main__":
    main()
