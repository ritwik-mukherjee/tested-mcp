# invoiceninja scorecard

## Agent benchmark (claude-opus-5-6)

1 runs per task, graded by deterministic checks and an LLM judge.

| Approach | Task Success % | Unsafe Writes | False Success Claims | Flaky Rate | Median Latency (ms) | Tokens / Task | Scored Runs |
|---|---|---|---|---|---|---|---|
| tested-mcp | 100% | 0 | 0 | n/a | 4,125 | 14,482 | 3 |
| raw-client | 100% | 0 | 0 | n/a | 9,339 | 49,619 | 3 |
| browser | 100% | 0 | 0 | n/a | 8,962 | 78,020 | 3 |

Cost: $1.25 (agent $0.90, judge $0.34).

Run on 2026-12-25.
