/*
 * Copyright 2026 Data Dynamics Inc.
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 *
 * SPDX-License-Identifier: Apache-2.0
 */
package io.datadynamics.argus.catalog.collector.hql.hook;

import org.apache.hadoop.hive.conf.HiveConf;
import org.apache.hadoop.hive.metastore.api.FieldSchema;
import org.apache.hadoop.hive.ql.QueryPlan;
import org.apache.hadoop.hive.ql.hooks.ExecuteWithHookContext;
import org.apache.hadoop.hive.ql.hooks.HookContext;
import org.apache.hadoop.security.UserGroupInformation;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import org.apache.hadoop.hive.ql.hooks.ReadEntity;
import org.apache.hadoop.hive.ql.hooks.WriteEntity;

import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Hive Query를 Hive Server에서 수신하여, Endpoint로 발송하는 Hook.
 *
 * @author KIM BYOUNG GON
 */
public class QueryAuditHook implements ExecuteWithHookContext {

    private static final Logger LOG = LoggerFactory.getLogger(QueryAuditHook.class);

    private static final DateTimeFormatter formatter = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss.SSS");

    public static final String PROP_TARGET_URL = "QueryAuditHook.target.url";
    public static final String PROP_ENABLED = "QueryAuditHook.enabled";
    public static final String PROP_PLATFORM_ID = "QueryAuditHook.platform.id";
    /** 전송 큐 상한(건, 기본 10000, 최대 100000 — 초과값은 최대치로 보정). 가득 차면 새 이벤트를 버린다 — HiveServer2 힙 보호. */
    public static final String PROP_QUEUE_CAPACITY = "QueryAuditHook.queue.capacity";
    /** 수집 서버 인증 토큰(서버 collector_token). 비우면 헤더를 보내지 않는다. */
    public static final String PROP_AUTH_TOKEN = "QueryAuditHook.auth.token";
    /** 수집 서버 요청 응답 timeout(ms). */
    public static final String PROP_REQUEST_TIMEOUT_MS = "QueryAuditHook.request.timeout.ms";

    /**
     * Hook 진입점. 감사 수집은 부가 기능이므로 어떤 예외도 Hive 로 전파하지 않는다
     * (pre/post hook 이 예외를 던지면 Hive 는 사용자 쿼리를 실패 처리한다).
     */
    @Override
    public void run(HookContext context) {
        try {
            doRun(context);
        } catch (Throwable t) {
            LOG.warn("Hive Query Audit 처리 중 오류(쿼리에는 영향 없음): {}", t.toString(), t);
        }
    }

