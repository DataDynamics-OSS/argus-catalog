# SPDX-License-Identifier: Apache-2.0
"""데이터 소스별 수집 작업 — 요청에 접속 정보·범위를 담아 백그라운드로 실행(design/datasource-sync-scope-design.md §5.2).

설정 파일의 유형별 전역 연결(``/sync/{type}/connection``)과 달리 metadata-sync 는 데이터 소스를 등록해 두지 않는다.
카탈로그 백엔드가 접속 정보·범위·예약·이력의 정본이고, 여기서는 받은 작업을 큐에 넣어 실행하고 진행을 보고한다.
"""
