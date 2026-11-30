-- 대량 행: MCP 감사 이벤트 100만(최근 6일, 4건 중 1건 위반) · MLflow 모델 300개 · 다운로드 로그 100만
INSERT INTO catalog_mcp_audit_events (deployment_id, ts, session_id, tool_name, group_key, user_name, args, ok,
                                      policy_decision, event_hash, received_via)
SELECT d.id, now() - (g % 518400) * interval '1 second', 'bulk-' || (g / 50), 'create_topic', 'topics', 'agent-' || (g % 7),
       json_build_object('topic', CASE WHEN g % 4 = 0 THEN 'payments' ELSE 'app-orders' END),
       true, CASE WHEN g % 4 = 0 THEN 'deny' ELSE 'allow' END, md5('bulk' || g), 'token'
FROM generate_series(1, 1000000) g, catalog_mcp_deployments d WHERE d.name = 'lt-kafka';

INSERT INTO catalog_registered_models (name, urn, max_version_number, status, storage_type, owner)
SELECT 'lt-model-' || g, 'urn:argus:mlmodel:lt-model-' || g, 1, 'READY', 'local', 'admin' FROM generate_series(1, 300) g;
INSERT INTO catalog_model_versions (model_id, version, status, source)
SELECT id, 1, 'READY', 'file:///tmp/x' FROM catalog_registered_models WHERE name LIKE 'lt-model-%';
INSERT INTO catalog_models (model_version_id, model_name, version, flavor)
SELECT v.id, m.name, 1, 'sklearn' FROM catalog_model_versions v JOIN catalog_registered_models m ON m.id = v.model_id
WHERE m.name LIKE 'lt-model-%';
INSERT INTO catalog_model_download_log (model_name, version, download_type, client_ip, downloaded_at)
SELECT 'lt-model-' || (1 + g % 300), 1, 'mlflow', '10.0.0.1', now() - (g % 2592000) * interval '1 second'
FROM generate_series(1, 1000000) g;