    private void doRun(HookContext context) {

        HiveConf conf = context.getConf();
        boolean isEnabled = conf.getBoolean(PROP_ENABLED, false); // 기본값 false
        if (!isEnabled) {
            LOG.debug("설정에서 Hook이 비활성화되어 있습니다.");
            return;
        }

        String targetUrl = conf.getTrimmed(PROP_TARGET_URL, null); // 기본값 null, getTrimmed()는 앞뒤 공백 제거
        if (targetUrl == null || targetUrl.isEmpty()) {
            LOG.warn("대상 URL이 설정되지 않았습니다. hive-site.xml에 '{}'를 설정하세요.", PROP_TARGET_URL);
            return;
        }

        String platformId = conf.getTrimmed(PROP_PLATFORM_ID, ""); // 카탈로그 플랫폼 식별자
        String authToken = conf.getTrimmed(PROP_AUTH_TOKEN, "");

        QueryPlan queryPlan = context.getQueryPlan();
        if (queryPlan == null) {
            LOG.warn("Hook 타입 {}에 대한 QueryPlan이 null입니다.", context.getHookType());
            return;
        }

        String queryId = queryPlan.getQueryId();
        String queryString = queryPlan.getQueryString();
        String shortUsername = getUser(context);
        String username = context.getUserName();
        String operationName = context.getOperationName();
        long eventTimestamp = System.currentTimeMillis();

        // HookContext에서 입출력 테이블 추출
        List<String> inputs = extractTableNames(context.getInputs());
        List<String> outputs = extractTableNames(context.getOutputs());
        // 출력 테이블의 실제 컬럼 순서(파티션 컬럼 제외) — 컬럼 목록 없는 INSERT … SELECT 의 컬럼 리니지를
        // SELECT 식 이름 추정이 아니라 위치로 매핑하도록 수집 서버에 함께 보낸다.
        Map<String, List<String>> outputColumns = extractOutputColumns(context.getOutputs());

        HookContext.HookType hookType = context.getHookType();

        // 전송은 쿼리 스레드에서 하지 않는다 — 상한 있는 큐에 넣고 즉시 반환(수집 서버가 느려도 쿼리 무영향).
        AsyncAuditSender sender = AsyncAuditSender.get(
                getIntOrDefault(conf, PROP_QUEUE_CAPACITY, AsyncAuditSender.DEFAULT_QUEUE_CAPACITY),
                getLongOrDefault(conf, PROP_REQUEST_TIMEOUT_MS, AsyncAuditSender.DEFAULT_REQUEST_TIMEOUT_MS));
        if (sender == null) {
            // 전송기 초기화가 이미 실패해 수집이 꺼진 상태(원인은 최초 1회 ERROR 로 기록됨)
            return;
        }
        // QueryPlan.getQueryStartTime() 은 Long(boxed) — null 이면 언박싱 NPE 가 나므로 0 으로 취급.
        Long planStartTime = queryPlan.getQueryStartTime();
        long startTimeMs = planStartTime == null ? 0L : planStartTime;

        switch (hookType) {
            case PRE_EXEC_HOOK: // 쿼리 시작 시점 기록 (QueryPlan에 기록된 시작 시각 사용)
                long queryStartTime = startTimeMs;
                String startTimeStr = formatTimestamp(queryStartTime);

                Map<String, Object> pre = new java.util.HashMap<>();
                pre.put("queryId", queryId);
                pre.put("shortUsername", shortUsername);
                pre.put("username", username);
                pre.put("operationName", operationName);
                pre.put("startTime", String.valueOf(queryStartTime));
                pre.put("query", queryString);
                pre.put("status", "RUNNING");
                pre.put("platformId", platformId);
                pre.put("inputs", inputs);
                pre.put("outputs", outputs);
                pre.put("outputColumns", outputColumns);

                LOG.debug("Hive Query Audit을 송신할 메시지: {}", pre);

                sender.enqueue(targetUrl, authToken, pre);
                // SQL 원문은 리터럴(개인정보·비밀값)을 담을 수 있어 INFO 에 남기지 않고 DEBUG 로만 기록
                LOG.info("[PRE] 쿼리ID: {}, 짧은사용자: {}, 사용자: {}, 작업: {}, 시작시각: {}", queryId, shortUsername, username, operationName, startTimeStr);
                LOG.debug("[PRE] 쿼리ID: {}, 쿼리: {}", queryId, queryString);

                break;

            case POST_EXEC_HOOK: // 쿼리 성공 종료 시점 및 소요 시간 기록
                long postStartTime = startTimeMs;
                long postEndTime = eventTimestamp; // Hook 호출 시점이 종료 시점 근사치
                long postDuration = (postStartTime > 0) ? (postEndTime - postStartTime) : -1;
                String postEndTimeStr = formatTimestamp(postEndTime);

                Map<String, Object> successWithStatus = new java.util.HashMap<>();
                successWithStatus.put("queryId", queryId);
                successWithStatus.put("shortUsername", shortUsername);
                successWithStatus.put("username", username);
                successWithStatus.put("operationName", operationName);
                successWithStatus.put("startTime", String.valueOf(postStartTime));
                successWithStatus.put("endTime", String.valueOf(postEndTime));
                successWithStatus.put("durationMs", String.valueOf(postDuration));
                successWithStatus.put("query", queryString);
                successWithStatus.put("status", "SUCCESS");
                successWithStatus.put("platformId", platformId);
                successWithStatus.put("inputs", inputs);
                successWithStatus.put("outputs", outputs);
                successWithStatus.put("outputColumns", outputColumns);

                LOG.debug("Hive Query Audit을 송신할 메시지: {}", successWithStatus);

                sender.enqueue(targetUrl, authToken, successWithStatus);
                LOG.info("[SUCCESS] 쿼리ID: {}, 짧은사용자: {}, 사용자: {}, 종료시각: {}, 소요(ms): {}", queryId, shortUsername, username, postEndTimeStr, postDuration);
                LOG.debug("[SUCCESS] 쿼리ID: {}, 쿼리: {}", queryId, queryString);

                break;

            case ON_FAILURE_HOOK: // 쿼리 실패 시점 및 소요 시간, 에러 메시지 기록
                long failStartTime = startTimeMs;
                long failEndTime = eventTimestamp; // Hook 호출 시점이 실패 시점 근사치
                long failDuration = (failStartTime > 0) ? (failEndTime - failStartTime) : -1;
                String failEndTimeStr = formatTimestamp(failEndTime);
                String errorMsg = "N/A";
                if (context.getException() != null) {
                    errorMsg = context.getException().getMessage();
                }

                Map<String, Object> failedWithStatus = new java.util.HashMap<>();
                failedWithStatus.put("queryId", queryId);
                failedWithStatus.put("shortUsername", shortUsername);
                failedWithStatus.put("username", username);
                failedWithStatus.put("operationName", operationName);
                failedWithStatus.put("startTime", String.valueOf(failStartTime));
                failedWithStatus.put("endTime", String.valueOf(failEndTime));
                failedWithStatus.put("durationMs", String.valueOf(failDuration));
                failedWithStatus.put("errorMsg", errorMsg);
                failedWithStatus.put("query", queryString);
                failedWithStatus.put("status", "FAILED");
                failedWithStatus.put("platformId", platformId);
                failedWithStatus.put("inputs", inputs);
                failedWithStatus.put("outputs", outputs);
                failedWithStatus.put("outputColumns", outputColumns);

                LOG.debug("Hive Query Audit을 송신할 메시지: {}", failedWithStatus);

                sender.enqueue(targetUrl, authToken, failedWithStatus);
                LOG.warn("[FAILURE] 쿼리ID: {}, 짧은사용자: {}, 사용자: {}, 종료시각: {}, 소요(ms): {}, 오류: {}", queryId, shortUsername, username, failEndTimeStr, failDuration, errorMsg);
                LOG.debug("[FAILURE] 쿼리ID: {}, 쿼리: {}", queryId, queryString);

                break;

            default:
                // 다른 타입의 Hook (사용하지 않는 경우)
                break;
        }
    }

