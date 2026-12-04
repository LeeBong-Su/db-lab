-- 수정본(ASH 방식): 실제 대기 중(STATE='WAITING')일 때만 EVENT, 아니면 'ON CPU'
-- SQL*Net message 제외도 '진짜 기다리는 중'일 때만 적용한다.
SELECT REPLACE(REPLACE(CASE WHEN state = 'WAITING' THEN event ELSE 'ON CPU' END, ',', '_'), ' ', '_') || '|' || COUNT(*)
  FROM gv$session
 WHERE status IN ('ACTIVE', 'KILLED')
   AND username NOT IN ('SYS', 'SYSMAN')
   AND audsid <> USERENV('SESSIONID')
   AND NOT (state = 'WAITING' AND event LIKE 'SQL*Net message%')
 GROUP BY CASE WHEN state = 'WAITING' THEN event ELSE 'ON CPU' END
