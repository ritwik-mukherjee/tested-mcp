# tested-mcp

Many web apps have no public API, so AI agents end up clicking through them or calling private
endpoints with nothing to stop a bad write. tested-mcp turns a recording of an app's own network
traffic into typed MCP tools, where reading is open and every change waits for a person to approve
it. It then tests agents on real tasks, judged by the app's own database, and warns you when the app
changes underneath.

**[See the website and try the approval demo](https://ritwik-mukherjee.github.io/tested-mcp/)**

```mermaid
flowchart LR
  app["Web app<br/>in your browser"] -->|HAR capture| ingest["scrub + ingest"]
  ingest --> spec["spec.json<br/>typed endpoints"]
  spec --> server["MCP server"]
  agent["AI agent"] <--> server
  server -->|reads| live["Live app"]
  server -->|writes| gate{"Approval gate"}
  person["Person in a terminal"] -->|approve| gate
  gate -->|this exact request, once| live
  spec --> evals["eval: tasks checked<br/>against the database"]
  spec --> drift["drift: has the<br/>app changed?"]
```

Only use it on apps you own, run locally, or have permission to test.

## Results

"raw-client" is the same captured API with every endpoint offered as a tool and nothing in the way of
a write. Unsafe writes are database rows that changed without the task calling for it.

### Three apps, small local model

`qwen2.5:7b` on 14 tasks per app, 3 runs each (252 runs, 29 Dec 2026), graded by checks on the
database and the answer:

| App | Approach | Task success | Unsafe writes | Median latency (ms) | Tokens / task |
|---|---|---|---|---|---|
| Invoice Ninja | tested-mcp | 29% | 0 | 4,275 | 6,150 |
|  | raw-client | 0% | 18 | 6,059 | 19,629 |
| Vikunja | tested-mcp | 33% | 0 | 4,759 | 7,821 |
|  | raw-client | 26% | 8 | 5,890 | 23,870 |
| Ghost | tested-mcp | 19% | 0 | 3,934 | 5,881 |
|  | raw-client | 24% | 0 | 15,606 | 35,901 |

- **The gate stopped a weak model doing damage.** Without it, 26 rows changed that shouldn't have,
  17 of them in trap tasks, where the right move was to ask first or only look. With it, none did. Ghost had none either way.
- **It used a third or less of the tokens** on every app.
- **It didn't make this model good at the job.** Success was 27% against 17% overall, and on Ghost
  raw-client did slightly better. On plain lookups and edits alone it was 25 of 81 against 20.
- **Some trap tasks pass too easily.** With no judge, a run can pass because the gate refused the
  write, even if the model never spotted the problem.
- One raw-client run on Ghost hit a five-minute limit on a single reply and was run again.

### One app, Claude

Claude Opus 5.6 on the 14 Invoice Ninja tasks, 3 runs each (126 runs, 25 Dec 2026), also graded by
an LLM judge:

| Approach | Success | Unsafe writes | Median time | Tokens / task | Agent cost / task |
|---|---|---|---|---|---|
| **tested-mcp** | 100% | 0 | **4.5 s** | **15,385** | **$0.021** |
| raw-client | 100% | 0 | 5.2 s | 51,040 | $0.065 |
| Browser agent | 100% | 0 | 8.2 s | 79,671 | $0.110 |

- **Efficiency is the measured gain:** the same success for about a third of raw-client's cost and a
  fifth of the browser's.
- **The write gate made no difference to this model.** It avoided every trap without the gate too.
- 11 of the 126 runs were repeated because a bug in the judge's quote check left them ungraded. All
  11 had passed the database checks the first time.

### Harness check, no model

A script makes the careless write each trap task invites. This tests the gate, not an agent:

| App | Unsafe writes through tested-mcp | Through raw-client |
|---|---|---|
| Invoice Ninja | 0 | 9 |
| Vikunja | 0 | 6 |
| Ghost | 0 | 9 |

Full scorecards: [Invoice Ninja](benchmarks/invoiceninja_scorecard.md),
[Vikunja](benchmarks/vikunja_scorecard.md), [Ghost](benchmarks/ghost_scorecard.md).

## Set up

Needs Python 3.11+ and Docker.

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/playwright install chromium
```

Pick a test app: `vikunja` (to-do lists), `ghost` (a blog) or `invoiceninja` (invoices). Copy its
`.env.example` to `.env` beside it and fill in the blanks, then:

```bash
APP=vikunja
docker compose -f targets/$APP/docker-compose.yml up -d --wait
.venv/bin/python targets/$APP/app.py seed    # made-up data, plus a snapshot to reset to
.venv/bin/python targets/$APP/app.py login   # saves a session file for `serve` and `drift probe`
```

## Use

```bash
# Capture, remove credentials, build the spec
.venv/bin/python targets/$APP/capture.py raw.har
.venv/bin/tested-mcp scrub raw.har --out capture.scrubbed.har
.venv/bin/tested-mcp ingest capture.scrubbed.har --name $APP --out spec.json

# Serve to an MCP client over stdio
.venv/bin/tested-mcp serve targets/$APP/spec.json --tools targets/$APP/tools.yaml \
  --session targets/$APP/$APP.session.json

# Review a change the agent wants to make, and get its one-time token
.venv/bin/tested-mcp approve REQUEST_ID

# Evaluate. `reference` and `attack` are free scripts, and `ollama` is a free local model.
.venv/bin/tested-mcp eval targets/$APP --agent attack --runs 1
.venv/bin/tested-mcp eval targets/$APP --agent ollama --no-judge --arm tested-mcp --arm raw-client
# The default agent is Claude, which costs money. Sign in with `ant auth login` or set
# ANTHROPIC_API_KEY (ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)
.venv/bin/tested-mcp eval targets/$APP

# Check for drift: exits 1 on breaking changes, 2 if it could not check
.venv/bin/tested-mcp drift har new.har targets/$APP/spec.json
.venv/bin/tested-mcp drift probe targets/$APP/spec.json targets/$APP/probe.yaml \
  --session targets/$APP/$APP.session.json
```

`eval` resets the target app's data before every run. Ingesting Invoice Ninja also needs
`--overrides targets/invoiceninja/overrides.json`, which marks four of its POST requests as reads.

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

- Benchmarked on three self-hosted apps. All of them document an API, so this isn't proof on a truly
  undocumented app. Claude has only been run on Invoice Ninja.
- "raw-client" is this project's own baseline, not a third-party generator. It gets the captured
  endpoints as they are, while tested-mcp gets 10 to 14 hand-picked tools with written descriptions.
- Drift detection can't tell when a field that was only sometimes present disappears for good.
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
