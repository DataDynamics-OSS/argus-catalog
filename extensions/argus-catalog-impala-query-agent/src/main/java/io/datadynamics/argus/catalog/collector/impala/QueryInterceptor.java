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
package io.datadynamics.argus.catalog.collector.impala;

import java.lang.reflect.Method;

/**
 * ASM 으로 계측된 Impala Frontend 코드에서 호출되는 정적 인터셉터 메서드 모음.
 *
 * <p>{@code Frontend.createExecRequest()} 에 주입된 바이트코드가 이 메서드들을 호출한다.
 * Impala JAR 에 대한 컴파일 타임 의존을 피하기 위해, Impala 의 Thrift 객체에 리플렉션으로 접근한다.</p>
 *
 * <h3>버전 호환성</h3>
 * <ul>
 *   <li><b>Impala 3.x</b>: 첫 번째 인자가 곧 {@code TQueryCtx}</li>
 *   <li><b>Impala 4.0+</b>: 첫 번째 인자가 {@code PlanCtx} 이며, {@code getQueryContext()} 로
 *       내부의 {@code TQueryCtx} 에 접근</li>
 * </ul>
 * <p>인터셉터는 런타임에 리플렉션으로 인자 타입을 자동 판별한다.</p>
 *
 * <h3>추출 필드</h3>
 * <ul>
 *   <li>{@code timestamp} — 쿼리 시작 시각(epoch millis)</li>
 *   <li>{@code query} — SQL 쿼리 원문({@code TQueryCtx.client_request.stmt})</li>
 *   <li>{@code plan} — 실행 계획({@code TExecRequest.query_exec_request.query_plan})</li>
 *   <li>{@code user} — 접속 사용자({@code TQueryCtx.session.connected_user})</li>
 *   <li>{@code delegateUser} — 위임 사용자({@code TQueryCtx.session.delegated_user})</li>
 * </ul>
 */
public class QueryInterceptor {

    private static final String LOG_PREFIX = "[ImpalaQueryAgent] ";

    /**
     * PlanCtx 클래스명(Impala 4.x). 실제 클래스는 {@code Frontend} 의 중첩 클래스다(4.0 / 4.5 / CDP 7.3 jar 확인).
     * 이전 상수({@code planner.PlanCtx})는 존재하지 않는 이름이라 이 분기를 한 번도 타지 않았다 — 호환을 위해 함께 둔다.
     */
    private static final java.util.Set<String> PLAN_CTX_CLASSES = new java.util.HashSet<>(java.util.Arrays.asList(
            "org.apache.impala.service.Frontend$PlanCtx",
            "org.apache.impala.planner.PlanCtx"));

    /**
     * 쿼리 시작 시각을 보관하는 ThreadLocal.
     */
    private static final ThreadLocal<Long> QUERY_START_TIME = new ThreadLocal<>();

    /** 캡처 오류 누적 수(로그 폭주 방지용). */
    private static final java.util.concurrent.atomic.AtomicLong CAPTURE_ERRORS =
            new java.util.concurrent.atomic.AtomicLong();

    /**
     * {@code Frontend.createExecRequest(...)} 진입 시 호출된다.
     *
     * @param firstArg TQueryCtx(3.x) 또는 PlanCtx(4.x)
     */
    public static void onQueryStart(Object firstArg) {
        QUERY_START_TIME.set(System.currentTimeMillis());
    }

    /**
     * {@code Frontend.createExecRequest(...)} 종료 시 호출된다.
     *
     * @param execRequestObj TExecRequest 반환값
     * @param firstArg       TQueryCtx(3.x) 또는 PlanCtx(4.x)
     */
    public static void onQueryComplete(Object execRequestObj, Object firstArg) {
        try {
            long timestamp = QUERY_START_TIME.get() != null ? QUERY_START_TIME.get() : System.currentTimeMillis();
            QUERY_START_TIME.remove();

            // firstArg 에서 TQueryCtx 해소(3.x/4.x 모두 처리)
            Object queryCtx = resolveQueryCtx(firstArg);
            if (queryCtx == null) {
                System.err.println(LOG_PREFIX + "Cannot resolve TQueryCtx from: "
                        + (firstArg == null ? "null" : firstArg.getClass().getName()));
                return;
            }

            String query = extractQuery(queryCtx);
            String connectedUser = extractUser(queryCtx);          // session.connected_user
            String delegateUser = extractDelegateUser(queryCtx);   // session.delegated_user
            String effectiveUser = extractEffectiveUser(queryCtx); // TSessionStateUtil.getEffectiveUser()
            String plan = extractPlan(execRequestObj);
            String queryId = extractQueryId(queryCtx);              // CM 과 같은 Impala 쿼리 ID

            QuerySender.send(timestamp, query, plan, connectedUser, delegateUser, effectiveUser, queryId);

        } catch (Throwable t) {
            // Agent 는 절대로 호스트 프로세스를 죽여서는 안 된다 — Error(LinkageError·OOM 등)도 포함해
            // 어떤 것도 계측된 createExecRequest 로 전파하지 않는다.
            long n = CAPTURE_ERRORS.incrementAndGet();
            if (n == 1 || n % 100 == 0) {
                System.err.println(LOG_PREFIX + "Query event capture error (total " + n + "): " + t);
            }
        }
    }

