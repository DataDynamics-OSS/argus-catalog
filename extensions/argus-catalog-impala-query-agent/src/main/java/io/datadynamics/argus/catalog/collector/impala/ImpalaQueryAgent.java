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

import java.lang.instrument.Instrumentation;

/**
 * Impala 쿼리 수집을 위한 Java Agent 진입점.
 *
 * <p>Impala daemon JVM 에 부착되어 Frontend 클래스를 계측해 쿼리 실행을 가로챈다. 캡처된 쿼리
 * 이벤트(시각·쿼리·계획·사용자·위임 사용자)는 Argus Catalog 수집 엔드포인트로 HTTP POST 된다.</p>
 *
 * <h3>사용법</h3>
 * <pre>
 * # Impala daemon JVM 옵션에 추가:
 * -javaagent:/path/to/impala-query-agent-0.5.0.jar=targetUrl=http://host:4620/collector/impala/query,platformId=impala-19d0bfe954e3fd2cd
 * </pre>
 *
 * <h3>Agent 파라미터</h3>
 * <ul>
 *   <li>{@code targetUrl} — 수집 엔드포인트 URL(필수)</li>
 *   <li>{@code platformId} — Argus Catalog 플랫폼 ID(필수)</li>
 *   <li>{@code enabled} — agent 활성/비활성(기본값: true)</li>
 *   <li>{@code queueCapacity} — 전송 큐 상한(기본 10000, 1..100000 으로 보정)</li>
 * </ul>
 *
 * @author KIM BYOUNG GON
 */
public class ImpalaQueryAgent {

    private static final String LOG_PREFIX = "[ImpalaQueryAgent] ";

    public static void premain(String agentArgs, Instrumentation inst) {
        // Agent 초기화 실패(설정 오류·OOM·LinkageError 등)가 impalad 기동을 중단시키면 안 된다.
        // premain 에서 Throwable 이 새면 JVM 이 abort(exit 134)하므로 모두 잡아 Agent 만 비활성화한다.
        try {
            start(agentArgs, inst);
        } catch (Throwable t) {
            try {
                System.err.println(LOG_PREFIX + "Agent initialization failed; query capture disabled, impalad continues: " + t);
            } catch (Throwable ignored) {
                // 로그조차 실패해도 호스트 기동은 계속
            }
        }
    }

    private static void start(String agentArgs, Instrumentation inst) {
        AgentConfig config = AgentConfig.parse(agentArgs);

        if (!config.isEnabled()) {
            System.out.println(LOG_PREFIX + "Agent is disabled.");
            return;
        }

        if (config.getTargetUrl() == null || config.getTargetUrl().isEmpty()) {
            System.err.println(LOG_PREFIX + "Error: targetUrl is required. "
                    + "Usage: -javaagent:impala-query-agent.jar=targetUrl=http://host:port/collector/impala/query,platformId=xxx");
            return;
        }

        // 쿼리 전송기 초기화(큐 상한은 1..QuerySender.MAX_QUEUE_CAPACITY 로 보정됨)
        QuerySender.initialize(config.getTargetUrl(), config.getPlatformId(), config.getQueueCapacity(),
                config.getToken());

        // 클래스 트랜스포머 등록 — 전송기 초기화가 성공한 뒤에만(실패 시 계측 자체를 하지 않음)
        inst.addTransformer(new ImpalaQueryTransformer(), true);

        System.out.println(LOG_PREFIX + "Agent loaded.");
        System.out.println(LOG_PREFIX + "  Target URL  : " + config.getTargetUrl());
        System.out.println(LOG_PREFIX + "  Platform ID : " + config.getPlatformId());
    }
}
