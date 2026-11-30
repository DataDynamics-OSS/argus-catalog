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

import com.fasterxml.jackson.databind.ObjectMapper;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;

/**
 * Impala 쿼리 이벤트를 위한 비동기 HTTP 전송기.
 *
 * <p><b>Java 8 호환</b> — Impala 4.x 공식 이미지 등은 impalad 를 JDK 8 로 띄운다. Agent 는 impalad JVM 안에서
 * 로드되므로 Java 11 의 {@code java.net.http} 대신 {@link HttpURLConnection} 을 쓴다(빌드도 {@code --release 8}).</p>
 *
 * <p>캡처된 쿼리 이벤트를 Argus Catalog 수집 엔드포인트로 HTTP POST 한다. 요청은 전용 스레드 풀에서
 * 비동기로 전송되어 Impala 쿼리 처리를 절대 막지 않는다.</p>
 *
 * <p>JSON 페이로드 형식:</p>
 * <pre>
 * {
 *   "timestamp": 1742536200000,
 *   "query": "SELECT * FROM db.table",
 *   "plan": "01:SCAN HDFS ...",
 *   "user": "alice",
 *   "delegateUser": "bob",
 *   "platformId": "impala-19d0bfe954e3fd2cd"
 * }
 * </pre>
 */
public class QuerySender {

    private static final String LOG_PREFIX = "[ImpalaQueryAgent] ";

    private static String targetUrl;
    private static String platformId;
    private static String authToken;
    /** 수집 서버 인증 헤더(서버의 collector_token 과 일치해야 함). */
    public static final String TOKEN_HEADER = "X-Argus-Collector-Token";
    /** 연결/응답 타임아웃(ms). */
    static final int CONNECT_TIMEOUT_MS = 3_000;
    static final int READ_TIMEOUT_MS = 5_000;
    private static ObjectMapper objectMapper;
    private static ThreadPoolExecutor executor;
    private static final AtomicLong dropped = new AtomicLong();
    private static final AtomicLong failed = new AtomicLong();

    /** 전송 큐 기본 상한(건). */
    public static final int DEFAULT_QUEUE_CAPACITY = 10_000;
    /**
     * 전송 큐 최대 상한(건). ArrayBlockingQueue 는 생성 시 Object[capacity] 를 즉시 할당하므로
     * 과도한 값(예: 2147483647)은 impalad 기동 중 OOM/JVM abort 를 일으킨다 → 이 값으로 잘라낸다.
     */
    public static final int MAX_QUEUE_CAPACITY = 100_000;
    /** 전송 실패 로그는 1, N, 2N ... 번째만 남긴다(장애 시 로그 폭주 방지). */
    private static final long FAILURE_LOG_EVERY = 100;

    /** 기본 큐 상한으로 초기화한다. */
    public static void initialize(String url, String platform) {
        initialize(url, platform, DEFAULT_QUEUE_CAPACITY, null);
    }

    public static void initialize(String url, String platform, int queueCapacity) {
        initialize(url, platform, queueCapacity, null);
    }

    /**
     * 전송기를 초기화한다. {@link ImpalaQueryAgent#premain} 에서 한 번 호출된다.
     *
     * <p>전송 큐는 상한이 있다 — 수집 서버 장애·지연 시 가득 차면 새 이벤트를 버리고 개수만 센다.
     * 무제한 큐는 쿼리 원문·실행 계획을 impalad 힙에 계속 쌓아 OOM 을 일으킬 수 있다.</p>
     */
    public static void initialize(String url, String platform, int queueCapacity, String token) {
        authToken = token;
        targetUrl = url;
        platformId = platform;
        objectMapper = new ObjectMapper();
        executor = new ThreadPoolExecutor(
                1, 1, 0L, TimeUnit.MILLISECONDS,
                new ArrayBlockingQueue<>(clampCapacity(queueCapacity)),
                r -> {
                    Thread t = new Thread(r, "impala-query-sender");
                    t.setDaemon(true);
                    return t;
                },
                (r, ex) -> onDrop());
    }

    /**
     * 큐 상한을 1..{@link #MAX_QUEUE_CAPACITY} 범위로 보정한다. 0 이하는 기본값, 최대치 초과는 최대치로 자르고 경고를 남긴다.
     */
    static int clampCapacity(int requested) {
        if (requested <= 0) {
            return DEFAULT_QUEUE_CAPACITY;
        }
        if (requested > MAX_QUEUE_CAPACITY) {
            System.err.println(LOG_PREFIX + "queueCapacity=" + requested + " exceeds the maximum; capped at "
                    + MAX_QUEUE_CAPACITY + ".");
            return MAX_QUEUE_CAPACITY;
        }
        return requested;
    }

    /** 큐가 가득 차 버린 이벤트 누적 수. */
    public static long droppedCount() {
        return dropped.get();
    }

    private static void onDrop() {
        long n = dropped.incrementAndGet();
        // 장애 중 로그 폭주 방지: 1, 1000, 2000 ... 번째 드롭만 기록
        if (n == 1 || n % 1000 == 0) {
            System.err.println(LOG_PREFIX + "Send queue full, query event dropped (total " + n
                    + "). Check the collector.");
        }
    }