    /**
     * 첫 번째 인자에서 TQueryCtx 를 해소한다.
     *
     * <ul>
     *   <li>Impala 3.x: firstArg 가 곧 TQueryCtx → 그대로 반환</li>
     *   <li>Impala 4.x: firstArg 가 PlanCtx → getQueryContext() 로 언랩</li>
     * </ul>
     */
    private static Object resolveQueryCtx(Object firstArg) {
        if (firstArg == null) return null;

        String className = firstArg.getClass().getName();

        // Impala 4.x: PlanCtx 가 TQueryCtx 를 감싼다
        if (PLAN_CTX_CLASSES.contains(className)) {
            Object queryCtx = invoke(firstArg, "getQueryContext");
            if (queryCtx != null) return queryCtx;

            // 폴백: 필드 직접 접근(protected 필드 queryCtx_) — TQueryCtx 객체 자체를 돌려준다.
            // 그것도 없으면 null(호출부가 경고 후 건너뜀) — PlanCtx 를 그대로 넘기면 빈 이벤트가 전송된다.
            return tryFieldGet(firstArg, "queryCtx_");
        }

        // Impala 3.x: firstArg 가 이미 TQueryCtx(또는 미지의 타입)
        // client_request getter 존재 여부로 확인
        if (invoke(firstArg, "getClient_request") != null
                || hasField(firstArg, "client_request")) {
            return firstArg;
        }

        // 미지의 타입 — 최후의 수단으로 PlanCtx 식 언랩 시도
        Object queryCtx = invoke(firstArg, "getQueryContext");
        if (queryCtx != null) return queryCtx;

        return firstArg;
    }

    /**
     * TQueryCtx 에서 쿼리 원문을 추출한다.
     * 경로: TQueryCtx.client_request.stmt
     */
    private static String extractQuery(Object queryCtx) {
        try {
            Object clientRequest = invoke(queryCtx, "getClient_request");
            if (clientRequest == null) {
                clientRequest = tryFieldGet(queryCtx, "client_request");
            }
            if (clientRequest == null) return null;

            Object stmt = invoke(clientRequest, "getStmt");
            if (stmt == null) {
                stmt = tryFieldGet(clientRequest, "stmt");
            }
            return stmt != null ? stmt.toString() : null;
        } catch (Exception e) {
            return null;
        }
    }

    /**
     * Impala 쿼리 ID — {@code TQueryCtx.query_id}(TUniqueId hi/lo)를 impalad·Cloudera Manager 와 같은
     * {@code %016x:%016x} 형식으로 만든다. 수집 서버는 이 값으로 CM 폴러 수집분과 같은 행에 병합한다.
     * 얻지 못하면 null(서버가 내용 해시 기반 ID 로 대체).
     */
    static String extractQueryId(Object queryCtx) {
        try {
            Object id = invoke(queryCtx, "getQuery_id");
            if (id == null) {
                id = tryFieldGet(queryCtx, "query_id");
            }
            if (id == null) return null;
            Object hi = invoke(id, "getHi");
            if (hi == null) hi = tryFieldGet(id, "hi");
            Object lo = invoke(id, "getLo");
            if (lo == null) lo = tryFieldGet(id, "lo");
            if (!(hi instanceof Long) || !(lo instanceof Long)) return null;
            return String.format("%016x:%016x", (Long) hi, (Long) lo);
        } catch (Exception e) {
            return null;
        }
    }

