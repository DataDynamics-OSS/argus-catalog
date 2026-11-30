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

import com.starrocks.plugin.AuditEvent;
import com.starrocks.plugin.AuditPlugin;
import com.starrocks.plugin.Plugin;
import com.starrocks.plugin.PluginContext;
import com.starrocks.plugin.PluginException;
import com.starrocks.plugin.PluginInfo;

import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.Properties;

/**
 * AFTER_QUERY 이벤트를 캡처해 Argus Catalog 수집 엔드포인트로 HTTP POST 하는 StarRocks 감사 플러그인.
 *
 * <h3>plugin.properties</h3>
 * <pre>
 * name=argus-query-audit
 * type=AUDIT
 * version=0.5.0
 * classname=io.datadynamics.argus.catalog.collector.starrocks.QueryAuditPlugin
 * </pre>
 *
 * <h3>plugin.conf</h3>
 * <pre>
 * target_url=http://query-service:4620/collector/starrocks/query
 * platform_id=starrocks-019538a3e7c84f2b1
 * </pre>
 *
 * <h3>설치</h3>
 * <pre>
 * INSTALL PLUGIN FROM "/path/to/argus-query-audit.zip";
 * SHOW PLUGINS;
 * </pre>
 */
public class QueryAuditPlugin extends Plugin implements AuditPlugin {

    private static final String LOG_PREFIX = "[ArgusAuditPlugin] ";

    private QuerySender sender;

    @Override
    public void init(PluginInfo info, PluginContext ctx) throws PluginException {
        super.init(info, ctx);

        // plugin.conf 에서 설정 로드
        Properties conf = loadPluginConf(ctx);
        // Properties.load 는 값 끝 공백을 보존한다 — URL 끝 공백 하나로 모든 전송이 URI 오류로 실패하므로 trim.
        String targetUrl = conf.getProperty("target_url", "").trim();
        String platformId = conf.getProperty("platform_id", "").trim();

        if (targetUrl.isEmpty()) {
            throw new PluginException("plugin.conf: required property 'target_url' is missing");
        }
        try {
            java.net.URI uri = java.net.URI.create(targetUrl);
            if (uri.getScheme() == null || uri.getHost() == null) {
                throw new IllegalArgumentException("missing scheme/host");
            }
        } catch (IllegalArgumentException e) {
            throw new PluginException("plugin.conf: 'target_url' is not a valid URL: " + targetUrl
                    + " (" + e.getMessage() + ")");
        }

        String authToken = conf.getProperty("auth_token", "").trim();
        sender = new QuerySender(targetUrl, platformId, authToken);
        System.out.println(LOG_PREFIX + "Plugin initialized.");
        System.out.println(LOG_PREFIX + "  Target URL  : " + targetUrl);
        System.out.println(LOG_PREFIX + "  Platform ID : " + platformId);
    }

    @Override
    public boolean eventFilter(AuditEvent.EventType type) {
        // 완료된 쿼리 이벤트만 캡처
        return type == AuditEvent.EventType.AFTER_QUERY;
    }

    @Override
    public void exec(AuditEvent event) {
        // 이 메서드는 AuditEventProcessor 에서 호출됨 — 논블로킹이어야 함
        try {
            sender.send(event);
        } catch (Exception e) {
            System.err.println(LOG_PREFIX + "Failed to send audit event: " + e.getMessage());
        }
    }

    @Override
    public void close() throws IOException {
        if (sender != null) {
            sender.shutdown();
        }
        System.out.println(LOG_PREFIX + "Plugin closed.");
    }

    /**
     * 플러그인 설치 디렉터리에서 plugin.conf 를 로드한다.
     */
    private Properties loadPluginConf(PluginContext ctx) throws PluginException {
        Properties props = new Properties();
        String pluginDir = ctx == null ? null : ctx.getPluginPath();
        if (pluginDir == null || pluginDir.isEmpty()) {
            throw new PluginException("Cannot read plugin.conf: plugin install path is unknown");
        }
        try {
            // 플러그인 설치 경로(PluginContext#getPluginPath): <fe>/plugins/<plugin-name>/plugin.conf
            Path confPath = Paths.get(pluginDir).resolve("plugin.conf");
            if (Files.exists(confPath)) {
                try (InputStream is = Files.newInputStream(confPath)) {
                    props.load(is);
                }
            } else {
                System.out.println(LOG_PREFIX + "plugin.conf not found: " + confPath
                        + ", using defaults.");
            }
        } catch (IOException e) {
            throw new PluginException("Failed to load plugin.conf: " + e.getMessage());
        }
        return props;
    }
}
