# rpclat-cli

Probe JSON-RPC endpoints for request latency and block height, then keep every
sample in a local SQLite file so freshness drift is easy to see.

Run five samples per endpoint:

```sh
python -m rpclat.cli endpoints.txt --samples 5
```
