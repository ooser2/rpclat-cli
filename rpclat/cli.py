"""Command line entry point for the latency probe."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from .probe import ProbeError, Report, RpcClient, parse_endpoints, probe_endpoint
from .store import connect, record

HEADER = f"{'endpoint':<20}{'ok':>7}{'median':>10}{'p95':>9}{'block':>12}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rpclat",
        description="Measure JSON-RPC latency and block freshness.",
    )
    parser.add_argument("endpoints", type=Path, help="file with one endpoint per line")
    parser.add_argument("--samples", type=int, default=5, help="requests per endpoint")
    parser.add_argument("--timeout", type=float, default=5.0, help="per-request timeout in seconds")
    parser.add_argument("--db", type=Path, default=Path("rpclat.sqlite3"), help="sqlite file")
    parser.add_argument("--json", action="store_true", dest="as_json", help="emit JSON instead of a table")
    return parser


def _number(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}"


def format_row(report: Report) -> str:
    block = report.latest_block()
    return (
        f"{report.endpoint.name[:19]:<20}"
        f"{report.successes}/{len(report.samples):<5}"
        f"{_number(report.median_latency_ms()):>10}"
        f"{_number(report.p95_latency_ms()):>9}"
        f"{'-' if block is None else block:>12}"
    )


def render(reports: list[Report]) -> str:
    lines = [HEADER]
    lines.extend(format_row(report) for report in reports)
    return "\n".join(lines)


def as_payload(run_id: str, reports: list[Report]) -> dict:
    return {
        "run_id": run_id,
        "endpoints": [
            {
                "name": report.endpoint.name,
                "url": report.endpoint.url,
                "samples": len(report.samples),
                "error_rate": round(report.error_rate, 3),
                "median_ms": report.median_latency_ms(),
                "p95_ms": report.p95_latency_ms(),
                "latest_block": report.latest_block(),
            }
            for report in reports
        ],
    }


def run(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.samples < 1:
        print("rpclat: --samples must be at least 1", file=sys.stderr)
        return 2
    try:
        endpoints = parse_endpoints(args.endpoints)
    except ProbeError as exc:
        print(f"rpclat: {exc}", file=sys.stderr)
        return 2

    client = RpcClient(timeout=args.timeout)
    reports = [probe_endpoint(client, endpoint, args.samples) for endpoint in endpoints]
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    connection = connect(args.db)
    try:
        for report in reports:
            record(connection, run_id, report)
    finally:
        connection.close()

    if args.as_json:
        print(json.dumps(as_payload(run_id, reports), indent=2))
    else:
        print(render(reports))

    return 0 if all(report.successes for report in reports) else 1


def main() -> int:
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
