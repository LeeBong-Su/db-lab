#!/usr/bin/env python3
"""부하용 SQL 파일 생성 (tcm.t: 30만 행, tcm.t2: 2만 행 기준)
- q_big_in / q_big_instr : 문장당 main_mem_root 약 53 MiB → 고부하(피크) 용
- q_in / q_instr / q_sort / q_join : 경부하 용
"""
import os, random

D = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "work")
os.makedirs(D, exist_ok=True)
random.seed(20261112)


def w(name, sql):
    open(os.path.join(D, name), "w").write(sql + "\n")


w("q_in.sql", "select count(*) from tcm.t where id in (" +
  ",".join(str(random.randint(1, 300000)) for _ in range(30000)) + ");")
w("q_instr.sql", "select count(*) from tcm.t where c in (" +
  ",".join(f"'{random.getrandbits(64):x}'" for _ in range(20000)) + ");")
w("q_sort.sql", "select id, c from tcm.t order by c desc limit 50000;")
w("q_join.sql", "select count(*) from tcm.t2 a join tcm.t2 b on a.k=b.k where a.id<=3000;")
w("q_big_in.sql", "select count(*) from tcm.t where id in (" +
  ",".join(str(random.randint(1, 300000)) for _ in range(200000)) + ");")
w("q_big_instr.sql", "select count(*) from tcm.t where c in (" +
  ",".join(f"'{random.getrandbits(64):x}'" for _ in range(100000)) + ");")
print("generated:", sorted(f for f in os.listdir(D) if f.startswith("q_")))
