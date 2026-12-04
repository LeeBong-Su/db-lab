-- 흔한 "지금 Active 세션이 뭘 기다리나" 집계. STATE 를 보지 않는다 → CPU 로 도는 세션도 '마지막 대기' 이름으로 세진다.
SELECT REPLACE(REPLACE(event, ',', '_'), ' ', '_') || '|' || COUNT(*)
  FROM gv$session
 WHERE status IN ('ACTIVE', 'KILLED')
   AND username NOT IN ('SYS', 'SYSMAN')
   AND audsid <> USERENV('SESSIONID')
   AND event NOT LIKE 'SQL*Net message%'
 GROUP BY event