    /**
     * 쿼리 이벤트를 비동기로 전송한다.
     *
     * @param timestamp      쿼리 시작 시각(epoch millis)
     * @param query          SQL 쿼리 원문
     * @param plan           실행 계획(null 가능)
     * @param connectedUser  인증된 접속 사용자(session.connected_user)
     * @param delegateUser   위임/프록시 사용자(session.delegated_user, null 가능)
     * @param effectiveUser  유효 사용자(TSessionStateUtil.getEffectiveUser — 위임 사용자 있으면 그것, 없으면 접속 사용자)
     */
    public static void send(long timestamp, String query, String plan,
                            String connectedUser, String delegateUser, String effectiveUser) {
        send(timestamp, query, plan, connectedUser, delegateUser, effectiveUser, null);
    }

    /**
     * @param queryId Impala 쿼리 ID({@code hi:lo} 16진, null 가능) — 수집 서버가 CM 폴러 수집분과 병합하는 키
     */
    public static void send(long timestamp, String query, String plan,
                            String connectedUser, String delegateUser, String effectiveUser,
                            String queryId) {
        if (targetUrl == null || executor == null) return;
        try {
            enqueue(timestamp, query, plan, connectedUser, delegateUser, effectiveUser, queryId);
        } catch (Throwable t) {
            // 계측된 Impala 쿼리 경로 — 어떤 예외도 impalad 로 새면 안 된다.
            System.err.println(LOG_PREFIX + "Failed to enqueue query event: " + t);
        }
    }

    private static void enqueue(long timestamp, String query, String plan,
                                String connectedUser, String delegateUser, String effectiveUser,
                                String queryId) {
        // 호출 스레드에서 페이로드 구성(비용 작음)
        Map<String, Object> payload = new LinkedHashMap<>();
        if (queryId != null) {
            payload.put("queryId", queryId);
        }
        payload.put("timestamp", timestamp);
        payload.put("query", query);
        payload.put("plan", plan);
        payload.put("connectedUser", connectedUser);
        payload.put("delegateUser", delegateUser);
        payload.put("effectiveUser", effectiveUser);
        payload.put("platformId", platformId);

        // 백그라운드 스레드에서 전송(Impala 를 절대 막지 않음). 큐가 가득 차면 onDrop 으로 버린다.
        executor.execute(() -> {
            try {
                byte[] body = objectMapper.writeValueAsBytes(payload);
                String[] response = post(body);   // {상태 코드, 응답 본문}
                if (!"200".equals(response[0])) {
                    onFailure("Collector responded HTTP " + response[0] + ": " + abbreviate(response[1]));
                }
            } catch (Throwable t) {
                onFailure("쿼리 이벤트 전송 실패: " + t);
            }
        });
    }

    /**
     * JSON 본문을 POST 하고 {상태 코드, 응답 본문(최대 64KiB)} 을 돌려준다.
     * 응답 본문을 끝까지 읽어야 keep-alive 연결이 재사용된다.
     */
    static String[] post(byte[] body) throws IOException {
        HttpURLConnection conn = (HttpURLConnection) new URL(targetUrl).openConnection();
        try {
            conn.setRequestMethod("POST");
            conn.setDoOutput(true);
            conn.setConnectTimeout(CONNECT_TIMEOUT_MS);
            conn.setReadTimeout(READ_TIMEOUT_MS);
            conn.setRequestProperty("Content-Type", "application/json");
            if (authToken != null && !authToken.isEmpty()) {
                conn.setRequestProperty(TOKEN_HEADER, authToken);
            }
            conn.setFixedLengthStreamingMode(body.length);
            try (OutputStream out = conn.getOutputStream()) {
                out.write(body);
            }
            int status = conn.getResponseCode();
            InputStream in = status >= 400 ? conn.getErrorStream() : conn.getInputStream();
            return new String[] {String.valueOf(status), readQuietly(in)};
        } finally {
            conn.disconnect();
        }
    }

    private static String readQuietly(InputStream in) {
        if (in == null) return null;
        try (InputStream is = in) {
            ByteArrayOutputStream buf = new ByteArrayOutputStream();
            byte[] chunk = new byte[4096];
            int n;
            while ((n = is.read(chunk)) != -1 && buf.size() < 64 * 1024) {
                buf.write(chunk, 0, n);
            }
            return new String(buf.toByteArray(), StandardCharsets.UTF_8);
        } catch (IOException e) {
            return null;
        }
    }

    /** 전송 실패를 세고, 1, N, 2N ... 번째만 기록한다(수집 서버 장애 중 이벤트마다 로그가 쏟아지지 않게). */
    private static void onFailure(String message) {
        long n = failed.incrementAndGet();
        if (n == 1 || n % FAILURE_LOG_EVERY == 0) {
            System.err.println(LOG_PREFIX + message + " (total send failures: " + n + ")");
        }
    }

    /** 전송 실패 누적 수. */
    public static long failedCount() {
        return failed.get();
    }

    private static String abbreviate(String s) {
        if (s == null) return null;
        return s.length() > 300 ? s.substring(0, 300) + "..." : s;
    }
}
