#!/usr/bin/env python3
"""sql/*.sql 을 컨테이너에서 바로 쓸 형태로 work/sql/ 에 만든다.

- <name>.sql       : sqlplus 로 그대로 실행 (끝에 '/')
- loop_<name>.sql  : PL/SQL 로 50회 실행, 실행당 control file sequential read 횟수·시간·경과
- plan_<name>.sql  : 1회 실행 + dbms_xplan ALLSTATS LAST
- runner.sql       : undo_usage 를 N회 반복 (STATE 샘플링 대상)
- sampler_<fn>.sql : 5ms 간격 v$session EVENT·STATE 집계 (fn = dbms_lock / dbms_session)
- sessev.sql       : 새 세션에서 undo_usage 1회 후 v$session_event
- trace.sql        : 새 세션에서 undo_usage 1회를 10046 level 8 로 트레이스
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "sql"
OUT = ROOT / "work" / "sql"
OUT.mkdir(parents=True, exist_ok=True)


def body(name: str) -> str:
    """주석 줄을 뺀 SQL 본문 (끝 세미콜론·슬래시 제거)."""
    lines = [l for l in (SRC / f"{name}.sql").read_text().splitlines() if not l.strip().startswith("--")]
    return "\n".join(lines).strip().rstrip(";/").strip()


names = sorted(p.stem for p in SRC.glob("*.sql"))
for n in names:
    s = body(n)
    (OUT / f"{n}.sql").write_text(s + "\n/\n")
    q = s.replace("'", "''")
    (OUT / f"loop_{n}.sql").write_text(f"""set serveroutput on feedback off verify off
declare
  type t is table of varchar2(4000); r t;
  w0 number; t0 number; w1 number; t1 number; e0 number; e1 number; n constant pls_integer := 50;
  procedure snap(w out number, tm out number) is begin
    select nvl(sum(total_waits),0), nvl(sum(time_waited_micro),0) into w, tm from v$session_event
     where sid = sys_context('userenv','sid') and event = 'control file sequential read';
  end;
begin
  execute immediate '{q}' bulk collect into r;  -- 워밍업(하드 파스)
  snap(w0, t0); e0 := dbms_utility.get_time;
  for i in 1..n loop execute immediate '{q}' bulk collect into r; end loop;
  e1 := dbms_utility.get_time; snap(w1, t1);
  dbms_output.put_line(rpad('{n}',20)||' rows='||r.count||' cfsr/exec='||round((w1-w0)/n,1)
    ||' cfsr_us/exec='||round((t1-t0)/n,1)||' elapsed_ms/exec='||round((e1-e0)*10/n,2));
end;
/
""")
    (OUT / f"plan_{n}.sql").write_text(f"""set lines 220 pages 3000 feedback off trimspool on verify off
alter session set statistics_level=all;
@/lab/work/sql/{n}.sql
select * from table(dbms_xplan.display_cursor(null,null,'ALLSTATS LAST'));
""")

undo = body("undo_usage").replace("'", "''")
(OUT / "runner.sql").write_text(f"""set serveroutput on feedback off verify off
declare type t is table of varchar2(4000); r t; e0 number := dbms_utility.get_time;
begin
  dbms_application_info.set_module('UNDO_RUNNER', null);
  for i in 1..&1 loop execute immediate '{undo}' bulk collect into r; end loop;
  dbms_output.put_line('runner execs=&1 sec='||(dbms_utility.get_time-e0)/100);
end;
/
""")
for fn in ("dbms_lock", "dbms_session"):
    (OUT / f"sampler_{fn}.sql").write_text(f"""set serveroutput on feedback off lines 200 verify off
declare
  type cnt is table of pls_integer index by varchar2(100); c cnt; k varchar2(100); n pls_integer; tot pls_integer := 0;
begin
  for i in 1..2000 loop  -- runner 가 뜰 때까지 대기
    select count(*) into n from v$session where module='UNDO_RUNNER' and status='ACTIVE';
    exit when n > 0; {fn}.sleep(0.01);
  end loop;
  for i in 1..&1 loop
    for x in (select event, state from v$session where module='UNDO_RUNNER' and status='ACTIVE') loop
      tot := tot + 1; k := rpad(x.event,30)||' | '||x.state;
      if c.exists(k) then c(k) := c(k) + 1; else c(k) := 1; end if;
    end loop;
    {fn}.sleep(0.005);
  end loop;
  dbms_output.put_line('samples(active)='||tot);
  k := c.first;
  while k is not null loop dbms_output.put_line(rpad(k,55)||lpad(c(k),6)||'  ('||round(c(k)*100/tot,1)||'%)'); k := c.next(k); end loop;
end;
/
""")
(OUT / "sessev.sql").write_text("""set lines 200 pages 100 feedback off verify off
col event for a40
@/lab/work/sql/undo_usage.sql
select event, wait_class, total_waits, time_waited_micro us from v$session_event
 where sid=sys_context('userenv','sid') and wait_class<>'Idle' order by event;
""")
(OUT / "trace.sql").write_text("""set lines 300 pages 0 heading off feedback off verify off
alter session set tracefile_identifier='UNDOTRC';
alter session set events '10046 trace name context forever, level 8';
@/lab/work/sql/undo_usage.sql
alter session set events '10046 trace name context off';
select 'TRACE='||value from v$diag_info where name='Default Trace File';
""")
print("generated", len(list(OUT.iterdir())), "files in", OUT)
