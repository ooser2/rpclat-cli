"""Endpoint parsing and JSON-RPC sampling."""

from __future__ import annotations

import json
import statistics
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

BLOCK_NUMBER_METHOD = "eth_blockNumber"

Transport = Callable[[str, dict, float], dict]


class ProbeError(RuntimeError):
    """Raised when endpoint input is malformed or a payload is unusable."""


@dataclass(frozen=True)
class Endpoint:
    name: str
    url: str


@dataclass
class Sample:
    latency_ms: float
    ok: bool
    block: int | None = None
    error: str | None = None


@dataclass
class Report:
    endpoint: Endpoint
    samples: list[Sample] = field(default_factory=list)

    @property
    def successes(self) -> int:
        return sum(1 for sample in self.samples if sample.ok)

    @property
    def error_rate(self) -> float:
        if not self.samples:
            return 0.0
        return 1.0 - self.successes / len(self.samples)

    def latencies(self) -> list[float]:
        return [sample.latency_ms for sample in self.samples if sample.ok]

    def median_latency_ms(self) -> float | None:
        values = self.latencies()
        return statistics.median(values) if values else None

    def p95_latency_ms(self) -> float | None:
        values = sorted(self.latencies())
        if not values:
            return None
        index = min(len(values) - 1, int(round(0.95 * (len(values) - 1))))
        return values[index]

    def latest_block(self) -> int | None:
        blocks = [sample.block for sample in self.samples if sample.block is not None]
        return max(blocks) if blocks else None


def parse_endpoints(path: Path) -> list[Endpoint]:
    """Read one endpoint per line, optionally prefixed with a name."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ProbeError(f"cannot read {path}: {exc}") from exc
    endpoints: list[Endpoint] = []
    seen: set[str] = set()
    for number, line in enumerate(raw.splitlines(), start=1):
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        parts = entry.split()
        if len(parts) == 1:
            name, url = f"endpoint-{number}", parts[0]
        elif len(parts) == 2:
            name, url = parts
        else:
            raise ProbeError(f"line {number}: expected 'name url' or 'url'")
        if not url.startswith(("http://", "https://")):
            raise ProbeError(f"line {number}: unsupported scheme in {url!r}")
        if name in seen:
            raise ProbeError(f"line {number}: duplicate name {name!r}")
        seen.add(name)
        endpoints.append(Endpoint(name=name, url=url))
    if not endpoints:
        raise ProbeError(f"no endpoints found in {path}")
    return endpoints


def http_transport(url: str, payload: dict, timeout: float) -> dict:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def decode_block(value: object) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value, 16)
        except ValueError as exc:
            raise ProbeError(f"bad block quantity {value!r}") from exc
    raise ProbeError(f"unexpected block quantity {value!r}")


class RpcClient:
    """Thin JSON-RPC caller with an injectable transport for tests."""

    def __init__(self, transport: Transport = http_transport, timeout: float = 5.0) -> None:
        self._transport = transport
        self._timeout = timeout

    def call(self, url: str, method: str, params: Sequence[object] | None = None) -> object:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
            "params": list(params or []),
        }
        response = self._transport(url, payload, self._timeout)
        if not isinstance(response, dict):
            raise ProbeError("response is not a JSON object")
        error = response.get("error")
        if error:
            message = error.get("message") if isinstance(error, dict) else str(error)
            raise ProbeError(str(message or "rpc error"))
        if "result" not in response:
            raise ProbeError("response missing result")
        return response["result"]


def probe_endpoint(client: RpcClient, endpoint: Endpoint, samples: int) -> Report:
    """Take `samples` block-number readings and keep timing for each one."""
    report = Report(endpoint=endpoint)
    for _ in range(max(0, samples)):
        started = time.perf_counter()
        try:
            block = decode_block(client.call(endpoint.url, BLOCK_NUMBER_METHOD))
        except (ProbeError, OSError, ValueError) as exc:
            elapsed = (time.perf_counter() - started) * 1000.0
            report.samples.append(Sample(latency_ms=elapsed, ok=False, error=str(exc)))
        else:
            elapsed = (time.perf_counter() - started) * 1000.0
            report.samples.append(Sample(latency_ms=elapsed, ok=True, block=block))
    return report
