# rpclat-cli

Probe JSON-RPC endpoints for request latency and block height, then keep every
sample in a local SQLite file so freshness drift is easy to see.

List one endpoint per line, optionally prefixed with a name:

```text
local http://127.0.0.1:8545
archive http://127.0.0.1:9545
```

Run five samples per endpoint:

```sh
python -m rpclat.cli endpoints.txt --samples 5
```

The table shows success count, median and p95 latency in milliseconds, and the
highest block seen. Exit code 0 means every sample succeeded, 1 means at least
one endpoint failed, and 2 means the input file could not be used.

Unit tests run with `python -m unittest discover -s tests`.
