#!/usr/bin/env python3
"""THP 프로필 하나에서 7.0 / 8.0 mongod를 차례로 띄워 캐시를 채운 뒤 VMA 모양을 남긴다.

사용: python3 scripts/vma_check.py [PROFILE]   (기본 always) → 표준 출력
"""
import subprocess
import sys

from lab import ROOT, ThpGuard, js, mongod_start, mongod_stop, thp_apply

PROFILE = sys.argv[1] if len(sys.argv) > 1 else "always"


def main():
    with ThpGuard():
        thp = thp_apply(PROFILE)
        for ver in ("7.0", "8.0"):
            pid = mongod_start("mthp-db", ver, volume=f"mthp-data-{ver.replace('.', '')}", cache_gb=5)
            for _ in range(2):   # bench.py와 같은 워밍업: 컬렉션 전체 스캔 두 번
                js("mthp-db", "db.getSiblingDB('lab').t.aggregate([{$match:{g:-1}},{$count:'n'}]).toArray(); print(1)")
            status = open(f"/proc/{pid}/status").read().splitlines()
            thp_line = next((l.replace("\t", " ") for l in status if l.startswith("THP_enabled")), "")
            print(f"===== mongo {ver} / THP {thp} / 워밍업 직후 / {thp_line}")
            print(subprocess.run([sys.executable, str(ROOT / "scripts" / "vma_top.py"), str(pid), "8"],
                                 capture_output=True, text=True, check=True).stdout, flush=True)
            mongod_stop("mthp-db")


if __name__ == "__main__":
    main()
