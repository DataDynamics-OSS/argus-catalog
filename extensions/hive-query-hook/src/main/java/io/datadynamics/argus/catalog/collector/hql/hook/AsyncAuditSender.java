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

import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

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
 * Hive 감사 이벤트 비동기 전송기 (프로세스 전역 단일 인스턴스).
 *
 * <p>HiveServer2 는 쿼리마다 hook 인스턴스를 새로 만들 수 있으므로 전송 스레드·큐는 static 으로 공유한다.
 * 쿼리 스레드는 페이로드를 큐에 넣고 즉시 돌아가며, 전송은 데몬 스레드 1개가 순서대로 처리한다
 * (같은 queryId 의 RUNNING → SUCCESS/FAILED 순서 보존).</p>
 *
 * <ul>
 *   <li>큐는 상한이 있다 — 수집 서버 장애·지연 시 가득 차면 새 이벤트를 버리고 개수만 센다
 *       (HiveServer2 힙 보호).</li>
 *   <li>요청마다 응답 timeout 을 건다 — 수집 서버가 연결만 받고 멈춰도 전송 스레드가 영원히 묶이지 않는다.</li>
 * </ul>
 */
final class AsyncAuditSender {

    private static final Logger LOG = LoggerFactory.getLogger(AsyncAuditSender.class);

    static final int DEFAULT_QUEUE_CAPACITY = 10_000;
    /**
     * 전송 큐 최대 상한(건). ArrayBlockingQueue 는 생성 시 Object[capacity] 를 즉시 할당하므로
     * 과도한 값(예: 2147483647)은 쿼리 스레드에서 OOM 을 일으킨다 → 이 값으로 잘라낸다.
     */
    static final int MAX_QUEUE_CAPACITY = 100_000;
    /** 전송 실패 로그는 1, N, 2N ... 번째만 남긴다(장애 시 로그 폭주 방지). */
    private static final long FAILURE_LOG_EVERY = 100;
    /** 수집 서버 인증 헤더(서버의 collector_token 과 일치해야 함). */
    static final String TOKEN_HEADER = "X-Argus-Collector-Token";
    static final long DEFAULT_REQUEST_TIMEOUT_MS = 5_000L;

    private static volatile AsyncAuditSender instance;
    /**
     * 전송기 생성이 한 번 실패하면 true — 이후 쿼리마다 재시도(매번 OOM·예외)하지 않고 수집만 끈다.
     * 설정을 고친 뒤 HiveServer2 를 재시작하면 다시 시도한다.
     */
    private static volatile boolean initFailed;

    private final HttpClient httpClient;
    private final ObjectMapper objectMapper = new ObjectMapper();
    private final ThreadPoolExecutor executor;
    private final Duration requestTimeout;
    private final AtomicLong dropped = new AtomicLong();
    private final AtomicLong failed = new AtomicLong();

