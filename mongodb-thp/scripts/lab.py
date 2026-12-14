#!/usr/bin/env python3
"""mongodb-thp 공통 헬퍼.

- THP 프로필 적용/복원 (호스트 커널 전역 설정이라 root 필요)
- mongod 컨테이너 기동·정지, mongosh 실행
- /proc 기반 메모리 측정 (RSS, AnonHugePages)
"""
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # mongodb-thp/
RAW = ROOT / "results" / "raw"                          # 측정 원본 (git 제외)
THP = Path("/sys/kernel/mm/transparent_hugepage")
NET = os.environ.get("LAB_NET", "mthp-net")            # 서버·클라이언트 공용 도커 네트워크
SERVER_CPUS = os.environ.get("SERVER_CPUS", "0-7")       # mongod 고정 CPU
CLIENT_CPUS = os.environ.get("CLIENT_CPUS", "8-21")      # 부하 클라이언트 고정 CPU

# THP 프로필: enabled / defrag / khugepaged/max_ptes_none
PROFILES = {
    "madvise": ("madvise", "madvise", "511"),        # Ubuntu·WSL 커널 기본값
    "always": ("always", "madvise", "511"),          # RHEL 계열 커널 기본값
    "never": ("never", "never", "511"),              # MongoDB 7.0 이하 권고
    "tcm": ("always", "defer+madvise", "0"),         # MongoDB 8.0 권고 (= TCMalloc 테스트 환경)
}


def sh(cmd, check=True, **kw):
    """명령 실행 후 stdout 반환."""
    r = subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True, text=True, **kw)
    if check and r.returncode != 0:
        raise RuntimeError(f"cmd failed ({r.returncode}): {cmd}\n{r.stderr[-2000:]}")
    return r.stdout


def thp_read():
    """현재 THP 값 (대괄호 선택값만)."""
    def sel(p):
        v = (THP / p).read_text().strip()
        return v[v.index("[") + 1:v.index("]")] if "[" in v else v
    return {"enabled": sel("enabled"), "defrag": sel("defrag"),
            "max_ptes_none": sel("khugepaged/max_ptes_none")}


def thp_write(enabled, defrag, max_ptes_none):
    (THP / "enabled").write_text(enabled)
    (THP / "defrag").write_text(defrag)
    (THP / "khugepaged/max_ptes_none").write_text(str(max_ptes_none))


def thp_apply(profile):
    """프로필 적용 + 메모리 compaction (구성 간 huge page 확보 조건을 맞춤)."""
    thp_write(*PROFILES[profile])
    Path("/proc/sys/vm/compact_memory").write_text("1")
    got = thp_read()
    want = dict(zip(("enabled", "defrag", "max_ptes_none"), PROFILES[profile]))
    assert got == want, f"THP 적용 실패: {got} != {want}"
    return got


class ThpGuard:
    """with 블록이 끝나면 (예외가 나도) 원래 THP 값으로 되돌린다."""
    def __enter__(self):
        self.saved = thp_read()
        self.saved_khp = {k: (THP / "khugepaged" / k).read_text().strip()
                          for k in ("pages_to_scan", "scan_sleep_millisecs")}
        return self

    def __exit__(self, *exc):
        thp_write(self.saved["enabled"], self.saved["defrag"], self.saved["max_ptes_none"])
        for k, v in self.saved_khp.items():
            (THP / "khugepaged" / k).write_text(v)
        print(f"[thp] 복원: {thp_read()}", flush=True)
        return False


def ensure_net():
    if NET not in sh("docker network ls --format '{{.Name}}'").split():
        sh(f"docker network create {NET}")


def mongod_start(name, version, volume=None, cache_gb=None, extra_env=None):
    """mongod 컨테이너 기동. volume이 없으면 tmpfs(빈 DB)."""
    ensure_net()
    sh(f"docker rm -f {name}", check=False)
    data = f"-v {volume}:/data/db" if volume else "--tmpfs /data/db:rw,size=2g"
    env = " ".join(f"-e {k}={v}" for k, v in (extra_env or {}).items())
    args = f"--wiredTigerCacheSizeGB {cache_gb}" if cache_gb else ""
    sh(f"docker run -d --name {name} --network {NET} --cpuset-cpus {SERVER_CPUS} "
       f"{data} {env} mongo:{version} {args}")
    for _ in range(120):
        r = subprocess.run(["docker", "exec", name, "mongosh", "--quiet", "--eval",
                            "db.runCommand({ping:1}).ok"], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip().endswith("1"):
            return host_pid(name)
        time.sleep(0.5)
    raise RuntimeError(f"{name} 기동 실패:\n" + sh(f"docker logs --tail 30 {name}", check=False))


def mongod_stop(name):
    sh(f"docker rm -f {name}", check=False)


def host_pid(name):
    """컨테이너 PID 1 = mongod (공식 이미지 entrypoint가 exec로 넘김)."""
    pid = int(sh(f"docker inspect -f '{{{{.State.Pid}}}}' {name}").strip())
    comm = Path(f"/proc/{pid}/comm").read_text().strip()
    assert comm == "mongod", f"pid {pid} comm={comm}"
    return pid


def js(name, code, timeout=600):
    """컨테이너 안 mongosh로 JS 실행, 마지막 줄을 JSON으로 파싱."""
    out = sh(["docker", "exec", name, "mongosh", "--quiet", "--eval", code], timeout=timeout)
    return json.loads(out.strip().splitlines()[-1])


def proc_mem(pid):
    """smaps_rollup 기준 메모리(MiB)."""
    m = {}
    for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines()[1:]:
        k, v = line.split(":", 1)
        if v.strip().endswith("kB"):
            m[k] = int(v.split()[0]) / 1024
    return {"rss": round(m["Rss"], 1), "anon": round(m["Anonymous"], 1),
            "anon_huge": round(m["AnonHugePages"], 1)}


def proc_cpu_seconds(pid):
    """프로세스 누적 CPU 시간(user+sys, 초)."""
    f = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")


def tcmalloc_stats(name):
    """serverStatus().tcmalloc 핵심 값(MiB). 7.0/8.0 공통 필드만 쓴다."""
    s = js(name, "EJSON.stringify(db.serverStatus({tcmalloc:1}).tcmalloc, {relaxed:true})")
    g, t = s.get("generic", {}), s.get("tcmalloc", {})
    mib = lambda v: round(float(v) / 2**20, 1) if v is not None else None
    return {
        "allocated": mib(g.get("current_allocated_bytes")),
        "heap_size": mib(g.get("heap_size")),
        "pageheap_free": mib(t.get("pageheap_free_bytes")),
        "pageheap_unmapped": mib(t.get("pageheap_unmapped_bytes")),
        "total_free": mib(t.get("total_free_bytes")),
        "per_cpu": s.get("usingPerCPUCaches"),
    }


def append_jsonl(path, rec):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