    /**
     * TQueryCtx 에서 접속 사용자를 추출한다.
     * 경로: TQueryCtx.session.connected_user
     */
    private static String extractUser(Object queryCtx) {
        try {
            Object session = invoke(queryCtx, "getSession");
            if (session == null) {
                session = tryFieldGet(queryCtx, "session");
            }
            if (session == null) return null;

            Object user = invoke(session, "getConnected_user");
            if (user == null) {
                user = tryFieldGet(session, "connected_user");
            }
            return user != null ? user.toString() : null;
        } catch (Exception e) {
            return null;
        }
    }

    /**
     * TQueryCtx 에서 위임 사용자를 추출한다.
     * 경로: TQueryCtx.session.delegated_user
     */
    private static String extractDelegateUser(Object queryCtx) {
        try {
            Object session = invoke(queryCtx, "getSession");
            if (session == null) {
                session = tryFieldGet(queryCtx, "session");
            }
            if (session == null) return null;

            Object delegatedUser = invoke(session, "getDelegated_user");
            if (delegatedUser == null) {
                delegatedUser = tryFieldGet(session, "delegated_user");
            }
            return delegatedUser != null ? delegatedUser.toString() : null;
        } catch (Exception e) {
            return null;
        }
    }

    /**
     * TSessionStateUtil.getEffectiveUser(session) 로 유효 사용자를 추출한다.
     *
     * <p>이 유틸은 delegated_user 가 설정돼 있으면 그것을, 아니면 connected_user 를 반환하는
     * Impala 표준 유틸이다. 컴파일 타임 의존을 피하려고 리플렉션으로 호출한다.</p>
     */
    private static String extractEffectiveUser(Object queryCtx) {
        try {
            Object session = invoke(queryCtx, "getSession");
            if (session == null) {
                session = tryFieldGet(queryCtx, "session");
            }
            if (session == null) return null;

            // TSessionStateUtil.getEffectiveUser(session) 시도
            try {
                Class<?> utilClass = Class.forName("org.apache.impala.util.TSessionStateUtil");
                java.lang.reflect.Method m = utilClass.getMethod("getEffectiveUser", session.getClass());
                Object result = m.invoke(null, session);
                if (result != null) return result.toString();
            } catch (ClassNotFoundException | NoSuchMethodException e) {
                // TSessionStateUtil 미존재 — 아래 수동 로직으로 폴백
            }

            // 수동 폴백: delegated_user 가 비어있지 않으면 그것을, 아니면 connected_user
            Object delegated = invoke(session, "getDelegated_user");
            if (delegated != null && !delegated.toString().isEmpty()) {
                return delegated.toString();
            }
            Object connected = invoke(session, "getConnected_user");
            return connected != null ? connected.toString() : null;
        } catch (Exception e) {
            return null;
        }
    }

    /**
     * TExecRequest 에서 실행 계획을 추출한다.
     * 경로: TExecRequest.query_exec_request.query_plan
     */
    private static String extractPlan(Object execRequest) {
        try {
            // 우선: TExecRequest.getQuery_exec_request().getQuery_plan()
            Object queryExecRequest = invoke(execRequest, "getQuery_exec_request");
            if (queryExecRequest != null) {
                Object plan = invoke(queryExecRequest, "getQuery_plan");
                if (plan != null) return plan.toString();
            }

            // 폴백: TExecRequest.getQuery_plan() (일부 버전)
            Object plan = invoke(execRequest, "getQuery_plan");
            if (plan != null) return plan.toString();

            return null;
        } catch (Exception e) {
            return null;
        }
    }

    // -------------------------------------------------------------------------
    // 리플렉션 유틸리티
    // -------------------------------------------------------------------------

    private static Object invoke(Object target, String methodName) {
        if (target == null) return null;
        try {
            Method method = target.getClass().getMethod(methodName);
            return method.invoke(target);
        } catch (NoSuchMethodException e) {
            return null;
        } catch (Exception e) {
            return null;
        }
    }

    private static Object tryFieldGet(Object target, String fieldName) {
        if (target == null) return null;
        try {
            java.lang.reflect.Field f = target.getClass().getField(fieldName);
            f.setAccessible(true);
            return f.get(target);
        } catch (Exception e) {
            // 선언 필드 시도(protected/private 필드용)
            try {
                java.lang.reflect.Field f = target.getClass().getDeclaredField(fieldName);
                f.setAccessible(true);
                return f.get(target);
            } catch (Exception e2) {
                return null;
            }
        }
    }

    private static boolean hasField(Object target, String fieldName) {
        try {
            target.getClass().getField(fieldName);
            return true;
        } catch (NoSuchFieldException e) {
            return false;
        }
    }
}
