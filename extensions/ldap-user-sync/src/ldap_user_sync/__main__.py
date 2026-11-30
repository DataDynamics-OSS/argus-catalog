# SPDX-License-Identifier: Apache-2.0
"""CLI 진입점 — LDAP↔catalog 사용자 동기화를 1회 실행하고 종료한다(cron 배치용).

Usage:
    ldap-user-sync sync --config /etc/ldap-user-sync/config.yml [--dry-run]

흐름: 설정 로드 → LDAP 사용자 fetch → catalog 기존 사용자 조회 → 상태집합 로드 →
diff 계획(plan) → (dry-run 아니면) API 적용 + 상태집합 저장 → 리포트 출력.
종료코드: 0 정상, 1 오류.
"""

from __future__ import annotations

import argparse
import logging
import sys

from ldap_user_sync.config import load_config
from ldap_user_sync.state import load_state, load_sync_deactivated, save_state
from ldap_user_sync import sync as sync_engine


def _setup_logging() -> None:
    """루트 로거를 INFO 레벨·시각 포함 포맷으로 설정한다."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def _print_plan(plan, dry_run: bool) -> None:
    """계획(추가/비활성/재활성/갱신·충돌·가드 보류)을 사람이 읽는 형태로 표준 출력에 찍는다."""
    head = "[DRY-RUN] 적용하지 않을 계획" if dry_run else "동기화 계획"
    print(f"\n=== {head} ===")
    print(f"  추가    : {len(plan.to_add)}명  {[u.username for u in plan.to_add]}")
    print(f"  비활성화: {len(plan.to_deactivate)}명  {[u.username for u in plan.to_deactivate]}")
    print(f"  재활성화: {len(plan.to_reactivate)}명  {[u.username for u in plan.to_reactivate]}")
    print(f"  갱신    : {len(plan.to_update)}명  {[u.username for u, _ in plan.to_update]}")
    if plan.add_skipped_no_email:
        print(f"  추가 불가(이메일 없음): {plan.add_skipped_no_email}")
    if plan.conflicts:
        print("  !! username 충돌 — 아래 사용자는 이번 실행의 모든 변경에서 제외됨(LDAP/catalog 정리 필요):")
        for msg in plan.conflicts:
            print(f"     - {msg}")
    if plan.guard_reason:
        print(f"  !! 비활성화 보류: {plan.guard_reason}")
        print(f"     보류 대상: {[u.username for u in plan.deactivation_blocked]}")
        print("     의도된 변경이면 --allow-mass-deactivation 으로 1회 실행하세요.")


def run_sync(config_path: str, dry_run_override: bool, allow_mass_deactivation: bool = False) -> int:
    """동기화 1회 실행 — 종료코드를 반환한다.

    0 = 정상(변경 없음 포함), 1 = catalog 조회 실패·적용 오류·대량 비활성화 가드 발동.
    dry-run 이면 계획만 출력하고 API 호출·상태파일 저장을 하지 않는다.
    """
    cfg = load_config(config_path)
    dry_run = dry_run_override or cfg.sync.dry_run
    if allow_mass_deactivation:
        cfg.sync.allow_mass_deactivation = True
        logging.warning("--allow-mass-deactivation 지정 — 이번 실행은 대량 비활성화 가드를 끕니다.")
    logging.info("LDAP 사용자 동기화 시작: config=%s dry_run=%s", config_path, dry_run)

    # 1) LDAP 사용자 — ldap3 는 여기서만 import(테스트/계획 단계 의존 최소화)
    from ldap_user_sync.ldap_client import fetch_users
    ldap_duplicates: set[str] = set()
    ldap_users = fetch_users(cfg.ldap, ldap_duplicates)

    # 2) catalog 기존 사용자 + 상태집합
    from ldap_user_sync.catalog_client import CatalogClient, CatalogError
    client = CatalogClient(cfg.catalog)
    try:
        local_users = client.list_local_users()
    except CatalogError as e:
        logging.error("catalog 사용자 조회 실패: %s", e)
        return 1
    managed = load_state(cfg.sync.state_file)
    sync_deactivated = load_sync_deactivated(cfg.sync.state_file)
    logging.debug("동기화 입력: ldap=%d catalog=%d managed=%d sync_deactivated=%s",
                  len(ldap_users), len(local_users), len(managed),
                  len(sync_deactivated) if sync_deactivated is not None else None)

    # 3) 계획
    plan = sync_engine.plan(ldap_users, local_users, managed, cfg.sync, sync_deactivated, ldap_duplicates)
    _print_plan(plan, dry_run)
    if plan.guard_reason:
        logging.error("대량 비활성화 가드 발동: %s", plan.guard_reason)

    if dry_run:
        print("\n[DRY-RUN] 변경/상태저장을 수행하지 않았습니다.\n")
        return 1 if plan.guard_reason else 0

    if plan.is_empty():
        print("\n변경 사항 없음.\n")
        save_state(cfg.sync.state_file, plan.next_state,
                   sync_engine.next_sync_deactivated(sync_deactivated, managed, local_users, None))
        # 가드 발동은 성공이 아니다 — cron 감시가 알아채도록 비정상 종료코드.
        return 1 if plan.guard_reason else 0

    # 4) 적용 + 상태저장
    report = sync_engine.execute(client, plan, cfg.sync)
    save_state(cfg.sync.state_file, plan.next_state,
               sync_engine.next_sync_deactivated(sync_deactivated, managed, local_users, report))
    print(
        f"\n=== 결과 === 추가 {report['added']} · 건너뜀(생년월일 없음) {report.get('skipped', 0)} · "
        f"비활성화 {report['deactivated']} · 재활성화 {report['reactivated']} · "
        f"갱신 {report['updated']} · 오류 {report['errors']}\n"
    )
    return 1 if (report["errors"] or plan.guard_reason) else 0


def main() -> None:
    """CLI 진입점 — ``sync`` 하위 명령만 지원하며, 명령이 없으면 도움말 출력 후 종료코드 2."""
    parser = argparse.ArgumentParser(prog="ldap-user-sync", description="LDAP↔Argus Catalog 사용자 동기화")
    sub = parser.add_subparsers(dest="command")
    p_sync = sub.add_parser("sync", help="동기화 1회 실행 후 종료(배치)")
    p_sync.add_argument("--config", required=True, help="설정 YAML 경로")
    p_sync.add_argument("--dry-run", action="store_true", help="계획만 출력(변경/상태저장 없음)")
    p_sync.add_argument("--allow-mass-deactivation", action="store_true",
                        help="대량 비활성화 가드를 이번 실행에 한해 끈다(대규모 퇴사 등 의도된 경우)")

    args = parser.parse_args()
    _setup_logging()

    if args.command == "sync":
        try:
            sys.exit(run_sync(args.config, args.dry_run, args.allow_mass_deactivation))
        except Exception as e:
            logging.exception("동기화 실패: %s", e)
            sys.exit(1)
    else:
        parser.print_help()
        sys.exit(2)


if __name__ == "__main__":
    main()
