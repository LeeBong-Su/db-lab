#!/usr/bin/env python3
"""1부: THP 프로필 × MongoDB 버전별 기동 경고 수집.

사용: python3 scripts/warnings.py [출력 jsonl]
각 조합마다 빈 DB(tmpfs)로 mongod를 띄우고 getLog startupWarnings를 그대로 남긴다.
"""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from lab import PROFILES, RAW, ThpGuard, append_jsonl, js, mongod_start, mongod_stop, \
    proc_mem, tcmalloc_stats, thp_apply

VERSIONS = ["7.0", "8.0"]
OUT = sys.argv[1] if len(sys.argv) > 1 else str(RAW / "warnings.jsonl")


def main():
    with ThpGuard():
        for profile in PROFILES:
            thp = thp_apply(profile)
            for ver in VERSIONS:
                name = f"mthp-warn-{ver.replace('.', '')}"
                pid = mongod_start(name, ver)
                time.sleep(3)
                log = js(name, "EJSON.stringify(db.adminCommand({getLog:'startupWarnings'}).log)")
                info = js(name, "EJSON.stringify({v: db.version(), alloc: db.serverBuildInfo().allocator})")
                warns = []
                for line in log:
                    e = json.loads(line)
                    warns.append({"id": e["id"], "msg": e["msg"], "attr": e.get("attr", {})})
                rec = {"ts": datetime.now().isoformat(timespec="seconds"), "profile": profile,
                       "thp": thp, "version": info["v"], "allocator": info["alloc"],
                       "tcmalloc": tcmalloc_stats(name), "mem": proc_mem(pid), "warnings": warns}
                append_jsonl(Path(OUT), rec)
                ids = [w["id"] for w in warns]
                print(f"{profile:8s} {info['v']:8s} {info['alloc']:16s} warnings={ids}", flush=True)
                mongod_stop(name)


if __name__ == "__main__":
    main()
