# SPDX-License-Identifier: Apache-2.0
"""데이터셋 이용 신청 · 결재 · 이용 권한(TODO-083, design/dataset-access-request-design.md).

- models      : 이용 신청 · 결재 단계 · 이용 권한 대장 테이블
- approvers   : 결재선 자동 결정(민감도 · 개인정보 · 접근 수준 → 단계, 소유자 · 스튜어드 · 보안 담당 → 후보)
- service     : 신청 · 조회 · 인박스 · 결정 · 취소, 승인 시 권한 행 만들기
- workflow    : Temporal ``AccessRequestWorkflow`` (변경 관리와 같은 워커 · 태스크 큐)
- activities  : 워크플로우의 DB 작업
- router      : ``/api/v1/access/*``
"""
