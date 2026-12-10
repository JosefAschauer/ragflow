SELECT 'dbver_table', COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA='ragflow_go' AND TABLE_NAME='database_version';
SELECT 'ks_structure_published', COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA='ragflow_go' AND TABLE_NAME='knowledgebase' AND COLUMN_NAME='structure_published';
SELECT 'session_snapshot_col', COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA='ragflow_go' AND TABLE_NAME='user_canvas_version' AND COLUMN_NAME='session_snapshot';
SELECT 'active_ingestion', status, COUNT(*) FROM ingestion_task WHERE status IN ('CREATED','SCHEDULED','RUNNING','STOPPING') GROUP BY status;
SELECT 'task_open', task_type, COUNT(*) FROM task WHERE task_type<>'' AND progress>=0 AND progress<1 GROUP BY task_type;
