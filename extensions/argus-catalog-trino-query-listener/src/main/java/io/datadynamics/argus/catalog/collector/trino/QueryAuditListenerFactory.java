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

import io.trino.spi.eventlistener.EventListener;
import io.trino.spi.eventlistener.EventListenerFactory;

import java.util.Map;

/**
 * {@link QueryAuditListener} 인스턴스를 생성하는 팩토리.
 *
 * <p>설정은 {@code etc/event-listener.properties} 에서 읽는다:</p>
 * <pre>
 * event-listener.name=argus-query-audit
 * target-url=http://query-service:4620/collector/trino/query
 * platform-id=trino-019538a3e7c84f2b1
 * queue-capacity=10000   # 선택, 1..100000(초과값은 100000 으로 보정)
 * </pre>
 */
public class QueryAuditListenerFactory implements EventListenerFactory {

    private static final String NAME = "argus-query-audit";

    @Override
    public String getName() {
        return NAME;
    }

    @Override
    public EventListener create(Map<String, String> config, EventListenerContext context) {
        String targetUrl = config.getOrDefault("target-url", "").trim();
        String platformId = config.getOrDefault("platform-id", "").trim();

        if (targetUrl.isEmpty()) {
            throw new IllegalArgumentException(
                    "event-listener.properties 에 필수 속성 'target-url' 이 없습니다");
        }
        java.net.URI uri = java.net.URI.create(targetUrl);   // 잘못된 URL 이면 기동 시점에 실패(조용한 전송 실패 방지)
        if (uri.getScheme() == null || uri.getHost() == null) {
            throw new IllegalArgumentException("event-listener.properties 'target-url' 이 올바른 URL 이 아닙니다: "
                    + targetUrl);
        }

        int queueCapacity = QuerySender.DEFAULT_QUEUE_CAPACITY;
        try {
            queueCapacity = Integer.parseInt(config.getOrDefault(
                    "queue-capacity", String.valueOf(QuerySender.DEFAULT_QUEUE_CAPACITY)).trim());
        } catch (NumberFormatException ignored) {
            // 잘못된 값(int 범위 초과 포함)이면 기본값 유지.
            // 1..QuerySender.MAX_QUEUE_CAPACITY 범위 보정은 QuerySender 생성자에서 한다.
        }
        String authToken = config.getOrDefault("auth-token", "").trim();
        QuerySender sender = new QuerySender(targetUrl, platformId, queueCapacity, authToken);
        return new QueryAuditListener(sender);
    }
}
