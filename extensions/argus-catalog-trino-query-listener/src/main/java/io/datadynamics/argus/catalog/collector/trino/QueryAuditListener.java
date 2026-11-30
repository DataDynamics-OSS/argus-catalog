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

import io.trino.spi.eventlistener.ColumnDetail;
import io.trino.spi.eventlistener.EventListener;
import io.trino.spi.eventlistener.OutputColumnMetadata;
import io.trino.spi.eventlistener.QueryCompletedEvent;
import io.trino.spi.eventlistener.QueryContext;
import io.trino.spi.eventlistener.QueryIOMetadata;
import io.trino.spi.eventlistener.QueryInputMetadata;
import io.trino.spi.eventlistener.QueryMetadata;
import io.trino.spi.eventlistener.QueryOutputMetadata;
import io.trino.spi.eventlistener.QueryStatistics;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

/**
 * 완료된 쿼리 이벤트를 캡처해 Argus Catalog 수집 엔드포인트로 전송하는 Trino EventListener.
 *
 * <p>Trino 는 쿼리 플랜에서 입출력 테이블을 자체적으로 해소하므로 lineage 를 위한 SQL 파싱이
 * 필요 없다. 리스너는 다음을 추출한다:</p>
 * <ul>
 *   <li>쿼리 원문, 쿼리 ID, 쿼리 상태</li>
 *   <li>사용자, principal, source(클라이언트 도구)</li>
 *   <li>입력 테이블(catalog.schema.table)과 읽은 컬럼</li>
 *   <li>출력 테이블(catalog.schema.table)과 기록한 컬럼, 출력 컬럼별 소스 컬럼(컬럼 lineage)</li>
 *   <li>쿼리 플랜(텍스트)</li>
 *   <li>시간/리소스 사용량</li>
 *   <li>실패 시 오류 정보</li>
 * </ul>
 */
public class QueryAuditListener implements EventListener {

    private static final String LOG_PREFIX = "[ArgusQueryAudit] ";

    private final QuerySender sender;

    public QueryAuditListener(QuerySender sender) {
        this.sender = sender;
        System.out.println(LOG_PREFIX + "EventListener 초기화됨.");
    }

    @Override
    public void queryCompleted(QueryCompletedEvent event) {
        try {
            Map<String, Object> payload = buildPayload(event);
            sender.send(payload);
        } catch (Exception e) {
            System.err.println(LOG_PREFIX + "쿼리 이벤트 처리 오류: " + e.getMessage());
        }
    }

