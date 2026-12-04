-- 리두 로그 그룹 상태별 개수 (v$log = x$kccle + x$kccrt, 역시 controlfile 을 읽는다)
SELECT status || '|' || COUNT(*)
  FROM v$log
 GROUP BY status