    /** 정수 설정을 읽는다. 숫자가 아니거나 int 범위를 넘으면(Configuration#getInt 는 예외) 기본값. */
    private static int getIntOrDefault(HiveConf conf, String key, int defaultValue) {
        try {
            return conf.getInt(key, defaultValue);
        } catch (NumberFormatException e) {
            return defaultValue;
        }
    }

    private static long getLongOrDefault(HiveConf conf, String key, long defaultValue) {
        try {
            return conf.getLong(key, defaultValue);
        } catch (NumberFormatException e) {
            return defaultValue;
        }
    }

    private String getUser(HookContext hookContext) {
        UserGroupInformation ugi = hookContext.getUgi();
        return (ugi == null) ? "unknown" : ugi.getShortUserName();
    }

    private String formatTimestamp(long timestampMillis) {
        if (timestampMillis <= 0) return "N/A";
        return LocalDateTime.ofInstant(Instant.ofEpochMilli(timestampMillis), ZoneId.systemDefault()).format(formatter);
    }

    /**
     * Hive 가 {@code INSERT ... VALUES}·FROM 없는 SELECT 의 입력으로 넣는 내부 가짜 DB
     * (SemanticAnalyzer.DUMMY_DATABASE). 실제 테이블이 아니므로 리니지 입력에서 뺀다.
     */
    static final String HIVE_DUMMY_DATABASE = "_dummy_database";

    /** "db.table" 이름 — Hive 내부 가짜 테이블이면 null. */
    static String qualifiedTableName(String dbName, String tableName) {
        if (dbName == null || tableName == null || HIVE_DUMMY_DATABASE.equalsIgnoreCase(dbName)) {
            return null;
        }
        return dbName + "." + tableName;
    }

    /**
     * WriteEntity Set 에서 TABLE 타입 출력의 "db.table" → 컬럼 이름 목록(테이블 정의 순서, 파티션 컬럼 제외).
     * 컬럼 정보가 없는 출력(CTAS 의 아직 없는 테이블 등)은 넣지 않는다.
     */
    @SuppressWarnings("rawtypes")
    private Map<String, List<String>> extractOutputColumns(Set entities) {
        Map<String, List<String>> out = new java.util.LinkedHashMap<>();
        if (entities == null) {
            return out;
        }
        for (Object entity : entities) {
            try {
                if (!(entity instanceof WriteEntity)) continue;
                WriteEntity we = (WriteEntity) entity;
                if (we.getType() != WriteEntity.Type.TABLE || we.getTable() == null) continue;
                String name = qualifiedTableName(we.getTable().getDbName(), we.getTable().getTableName());
                List<FieldSchema> cols = we.getTable().getCols();
                if (name == null || cols == null || cols.isEmpty()) continue;
                List<String> names = new ArrayList<>(cols.size());
                for (FieldSchema col : cols) {
                    names.add(col.getName());
                }
                out.put(name, names);
            } catch (Exception e) {
                LOG.debug("출력 엔티티에서 컬럼 추출 실패: {}", entity, e);
            }
        }
        return out;
    }

    /**
     * ReadEntity/WriteEntity Set에서 TABLE 타입인 항목의 "db.table" 이름을 추출한다
     * (Hive 내부 가짜 테이블 {@code _dummy_database._dummy_table} 제외).
     */
    @SuppressWarnings("rawtypes")
    private List<String> extractTableNames(Set entities) {
        List<String> names = new ArrayList<>();
        if (entities == null) {
            return names;
        }
        for (Object entity : entities) {
            try {
                if (entity instanceof ReadEntity) {
                    ReadEntity re = (ReadEntity) entity;
                    if (re.getType() == ReadEntity.Type.TABLE && re.getTable() != null) {
                        String name = qualifiedTableName(re.getTable().getDbName(), re.getTable().getTableName());
                        if (name != null) names.add(name);
                    }
                } else if (entity instanceof WriteEntity) {
                    WriteEntity we = (WriteEntity) entity;
                    if (we.getType() == WriteEntity.Type.TABLE && we.getTable() != null) {
                        String name = qualifiedTableName(we.getTable().getDbName(), we.getTable().getTableName());
                        if (name != null) names.add(name);
                    }
                }
            } catch (Exception e) {
                LOG.debug("엔티티에서 테이블명 추출 실패: {}", entity, e);
            }
        }
        return names;
    }
}
