-- undo_usage.sql 의 뒷부분만: DBA_UNDO_EXTENTS 상태별 합계
SELECT tablespace_name || '|' || status || '|' || SUM(bytes)
  FROM dba_undo_extents
 WHERE tablespace_name = 'UNDOTBS1'
 GROUP BY tablespace_name, status
