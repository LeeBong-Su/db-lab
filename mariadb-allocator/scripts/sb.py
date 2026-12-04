#!/usr/bin/env python3
"""sysbench OLTP로 할당자 설정별 성능/CPU/페이지폴트 비교 (MariaDB 컨테이너)
사용법: sb.py run LABEL [ENV=VAL ...] [--mysqld-option=VAL ...]
환경변수: BENCH_IMAGE, BENCH_VOL, BENCH_ALLOC(tcmalloc|jemalloc|glibc), SB_SECS(측정 초, 기본 45), SB_ROUND(라운드 번호),
          SB(sysbench 실행 파일), SB_LUA(oltp_read_write.lua 경로), RESULTS_DIR(기본 results/raw/)
  - 컨테이너 IP로 직접 접속 (-p 포트매핑을 쓰면 docker-proxy가 병목이 됨)
  - 데이터(sbtest 8×10만 행)는 setup.sh가 준비한다.
"""
import json, os, re, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 실험 폴더 (scripts/의 상위)
RESULTS = os.environ.get("RESULTS_DIR", os.path.join(ROOT, "results", "raw"))
os.makedirs(RESULTS, exist_ok=True)
C = "mdb-alloc-sb"
IMAGE = os.environ.get("BENCH_IMAGE", "mdb-alloc:10.11.7")
VOL = os.environ.get("BENCH_VOL", "tcm-data")
ALLOC = os.environ.get("BENCH_ALLOC", "tcmalloc")
LIB = {"tcmalloc": "/usr/lib/x86_64-linux-gnu/libtcmalloc.so.4",
       "jemalloc": "/usr/lib/x86_64-linux-gnu/libjemalloc.so.2",
       "glibc": None}[ALLOC]  # glibc: LD_PRELOAD 없음
SB = os.environ.get("SB", "sysbench")
LUA = os.environ.get("SB_LUA", "/usr/share/sysbench/oltp_read_write.lua")
CONN_T = "--db-driver=mysql --mysql-host={ip} --mysql-port=3306 --mysql-user=root --mysql-password=password --mysql-db=sbtest"
OPTS = "--tables=8 --table-size=100000"
THREADS, SECS, WARM = 32, int(os.environ.get("SB_SECS", 45)), 15
CLK = 100  # USER_HZ


def sh(cmd, check=True, timeout=900):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
    if check and r.returncode != 0:
        raise RuntimeError(f"{cmd}\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    return r.stdout


def start(envs, margs):
    sh(f"docker rm -f {C}", check=False)
    pre = [f"LD_PRELOAD={LIB}"] if LIB else []
    e = " ".join(f"-e {x}" for x in pre + ["MARIADB_ROOT_PASSWORD=password"] + envs)
    sh(f"docker run -d --name {C} --cap-add=SYS_PTRACE --security-opt seccomp=unconfined {e} "
       f"-v {VOL}:/var/lib/mysql -v {ROOT}/conf:/etc/mysql/conf.d:ro -v {ROOT}:/t:ro {IMAGE} {' '.join(margs)}")
    for _ in range(90):
        if subprocess.run(f"docker exec {C} mariadb -uroot -ppassword -e 'select 1'", shell=True,
                          capture_output=True).returncode == 0:
            hp = int(sh(f"docker inspect -f '{{{{.State.Pid}}}}' {C}").strip())
            ip = sh(f"docker inspect -f '{{{{range .NetworkSettings.Networks}}}}{{{{.IPAddress}}}}{{{{end}}}}' {C}").strip()
            return hp, ip
        time.sleep(1)
    raise RuntimeError("기동 실패")


def stat(hp):
    f = open(f"/proc/{hp}/stat").read().rsplit(")", 1)[1].split()
    # ")" 뒤 필드: [0]=state ... minflt=[7], majflt=[9], utime=[11], stime=[12]
    rss = [int(l.split()[1]) for l in open(f"/proc/{hp}/status") if l.startswith("VmRSS")][0]
    return dict(minflt=int(f[7]), majflt=int(f[9]), cpu=(int(f[11]) + int(f[12])) / CLK, rss_mib=round(rss / 1024, 1))


def main():
    if sys.argv[1] != "run":
        sys.exit("사용법: sb.py run LABEL [ENV=VAL ...]  (데이터 준비는 setup.sh)")
    label = sys.argv[2]
    envs = [a for a in sys.argv[3:] if not a.startswith("--")]
    margs = [a for a in sys.argv[3:] if a.startswith("--")]  # mariadbd 옵션
    hp, ip = start(envs, margs)
    conn = CONN_T.format(ip=ip)
    sh(f"{SB} {LUA} {conn} {OPTS} --threads={THREADS} --time={WARM} run")  # 워밍업
    a = stat(hp)
    out = sh(f"{SB} {LUA} {conn} {OPTS} --threads={THREADS} --time={SECS} --percentile=95 run")
    b = stat(hp)
    g = lambda pat: float(re.search(pat, out).group(1))
    ver = sh(f"docker exec {C} mariadb -uroot -ppassword -N -e 'select version(), @@version_malloc_library'").strip()
    r = dict(label=label, image=IMAGE, ver=ver, env=envs, args=margs, round=os.environ.get("SB_ROUND"),
             tps=g(r"transactions:\s+\d+\s+\(([\d.]+) per sec"),
             qps=g(r"queries:\s+\d+\s+\(([\d.]+) per sec"), p95_ms=g(r"95th percentile:\s+([\d.]+)"),
             avg_ms=g(r"avg:\s+([\d.]+)"),
             cpu_cores=round((b["cpu"] - a["cpu"]) / SECS, 2),
             minflt_per_s=round((b["minflt"] - a["minflt"]) / SECS),
             rss_end_mib=b["rss_mib"])
    print(json.dumps(r, ensure_ascii=False), flush=True)
    with open(os.path.join(RESULTS, "sb_results.jsonl"), "a") as f:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
    sh(f"docker rm -f {C}", check=False)


if __name__ == "__main__":
    main()
