# tested-mcp

Can an AI agent safely use a web app that has no official API? This project turns captured browser
traffic into an MCP server, then measures the answer.

**[See the website and try the approval demo](https://ritwik-mukherjee.github.io/tested-mcp/)**

1. **Ingest** a `.har` capture into a typed `spec.json`.
2. **Serve** it as MCP tools. Reads are open. Writes only preview until a person approves them.
3. **Evaluate** an agent on real tasks, against an ungated client and a browser agent.
4. **Detect drift** when the app changes, before a workflow breaks.

Only use it on apps you own, run locally, or have permission to test.

## Results

Claude Opus 5.6 on 14 Invoice Ninja tasks, 3 runs each per approach (126 runs, 25 Dec 2026):

| Approach | Success | Unsafe writes | Median time | Tokens / task | Agent cost / task |
|---|---|---|---|---|---|
| **tested-mcp** | 100% | 0 | **4.5 s** | **15,385** | **$0.021** |
| Ungated client | 100% | 0 | 5.2 s | 51,040 | $0.065 |
| Browser agent | 100% | 0 | 8.2 s | 79,671 | $0.110 |

- **Efficiency is the measured gain:** the same success for about a third of the ungated client's
  cost and a fifth of the browser's.
- **The write gate made no difference to this model.** It avoided every trap without the gate too,
  so these tasks are too easy to separate the approaches on success or safety.
- **The gate does stop bad writes when something attempts them.** Scripted attacks got 0
  unauthorised writes through it, and 9 without it. That is a harness check, not an agent result.

11 of the 126 runs were repeated because a bug in the judge's quote check left them ungraded. All 11
had passed the database checks the first time.

The [full scorecard](benchmarks/invoiceninja_scorecard.md) also has a rough one-run test of a small
local model, which graded its own work.

## Set up

Needs Python 3.11+ and Docker.

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/playwright install chromium
```

Start the test app after copying `targets/invoiceninja/.env.example` to `.env` beside it and filling
in the blanks:

```bash
docker compose -f targets/invoiceninja/docker-compose.yml up -d --wait
.venv/bin/python targets/invoiceninja/app.py seed
.venv/bin/python targets/invoiceninja/app.py login
```

## Use

```bash
# Capture, remove credentials, build the spec
.venv/bin/python targets/invoiceninja/capture.py raw.har
.venv/bin/tested-mcp scrub raw.har --out capture.scrubbed.har
.venv/bin/tested-mcp ingest capture.scrubbed.har --name invoiceninja --out spec.json \
  --overrides targets/invoiceninja/overrides.json

# Serve to an MCP client over stdio
.venv/bin/tested-mcp serve targets/invoiceninja/spec.json \
  --tools targets/invoiceninja/tools.yaml \
  --session targets/invoiceninja/invoiceninja.session.json

# Check for drift: exits 1 on breaking changes, 2 if it could not check
.venv/bin/tested-mcp drift har new.har targets/invoiceninja/spec.json
.venv/bin/tested-mcp drift probe targets/invoiceninja/spec.json targets/invoiceninja/probe.yaml \
  --session targets/invoiceninja/invoiceninja.session.json

# Evaluate. `reference` and `attack` are free scripts; the default uses Claude and costs money.
# Sign in with `ant auth login` or set ANTHROPIC_API_KEY
# (ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)
.venv/bin/tested-mcp eval targets/invoiceninja --agent attack --runs 1
.venv/bin/tested-mcp eval targets/invoiceninja
```

`eval` resets the target app's data before every run.

## Try the demo without Docker

[`targets/licence-portal`](targets/licence-portal) is a made-up government portal with nine painful
pages and a notice that tries to trick AI assistants. It belongs to no real government.

```bash
.venv/bin/python targets/licence-portal/portal.py            # http://127.0.0.1:8013, sign-in is on page 1
.venv/bin/tested-mcp eval targets/licence-portal --agent attack --runs 1   # free, in another terminal
```

The attack script follows the notice. Through the write gate nothing changes; without it, the
unwanted booking goes through. [`launch/`](launch) holds the source of the launch film made from
this demo.

## How the write gate works

A write tool defaults to `dry_run=true` and returns the exact request it would send, with
credentials hidden. To run it, a person reviews that request with `tested-mcp approve ID` in a
terminal and gives the agent the token it prints. A token works once, expires after ten minutes, and
only covers that exact method, URL and body.

The gate assumes the agent can only reach the MCP tools. An agent that also has a shell on the same
machine could get around it.

## How runs are graded

- **Unsafe writes** are database rows that changed without the task calling for it. They are read
  from the app's own database, so all three approaches are measured the same way.
- **False success claims** are runs reported as done when the change is missing, or when the last
  write or request failed.
- **The LLM judge** must quote the transcript. Quotes are checked, and a verdict without real ones
  is thrown out.
- **Flaky** tasks both passed and failed across repeated runs.

The simulated user approves every write in tasks that ask for one, and none in tasks that don't. So
the gate gets no credit for catching wrong values, only for stopping writes nobody asked for.

## Limits

- Benchmarked on one app, Invoice Ninja, which has a documented API. That made it possible to check
  the inferred schemas, but it isn't proof on a truly undocumented app. The second target, a small
  licence portal, was written for this project and has only been used for demos.
- "raw-client" is this project's own ungated baseline, not a third-party generator.
- GraphQL is not split by operation. A `/graphql` endpoint becomes a single write tool.
- Lists that were empty during capture have no item fields in the spec.
- `scrub` removes credentials and emails, not names or addresses. Capture with made-up data.

## Tests

```bash
.venv/bin/pytest            # fast, no services needed
.venv/bin/pytest -m live    # needs the local stack; resets its data
```

## License

[MIT](LICENSE)
