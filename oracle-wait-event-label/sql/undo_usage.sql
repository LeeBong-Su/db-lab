-- UNDO 사용량: 데이터파일 합계(DBA_DATA_FILES) + 언두 익스텐트 상태별 합계(DBA_UNDO_EXTENTS)
-- 흔한 모니터링 패턴. DBA_DATA_FILES 는 v$dbfile(x$kccfn)·x$kccfe 를 거쳐 controlfile 을 읽는다.
SELECT a.tablespace_name || '|' ||
       ROUND(a.df_bytes / 1048576) || '|' ||
       ROUND(NVL(SUM(b.active_bytes), 0) / 1048576) || '|' ||
       ROUND(NVL(SUM(b.unexpired_bytes), 0) / 1048576) || '|' ||
       ROUND(NVL(SUM(b.expired_bytes), 0) / 1048576)
  FROM (SELECT tablespace_name, SUM(bytes) df_bytes
          FROM dba_data_files
         WHERE tablespace_name = 'UNDOTBS1'
         GROUP BY tablespace_name) a,
       (SELECT tablespace_name,
               SUM(DECODE(status, 'ACTIVE', bytes, 0))    active_bytes,
               SUM(DECODE(status, 'UNEXPIRED', bytes, 0)) unexpired_bytes,
               SUM(DECODE(status, 'EXPIRED', bytes, 0))   expired_bytes
          FROM dba_undo_extents
         WHERE tablespace_name = 'UNDOTBS1'
         GROUP BY tablespace_name, status) b
 WHERE a.tablespace_name = b.tablespace_name(+)
 GROUP BY a.tablespace_name, a.df_bytes
