# SPDX-License-Identifier: Apache-2.0
"""java-source-analyzer CLI 진입점.

명령:
    analyze   Java 소스를 스캔해 TSV/JSON 보고서를 만든다(-o 없으면 stdout).
    show      TSV 보고서를 표 형태로 터미널에 출력한다.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from java_source_analyzer.output.json_writer import write_json
from java_source_analyzer.output.table_display import display_table
from java_source_analyzer.output.tsv_writer import write_tsv
from java_source_analyzer.scanner import JavaSourceScanner


def main(argv: list[str] | None = None) -> int:
    """CLI 진입점. 종료 코드(0=성공, 1=명령 없음·디렉터리 없음)를 반환한다."""
    parser = argparse.ArgumentParser(
        prog="java-source-analyzer",
        description="Analyze Java source code for ORM/DB table mappings",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="Enable verbose logging",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # --- analyze ---
    p_analyze = subparsers.add_parser(
        "analyze",
        help="Scan Java source code and generate a TSV report",
    )
    p_analyze.add_argument(
        "source_directory", help="Path to Java project source directory",
    )
    p_analyze.add_argument(
        "--project-name", "-p", required=True, help="Project name for output records",
    )
    p_analyze.add_argument(
        "--output", "-o", help=("Output file path (default: stdout). "
              "With --format both, .tsv/.json extensions are appended automatically"),
    )
    p_analyze.add_argument(
        "--format", "-f", choices=["tsv", "json", "both"], default="tsv",
        help="Output format (default: tsv)",
    )

    # --- show ---
    p_show = subparsers.add_parser(
        "show",
        help="Display a TSV report as a formatted table",
    )
    p_show.add_argument("tsv_file", help="Path to the TSV file to display")

    args = parser.parse_args(argv)

    # Configure logging
    log_level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=log_level, format="%(levelname)s: %(message)s", stream=sys.stderr,
    )

    if args.command is None:
        parser.print_help()
        return 1

    if args.command == "analyze":
        return _cmd_analyze(args)
    elif args.command == "show":
        return _cmd_show(args)

    return 0


def _cmd_analyze(args: argparse.Namespace) -> int:
    """analyze 명령 실행 — 스캔 후 형식(tsv/json/both)별로 파일 또는 stdout 에 쓴다."""
    source_dir = Path(args.source_directory)
    if not source_dir.is_dir():
        print(f"ERROR: Directory not found: {args.source_directory}", file=sys.stderr)
        return 1

    scanner = JavaSourceScanner(args.project_name, source_dir)
    mappings = scanner.scan()

    if not mappings:
        print("No table mappings found.", file=sys.stderr)
        return 0

    fmt = args.format
    output_path = args.output

    if fmt in ("tsv", "both"):
        tsv_path = _resolve_path(output_path, ".tsv", fmt == "both")
        content = write_tsv(mappings, tsv_path)
        if tsv_path is None:
            print(content, end="")
        else:
            print(f"TSV written to: {tsv_path}", file=sys.stderr)

    if fmt in ("json", "both"):
        json_path = _resolve_path(output_path, ".json", fmt == "both")
        content = write_json(mappings, json_path)
        if json_path is None:
            print(content, end="")
        else:
            print(f"JSON written to: {json_path}", file=sys.stderr)

    return 0


def _cmd_show(args: argparse.Namespace) -> int:
    """show 명령 실행."""
    display_table(args.tsv_file)
    return 0


def _resolve_path(
    base: str | None, extension: str, force_extension: bool,
) -> str | None:
    """출력 경로 결정. ``force_extension``(both 형식)일 때만 확장자를 붙이고, base 가 None 이면 None(stdout)."""
    if base is None:
        return None
    if force_extension:
        return f"{base}{extension}" if not base.endswith(extension) else base
    return base


if __name__ == "__main__":
    sys.exit(main())
