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
package io.datadynamics.argus.catalog.collector.trino;

import com.fasterxml.jackson.databind.ObjectMapper;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.Map;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;

/**
 * Trino 쿼리 이벤트를 위한 비동기 HTTP 전송기.
 *
 * <p>쿼리 이벤트를 백그라운드 스레드에서 Argus Catalog 수집 엔드포인트로 HTTP POST 한다.
 * platformId 는 각 페이로드에 자동으로 덧붙인다.</p>
 */
public class QuerySender {

    private static final String LOG_PREFIX = "[ArgusQueryAudit] ";

    private final String targetUrl;
    private final String platformId;
    private final HttpClient httpClient;
    private final ObjectMapper objectMapper;
    private final ThreadPoolExecutor executor;
    private final AtomicLong dropped = new AtomicLong();
    private final AtomicLong failed = new AtomicLong();
    private final String authToken;

    /** 수집 서버 인증 헤더(서버의 collector_token 과 일치해야 함). */
    public static final String TOKEN_HEADER = "X-Argus-Collector-Token";

    /** 전송 큐 기본 상한(건). */
    public static final int DEFAULT_QUEUE_CAPACITY = 10_000;
    /**
     * 전송 큐 최대 상한(건). ArrayBlockingQueue 는 생성 시 Object[capacity] 를 즉시 할당하므로
     * 과도한 값(예: 2147483647)은 coordinator 의 이벤트 리스너 로딩 중 OOM 을 일으킨다 → 이 값으로 잘라낸다.
     */
    public static final int MAX_QUEUE_CAPACITY = 100_000;
    /** 전송 실패 로그는 1, N, 2N ... 번째만 남긴다(장애 시 로그 폭주 방지). */
    private static final long FAILURE_LOG_EVERY = 100;

    public QuerySender(String targetUrl, String platformId) {
        this(targetUrl, platformId, DEFAULT_QUEUE_CAPACITY, null);
    }

    public QuerySender(String targetUrl, String platformId, int queueCapacity) {
        this(targetUrl, platformId, queueCapacity, null);
    }

    /**
     * @param queueCapacity 전송 큐 상한. 수집 서버 장애·지연 시 가득 차면 새 이벤트를 버리고 개수만 센다
     *                      — 무제한 큐는 쿼리 원문·계획을 coordinator 힙에 쌓아 OOM 을 일으킬 수 있다.
     */
    public QuerySender(String targetUrl, String platformId, int queueCapacity, String authToken) {
        this.authToken = authToken;
        this.targetUrl = targetUrl;
        this.platformId = platformId;
        this.httpClient = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)  // 평문 http 에서 HTTP_2 는 h2c Upgrade 헤더를 붙여 uvicorn(httptools)이 본문을 버림
                .connectTimeout(Duration.ofSeconds(5))
                .build();
        this.objectMapper = new ObjectMapper();
        int capacity = clampCapacity(queueCapacity);
        this.executor = new ThreadPoolExecutor(
                1, 1, 0L, TimeUnit.MILLISECONDS,
                new ArrayBlockingQueue<>(capacity),
                r -> {
                    Thread t = new Thread(r, "argus-trino-query-sender");
                    t.setDaemon(true);
                    return t;
                },
                (r, ex) -> onDrop());

        System.out.println(LOG_PREFIX + "QuerySender 초기화됨.");
        System.out.println(LOG_PREFIX + "  Target URL  : " + targetUrl);
        System.out.println(LOG_PREFIX + "  Platform ID : " + platformId);
        System.out.println(LOG_PREFIX + "  Queue cap   : " + capacity);
    }

    /**
     * 큐 상한을 1..{@link #MAX_QUEUE_CAPACITY} 범위로 보정한다. 0 이하는 기본값, 최대치 초과는 최대치로 자르고 경고를 남긴다.
     */
    static int clampCapacity(int requested) {
        if (requested <= 0) {
            return DEFAULT_QUEUE_CAPACITY;
        }
        if (requested > MAX_QUEUE_CAPACITY) {
            System.err.println(LOG_PREFIX + "queue-capacity=" + requested + " 은 최대치를 넘어 "
                    + MAX_QUEUE_CAPACITY + " 로 제한합니다.");
            return MAX_QUEUE_CAPACITY;
        }
        return requested;
    }

    /** 전송 실패 누적 수. */
    public long failedCount() {
        return failed.get();
    }

    /** 전송 실패를 세고, 1, N, 2N ... 번째만 기록한다(수집 서버 장애 중 이벤트마다 로그가 쏟아지지 않게). */
    private void onFailure(String message) {
        long n = failed.incrementAndGet();
        if (n == 1 || n % FAILURE_LOG_EVERY == 0) {
            System.err.println(LOG_PREFIX + message + " (전송 실패 누적 " + n + "건)");
        }
    }

    private static String abbreviate(String s) {
        if (s == null) return null;
        return s.length() > 300 ? s.substring(0, 300) + "..." : s;
    }

    /** 큐가 가득 차 버린 이벤트 누적 수. */
    public long droppedCount() {
        return dropped.get();
    }

    private void onDrop() {
        long n = dropped.incrementAndGet();
        // 장애 중 로그 폭주 방지: 1, 1000, 2000 ... 번째 드롭만 기록
        if (n == 1 || n % 1000 == 0) {
            System.err.println(LOG_PREFIX + "전송 큐가 가득 차 쿼리 이벤트를 버렸습니다(누적 " + n
                    + "건). Collector 상태를 확인하세요.");
        }
    }

    /**
     * 쿼리 이벤트 페이로드를 비동기로 전송한다.
     */
    public void send(Map<String, Object> payload) {
        try {
            payload.put("platformId", platformId);
            // 큐가 가득 차면 onDrop 으로 버린다(coordinator 를 막거나 힙을 키우지 않음).
            executor.execute(() -> post(payload));
        } catch (Throwable t) {
            System.err.println(LOG_PREFIX + "쿼리 이벤트 enqueue 실패: " + t);
        }
    }

    private void post(Map<String, Object> payload) {
        try {
            String json = objectMapper.writeValueAsString(payload);
            HttpRequest.Builder builder = HttpRequest.newBuilder()
                    .uri(URI.create(targetUrl))
                    .header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString(json))
                    .timeout(Duration.ofSeconds(10));
            if (authToken != null && !authToken.isEmpty()) {
                builder.header(TOKEN_HEADER, authToken);
            }
            HttpRequest request = builder.build();

            HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
            if (response.statusCode() != 200) {
                onFailure("Collector가 HTTP " + response.statusCode() + " 로 응답: " + abbreviate(response.body()));
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        } catch (Throwable t) {
            onFailure("쿼리 이벤트 전송 실패: " + t);
        }
    }

    /**
     * 정상 종료 — 대기 중인 이벤트를 모두 비운다.
     */
    public void shutdown() {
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
