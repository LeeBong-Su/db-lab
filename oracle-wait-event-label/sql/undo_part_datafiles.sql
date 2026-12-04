-- undo_usage.sql 의 앞부분만: DBA_DATA_FILES 합계
SELECT tablespace_name || '|' || SUM(bytes)
  FROM dba_data_files
 WHERE tablespace_name = 'UNDOTBS1'
 GROUP BY tablespace_name
