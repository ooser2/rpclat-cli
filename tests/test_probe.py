import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from rpclat.probe import Endpoint, ProbeError, RpcClient, parse_endpoints, probe_endpoint
from rpclat.store import connect, freshness, record

LOCAL = "http://127.0.0.1:8545"


def scripted_transport(results):
    calls = []

    def transport(url, payload, timeout):
        calls.append((url, payload["method"], timeout))
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    return transport, calls


class ParseEndpointsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "endpoints.txt"

    def test_named_and_bare_entries(self):
        self.path.write_text(
            "# primary nodes\nlocal http://127.0.0.1:8545\nhttp://127.0.0.1:9545\n",
            encoding="utf-8",
        )
        endpoints = parse_endpoints(self.path)
        self.assertEqual([item.name for item in endpoints], ["local", "endpoint-3"])
        self.assertEqual(endpoints[1].url, "http://127.0.0.1:9545")

    def test_duplicate_names_rejected(self):
        self.path.write_text(f"a {LOCAL}\na http://127.0.0.1:9545\n", encoding="utf-8")
        with self.assertRaises(ProbeError):
            parse_endpoints(self.path)

    def test_bad_scheme_rejected(self):
        self.path.write_text("local ws://127.0.0.1:8546\n", encoding="utf-8")
        with self.assertRaises(ProbeError):
            parse_endpoints(self.path)

    def test_empty_file_rejected(self):
        self.path.write_text("# nothing here\n", encoding="utf-8")
        with self.assertRaises(ProbeError):
            parse_endpoints(self.path)


class ProbeEndpointTest(unittest.TestCase):
    def test_records_latency_and_block(self):
        transport, calls = scripted_transport([{"result": "0x10"}, {"result": "0x12"}])
        client = RpcClient(transport=transport, timeout=2.0)
        report = probe_endpoint(client, Endpoint("local", LOCAL), 2)
        self.assertEqual(report.successes, 2)
        self.assertEqual(report.latest_block(), 0x12)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1], "eth_blockNumber")
        self.assertIsNotNone(report.median_latency_ms())

    def test_rpc_error_marks_sample_failed(self):
        transport, _ = scripted_transport([{"error": {"message": "method not found"}}])
        report = probe_endpoint(RpcClient(transport=transport), Endpoint("local", LOCAL), 1)
        self.assertEqual(report.successes, 0)
        self.assertIn("method not found", report.samples[0].error)
        self.assertIsNone(report.median_latency_ms())
        self.assertIsNone(report.p95_latency_ms())

    def test_transport_failure_is_captured(self):
        transport, _ = scripted_transport([OSError("connection refused"), {"result": "0x2a"}])
        report = probe_endpoint(RpcClient(transport=transport), Endpoint("local", LOCAL), 2)
        self.assertEqual(report.successes, 1)
        self.assertAlmostEqual(report.error_rate, 0.5)
        self.assertIn("connection refused", report.samples[0].error)

    def test_bad_block_quantity_is_an_error(self):
        transport, _ = scripted_transport([{"result": "latest"}])
        report = probe_endpoint(RpcClient(transport=transport), Endpoint("local", LOCAL), 1)
        self.assertEqual(report.successes, 0)
        self.assertIn("bad block quantity", report.samples[0].error)

    def test_empty_report_has_no_statistics(self):
        transport, _ = scripted_transport([OSError("timed out")])
        report = probe_endpoint(RpcClient(transport=transport), Endpoint("local", LOCAL), 1)
        self.assertIsNone(report.median_latency_ms())
        self.assertIsNone(report.p95_latency_ms())
        self.assertIsNone(report.latest_block())
        self.assertAlmostEqual(report.error_rate, 1.0)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.db = Path(self._tmp.name) / "runs" / "probe.sqlite3"

    def test_round_trip_freshness(self):
        transport, _ = scripted_transport([{"result": "0x1"}, {"result": "0x9"}])
        report = probe_endpoint(RpcClient(transport=transport), Endpoint("local", LOCAL), 2)
        connection = connect(self.db)
        self.addCleanup(connection.close)
        self.assertEqual(record(connection, "run-1", report), 2)
        self.assertEqual(freshness(connection, "run-1"), [("local", 0x9)])
        self.assertEqual(freshness(connection, "run-2"), [])


if __name__ == "__main__":
    unittest.main()
