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

/**
 * {@code -javaagent} 인자 문자열에서 파싱한 Agent 설정.
 *
 * <p>형식: {@code key1=value1,key2=value2,...}</p>
 *
 * <p>지원 키:</p>
 * <ul>
 *   <li>{@code targetUrl} — 수집 엔드포인트 URL</li>
 *   <li>{@code platformId} — Argus Catalog 플랫폼 ID</li>
 *   <li>{@code enabled} — true/false(기본값: true)</li>
 *   <li>{@code token} — 수집 서버 인증 토큰(서버 collector_token, 헤더 X-Argus-Collector-Token)</li>
 *   <li>{@code queueCapacity} — 전송 큐 상한(건, 기본값: 10000, 최대 100000 — 초과값은
 *       {@link QuerySender#MAX_QUEUE_CAPACITY} 로 보정). 가득 차면 새 이벤트를 버린다</li>
 * </ul>
 */
public class AgentConfig {

    private String targetUrl;
    private String platformId = "";
    private boolean enabled = true;
    private int queueCapacity = QuerySender.DEFAULT_QUEUE_CAPACITY;
    private String token = "";

    public String getTargetUrl() {
        return targetUrl;
    }

    public String getPlatformId() {
        return platformId;
    }

    public boolean isEnabled() {
        return enabled;
    }

    public int getQueueCapacity() {
        return queueCapacity;
    }

    public String getToken() {
        return token;
    }

    /**
     * agent 인자 문자열을 설정 객체로 파싱한다.
     *
     * @param agentArgs 콤마로 구분된 key=value 쌍
     * @return 파싱된 설정
     */
    public static AgentConfig parse(String agentArgs) {
        AgentConfig config = new AgentConfig();
        if (agentArgs == null || agentArgs.trim().isEmpty()) {
            return config;
        }
        for (String pair : agentArgs.split(",")) {
            String[] kv = pair.split("=", 2);
            if (kv.length != 2) continue;
            String key = kv[0].trim();
            String value = kv[1].trim();
            switch (key) {
                case "targetUrl":
                    config.targetUrl = value;
                    break;
                case "platformId":
                    config.platformId = value;
                    break;
                case "enabled":
                    config.enabled = "true".equalsIgnoreCase(value);
                    break;
                case "token":
                    config.token = value;
                    break;
                case "queueCapacity":
                    try {
                        config.queueCapacity = Integer.parseInt(value);
                    } catch (NumberFormatException ignored) {
                        // 잘못된 값(정수 범위 초과 포함)이면 기본값 유지. 범위 보정은 QuerySender.clampCapacity 에서.
                    }
                    break;
            }
        }
        return config;
    }
}
