-- 부하 테스트 에이전트에 옛 호출 기록을 쌓는다(lt.n10k 1만 · lt.n100k 10만 · lt.n1m 100만 건).
-- 누적 표가 있는 버전이면 끝에 일괄 집계 범위를 다시 잡아 업그레이드 상황을 흉내 낸다(백그라운드 작업이 옮긴다).
INSERT INTO catalog_ai_agent_invocation_log (agent_id, invoked_at, consumer, status, latency_ms, input_tokens, output_tokens, cost, session_id)
SELECT a.id, now() - (random() * interval '30 days'), 'team-' || (g % 20), CASE WHEN random() < 0.05 THEN 'error' ELSE 'success' END,
       (50 + random() * 2950)::int, (100 + random() * 900)::int, (50 + random() * 450)::int, round((random() * 0.05)::numeric, 6), 's' || g
FROM catalog_ai_agents a
JOIN (VALUES ('lt.n10k', 10000), ('lt.n100k', 100000), ('lt.n1m', 1000000)) v(name, n) ON v.name = a.name
CROSS JOIN LATERAL generate_series(1, v.n) g;
ANALYZE catalog_ai_agent_invocation_log;
DO $$ BEGIN
  IF to_regclass('catalog_ai_agent_metering_state') IS NOT NULL THEN
    UPDATE catalog_ai_agent_metering_state SET value = (SELECT max(id) FROM catalog_ai_agent_invocation_log) WHERE name = 'backfill_upto';
    UPDATE catalog_ai_agent_metering_state SET value = 0 WHERE name = 'backfill_done';
  END IF;
END $$;
