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
package io.datadynamics.argus.catalog.collector.starrocks;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.starrocks.plugin.AuditEvent;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;

/**
 * StarRocks 감사 이벤트를 위한 비동기 HTTP 전송기.
 *
 * <p>이벤트는 내부 큐에 버퍼링되어 백그라운드 스레드에서 일괄 전송된다. 이로써
 * {@link QueryAuditPlugin#exec(AuditEvent)} 가 StarRocks 쿼리 처리를 막지 않고 즉시 반환한다.</p>
 *
 * <p>JSON 페이로드 형식:</p>
 * <pre>
 * {
 *   "queryId": "abc-123",
 *   "query": "SELECT * FROM db.table",
 *   "user": "alice",
 *   "authorizedUser": "alice@REALM",
 *   "database": "analytics",
 *   "catalog": "default_catalog",
 *   "state": "EOF",
 *   "queryTimeMs": 1500,
 *   "scanRows": 10000,
 *   "scanBytes": 1048576,
 *   "returnRows": 100,
 *   "cpuCostNs": 500000000,
 *   "memCostBytes": 268435456,
 *   "timestamp": 1742536200000,
 *   "digest": "a1b2c3d4",
 *   "platformId": "starrocks-019538a3e7c84f2b1"
 * }
 * </pre>
 */
public class QuerySender {

    private static final String LOG_PREFIX = "[ArgusAuditPlugin] ";
    /** 전송 큐 상한(건, 고정). LinkedBlockingQueue 라 미리 할당되지 않는다. */
    private static final int QUEUE_CAPACITY = 10000;
    /** 드롭 로그는 1, 1000, 2000 ... 번째만 남긴다. */
    private static final long DROP_LOG_EVERY = 1000;
    /** 전송 실패 로그는 1, 100, 200 ... 번째만 남긴다. */
    private static final long FAILURE_LOG_EVERY = 100;

    private final String targetUrl;
    private final String platformId;
    private final HttpClient httpClient;
    private final ObjectMapper objectMapper;
    private final ExecutorService executor;
    private final LinkedBlockingQueue<Map<String, Object>> queue;
    private volatile boolean running = true;
    private final AtomicLong dropped = new AtomicLong();
    private final AtomicLong failed = new AtomicLong();

    /** 수집 서버 인증 헤더(서버의 collector_token 과 일치해야 함). */
    public static final String TOKEN_HEADER = "X-Argus-Collector-Token";
    private final String authToken;

    public QuerySender(String targetUrl, String platformId) {
        this(targetUrl, platformId, null);
    }

    public QuerySender(String targetUrl, String platformId, String authToken) {
        this.authToken = authToken;
        this.targetUrl = targetUrl;
        this.platformId = platformId;
        this.httpClient = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)  // 평문 http 에서 HTTP_2 는 h2c Upgrade 헤더를 붙여 uvicorn(httptools)이 본문을 버림
                .connectTimeout(Duration.ofSeconds(3))
                .build();
        this.objectMapper = new ObjectMapper();
        this.queue = new LinkedBlockingQueue<>(QUEUE_CAPACITY);

        // 백그라운드 전송 스레드
        this.executor = Executors.newSingleThreadExecutor(r -> {
            Thread t = new Thread(r, "argus-starrocks-audit-sender");
            t.setDaemon(true);
            return t;
        });
        this.executor.submit(this::senderLoop);
    }

    /**
     * 감사 이벤트를 비동기 전송 큐에 넣는다. 논블로킹.
     */
    public void send(AuditEvent event) {
        Map<String, Object> payload = buildPayload(event);
        if (!queue.offer(payload)) {
            // 큐가 가득 참 — StarRocks 에 백프레셔가 걸리지 않도록 이벤트를 버린다.
            // 장애 중 로그 폭주 방지: 1, 1000, 2000 ... 번째 드롭만 기록
            long n = dropped.incrementAndGet();
            if (n == 1 || n % DROP_LOG_EVERY == 0) {
                System.err.println(LOG_PREFIX + "Queue full, event dropped (total " + n + ", last queryId="
                        + event.queryId + "). Check the collector.");
            }
        }
    }

    /** 큐가 가득 차 버린 이벤트 누적 수. */
    public long droppedCount() {
        return dropped.get();
    }

    /** 전송 실패 누적 수. */
    public long failedCount() {
        return failed.get();
    }

    /** 전송 실패를 세고, 1, N, 2N ... 번째만 기록한다. */
    private void onFailure(String message) {
        long n = failed.incrementAndGet();
        if (n == 1 || n % FAILURE_LOG_EVERY == 0) {
            System.err.println(LOG_PREFIX + message + " (total send failures: " + n + ")");
        }
    }

    private static String abbreviate(String s) {
        if (s == null) return null;
        return s.length() > 300 ? s.substring(0, 300) + "..." : s;
    }

    /**
     * 큐를 비우며 이벤트를 전송하는 백그라운드 루프.
     */
    private void senderLoop() {
        while (running || !queue.isEmpty()) {
            try {
                Map<String, Object> payload = queue.poll(1, TimeUnit.SECONDS);
                if (payload == null) continue;

                String json = objectMapper.writeValueAsString(payload);
                HttpRequest.Builder builder = HttpRequest.newBuilder()
                        .uri(URI.create(targetUrl))
                        .header("Content-Type", "application/json")
                        .POST(HttpRequest.BodyPublishers.ofString(json))
                        .timeout(Duration.ofSeconds(5));
                if (authToken != null && !authToken.isEmpty()) {
                    builder.header(TOKEN_HEADER, authToken);
                }
                HttpRequest request = builder.build();

                HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
                if (response.statusCode() != 200) {
                    onFailure("Collector responded HTTP " + response.statusCode() + ": " + abbreviate(response.body()));
                }
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                break;
            } catch (Throwable t) {
                // Error 까지 잡아 전송 스레드가 죽지 않게 한다(죽으면 이후 이벤트가 큐에만 쌓이고 버려짐)
                onFailure("Failed to send event: " + t);
            }
        }
    }

    private Map<String, Object> buildPayload(AuditEvent event) {
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("queryId", event.queryId);
        payload.put("query", event.stmt);
        payload.put("user", event.user);
        payload.put("authorizedUser", event.authorizedUser);
        payload.put("clientIp", event.clientIp);
        payload.put("database", event.db);
        payload.put("catalog", event.catalog);
        payload.put("state", event.state);
        payload.put("errorCode", event.errorCode);
        payload.put("queryTimeMs", event.queryTime);
        payload.put("scanRows", event.scanRows);
        payload.put("scanBytes", event.scanBytes);
        payload.put("returnRows", event.returnRows);
        payload.put("cpuCostNs", event.cpuCostNs);
        payload.put("memCostBytes", event.memCostBytes);
        payload.put("timestamp", event.timestamp);
        payload.put("digest", event.digest);
        payload.put("isQuery", event.isQuery);
        payload.put("feIp", event.feIp);
        payload.put("stmtId", event.stmtId);
        payload.put("pendingTimeMs", event.pendingTimeMs);
        payload.put("platformId", platformId);
        return payload;
    }

    public void shutdown() {
        running = false;
        executor.shutdown();
        try {
            if (!executor.awaitTermination(10, TimeUnit.SECONDS)) {
                executor.shutdownNow();
            }
        } catch (InterruptedException e) {
            executor.shutdownNow();
            Thread.currentThread().interrupt();
        }
    }
}