    private Map<String, Object> buildPayload(QueryCompletedEvent event) {
        QueryMetadata metadata = event.getMetadata();
        QueryContext context = event.getContext();
        QueryIOMetadata io = event.getIoMetadata();
        QueryStatistics stats = event.getStatistics();

        Map<String, Object> payload = new LinkedHashMap<>();

        // 쿼리 식별 정보
        payload.put("queryId", metadata.getQueryId());
        payload.put("query", metadata.getQuery());
        payload.put("queryState", metadata.getQueryState());
        payload.put("queryType", context.getQueryType().map(Enum::name).orElse(null));

        // 사용자 정보
        payload.put("user", context.getUser());
        payload.put("principal", context.getPrincipal().orElse(null));
        payload.put("source", context.getSource().orElse(null));
        payload.put("catalog", context.getCatalog().orElse(null));
        payload.put("schema", context.getSchema().orElse(null));
        payload.put("remoteClientAddress", context.getRemoteClientAddress().orElse(null));

        // 시간 정보
        payload.put("createTime", event.getCreateTime().toEpochMilli());
        payload.put("executionStartTime", event.getExecutionStartTime().toEpochMilli());
        payload.put("endTime", event.getEndTime().toEpochMilli());
        payload.put("wallTimeMs", stats.getWallTime().toMillis());
        payload.put("cpuTimeMs", stats.getCpuTime().toMillis());
        payload.put("queuedTimeMs", stats.getQueuedTime().toMillis());

        // 실행 계획
        payload.put("plan", metadata.getPlan().orElse(null));

        // 입력 테이블(lineage source)
        List<Map<String, Object>> inputs = new ArrayList<>();
        for (QueryInputMetadata input : io.getInputs()) {
            Map<String, Object> inputMap = new LinkedHashMap<>();
            inputMap.put("catalog", input.getCatalogName());
            inputMap.put("schema", input.getSchema());
            inputMap.put("table", input.getTable());
            inputMap.put("columns", input.getColumns().stream()
                    .map(QueryInputMetadata.Column::name)  // SPI 479: record 접근자
                    .toList());
            input.getPhysicalInputBytes().ifPresent(v -> inputMap.put("physicalInputBytes", v));
            input.getPhysicalInputRows().ifPresent(v -> inputMap.put("physicalInputRows", v));
            inputs.add(inputMap);
        }
        payload.put("inputs", inputs);

        // 출력 테이블(lineage target)
        Optional<QueryOutputMetadata> outputOpt = io.getOutput();
        if (outputOpt.isPresent()) {
            QueryOutputMetadata output = outputOpt.get();
            Map<String, Object> outputMap = new LinkedHashMap<>();
            outputMap.put("catalog", output.getCatalogName());
            outputMap.put("schema", output.getSchema());
            outputMap.put("table", output.getTable());
            output.getColumns().ifPresent(cols -> {
                outputMap.put("columns", cols.stream()
                        .map(OutputColumnMetadata::getColumnName)
                        .toList());
                outputMap.put("columnLineage", buildColumnLineage(cols));
            });
            payload.put("output", outputMap);
        } else {
            payload.put("output", null);
        }

        // 리소스 사용량
        payload.put("physicalInputBytes", stats.getPhysicalInputBytes());
        payload.put("physicalInputRows", stats.getPhysicalInputRows());
        payload.put("outputBytes", stats.getOutputBytes());
        payload.put("outputRows", stats.getOutputRows());
        payload.put("peakMemoryBytes", stats.getPeakUserMemoryBytes());

        // 오류 정보
        event.getFailureInfo().ifPresent(failure -> {
            Map<String, Object> errorMap = new LinkedHashMap<>();
            errorMap.put("errorCode", failure.getErrorCode().getName());
            errorMap.put("failureType", failure.getFailureType().orElse(null));
            errorMap.put("failureMessage", failure.getFailureMessage().orElse(null));
            payload.put("failureInfo", errorMap);
        });

        return payload;
    }

    /**
     * 출력 컬럼별 실제 소스 컬럼(Trino 플래너가 해소한 컬럼 lineage).
     *
     * <p>{@code inputs[].columns} 는 "읽은" 컬럼(WHERE/JOIN 에만 쓰인 컬럼 포함)일 뿐 어느 출력
     * 컬럼으로 흘렀는지는 알 수 없다. 별칭({@code a AS x})·표현식까지 반영된 매핑은 여기서만 얻는다.
     * 형식: {@code [{column, sources:[{catalog,schema,table,column}]}]}. 소스가 없는 출력 컬럼(상수 등)은
     * {@code sources} 가 빈 배열이다.</p>
     */
    private static List<Map<String, Object>> buildColumnLineage(List<OutputColumnMetadata> cols) {
        List<Map<String, Object>> lineage = new ArrayList<>();
        for (OutputColumnMetadata col : cols) {
            List<Map<String, Object>> sources = new ArrayList<>();
            for (ColumnDetail src : col.getSourceColumns()) {
                Map<String, Object> srcMap = new LinkedHashMap<>();
                srcMap.put("catalog", src.getCatalog());
                srcMap.put("schema", src.getSchema());
                srcMap.put("table", src.getTable());
                srcMap.put("column", src.getColumnName());
                sources.add(srcMap);
            }
            Map<String, Object> entry = new LinkedHashMap<>();
            entry.put("column", col.getColumnName());
            entry.put("sources", sources);
            lineage.add(entry);
        }
        return lineage;
    }

    @Override
    public void shutdown() {
        sender.shutdown();
        System.out.println(LOG_PREFIX + "EventListener 종료됨.");
    }
}