    private AsyncAuditSender(int queueCapacity, long requestTimeoutMs) {
        this.httpClient = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(3))
                .build();
        this.requestTimeout = Duration.ofMillis(requestTimeoutMs);
        this.executor = new ThreadPoolExecutor(
                1, 1, 0L, TimeUnit.MILLISECONDS,
                new ArrayBlockingQueue<>(queueCapacity),
                r -> {
                    Thread t = new Thread(r, "argus-hive-audit-sender");
                    t.setDaemon(true);
                    return t;
                },
                (r, ex) -> onDrop());
        LOG.info("Hive Query Audit 비동기 전송기 초기화: queueCapacity={}, requestTimeoutMs={}",
                queueCapacity, requestTimeoutMs);
    }

    /**
     * 최초 호출 시점의 설정으로 전역 전송기를 만든다(이후 설정 변경은 HiveServer2 재시작 시 반영).
     *
     * @return 전송기. 생성에 실패했으면(이번 또는 이전 호출) {@code null} — 호출자는 수집을 건너뛴다.
     */
    static AsyncAuditSender get(int queueCapacity, long requestTimeoutMs) {
        AsyncAuditSender s = instance;
        if (s != null || initFailed) {
            return s;
        }
        synchronized (AsyncAuditSender.class) {
            s = instance;
            if (s == null && !initFailed) {
                try {
                    s = new AsyncAuditSender(
                            clampCapacity(queueCapacity),
                            requestTimeoutMs > 0 ? requestTimeoutMs : DEFAULT_REQUEST_TIMEOUT_MS);
                    instance = s;
                } catch (Throwable t) {
                    // 실패를 고정(sticky)한다 — 쿼리마다 재시도하면 매 쿼리가 같은 비용·오류를 반복한다.
                    initFailed = true;
                    LOG.error("Hive Query Audit 전송기 초기화 실패 — HiveServer2 재시작 전까지 수집을 비활성화합니다: {}",
                            t.toString(), t);
                }
            }
        }
        return s;
    }

    /**
     * 큐 상한을 1..{@link #MAX_QUEUE_CAPACITY} 범위로 보정한다. 0 이하는 기본값, 최대치 초과는 최대치로 자르고 경고를 남긴다.
     */
    static int clampCapacity(int requested) {
        if (requested <= 0) {
            return DEFAULT_QUEUE_CAPACITY;
        }
        if (requested > MAX_QUEUE_CAPACITY) {
            LOG.warn("{}={} 은 최대치를 넘어 {} 로 제한합니다.",
                    QueryAuditHook.PROP_QUEUE_CAPACITY, requested, MAX_QUEUE_CAPACITY);
            return MAX_QUEUE_CAPACITY;
        }
        return requested;
    }

    /** 이벤트를 큐에 넣는다. 절대 블록하거나 예외를 던지지 않는다. */
    void enqueue(String targetUrl, String token, Map<String, Object> payload) {
        try {
            executor.execute(() -> post(targetUrl, token, payload));
        } catch (Throwable t) {
            LOG.warn("Hive Query Audit 이벤트를 큐에 넣지 못했습니다: {}", t.toString());
        }
    }

    long droppedCount() {
        return dropped.get();
    }

    private void post(String targetUrl, String token, Map<String, Object> payload) {
        try {
            HttpRequest.Builder builder = HttpRequest.newBuilder()
                    .uri(URI.create(targetUrl))
                    .header("Content-Type", "application/json")
                    .timeout(requestTimeout)
                    .POST(HttpRequest.BodyPublishers.ofString(objectMapper.writeValueAsString(payload)));
            if (token != null && !token.isEmpty()) {
                builder.header(TOKEN_HEADER, token);
            }
            HttpRequest request = builder.build();
            HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
            if (response.statusCode() / 100 != 2) {
                long n = failed.incrementAndGet();
                if (n == 1 || n % FAILURE_LOG_EVERY == 0) {
                    LOG.warn("Hive Query Audit 수집 서버 응답 HTTP {}: queryId={}, body={} (전송 실패 누적 {}건)",
                            response.statusCode(), payload.get("queryId"), abbreviate(response.body()), n);
                }
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        } catch (Throwable t) {
            long n = failed.incrementAndGet();
            if (n == 1 || n % FAILURE_LOG_EVERY == 0) {
                LOG.warn("Hive Query Audit 송신 실패: queryId={}, 원인: {} (전송 실패 누적 {}건)",
                        payload.get("queryId"), t.toString(), n);
            }
        }
    }

    private void onDrop() {
        long n = dropped.incrementAndGet();
        // 장애 중 로그 폭주 방지: 1, 1000, 2000 ... 번째 드롭만 기록
        if (n == 1 || n % 1000 == 0) {
            LOG.warn("Hive Query Audit 전송 큐가 가득 차 이벤트를 버렸습니다(누적 {}건). 수집 서버 상태를 확인하세요.", n);
        }
    }

    private static String abbreviate(String s) {
        if (s == null) return null;
        return s.length() > 300 ? s.substring(0, 300) + "..." : s;
    }
}
