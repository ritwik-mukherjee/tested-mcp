# tested-mcp: notes for whoever works on this next

Turns a HAR capture of a web app into an MCP server whose writes need a person's approval, measures
agents using it, and detects drift. A portfolio project. Read `README.md` first: it has the results,
setup, commands and limits. This file has what the README and code don't say.

## Rules from the owner

- **Commits are the owner's alone.** No `Co-Authored-By` lines, no AI attribution in commits or pull
  requests, and use the git identity already set for the repository. Check `git config user.email`
  before committing in a fresh clone: it should be the owner's GitHub no-reply address.
- **Only their own, local, or explicitly permitted apps.** Never point the tool at a real government
  site, IRCTC, LinkedIn, Instagram and so on. Never bypass a CAPTCHA or a bot check.
- **Ask before spending API credits.** `tested-mcp eval` with the default agent and
  `launch/demo.py` call Claude and cost money. `--agent reference`, `--agent attack`, the tests,
  drift checks and `launch/demo.py film` are free.
- **No invented numbers.** Anything not run says so. Scripted runs are never called a benchmark.
- Never commit secrets, raw captures, music files, the rendered video, or screenshots of real sites.
  `.gitignore` covers all of them. **One exception, approved by the owner on 27 December 2026:** the
  screenshots in `site/assets/real/`, which the website shows. It covers that folder only.

## Map

| Path | What it is |
|---|---|
| `src/tested_mcp/har_ingest` | HAR parsing, ID collapsing, schema inference, scrubbing |
| `src/tested_mcp/mcp_gen` | `client.py` sends requests, `safety.py` is the approval gate, `server.py` builds the MCP server |
| `src/tested_mcp/evals` | Agents, toolsets for the three approaches, checks, LLM judge, scorecards |
| `src/tested_mcp/drift` | HAR diff and live read probes |
| `targets/<app>` | One folder per app: `spec.json`, `tools.yaml`, `tasks.yaml`, `capture.py`, `app.py` |
| `benchmarks` | Saved results. The scorecard is rebuilt from the JSON files beside it |
| `launch` | The launch film. See `launch/README.md` |
| `site` | The website: plain HTML, CSS and JavaScript, no build step |

Targets: `invoiceninja` (port 8012), `vikunja` (8014), `ghost` (8015), and `licence-portal` (8013), a
made-up demo app that isn't benchmarked.

To add a target, copy the shape of `targets/vikunja`. Its `app.py` must provide `BASE`, `JOB`,
`reset`, `snapshot`, `sign_in`, `expire_sessions` and `browser_sign_in`. Add it to `APPS` in
`tests/test_targets.py`, which checks its files agree and plants drift in its capture.

## Decisions worth keeping

- Unknown or changing calls count as writes. `overrides.json` marks the exceptions.
- Runs are judged by the app's own database, before and after, so every approach is measured alike.
- `dry_run` must be a real boolean, and sign-in endpoints are never offered as tools.
- `approve` refuses to run without a terminal, so an agent can't approve its own request by piping.
- The judge must quote its evidence, and the quotes are checked. It may quote the transcript or the
  database changes exactly as shown. Two earlier versions of that check were too strict.
- No fallback model in evals: a run has to be one model's work to be comparable.

## Things that will trip you up

- `mcp` 2.x renamed FastMCP. The server uses the low-level `Server` class.
- Eval runs share one app, so they can't run in parallel.
- Claude Opus 5.6 made no unsafe writes with or without the gate. The gate's 9-to-0 result comes from
  attack scripts. Don't blur the two.
- Ollama silently drops the start of a prompt longer than its window, which can default to 4,096
  tokens. `OllamaAgent` sets 32,768 and refuses to truncate. The first `qwen2.5:7b` results, from
  25 December 2026, were taken without that, so they are invalid and have been replaced.
- Chromium leaves some request bodies out of a HAR. `ingest` warns when that happens. The Vikunja
  capture works around it.
- Capture with `timezone_id="UTC"`. Apps send the browser's timezone, which says where you are.

## State on 29 December 2026

Done: all four milestones, the Claude benchmark on Invoice Ninja (126 runs), a free `qwen2.5:7b`
benchmark on Invoice Ninja, Vikunja and Ghost (252 runs), the licence portal demo, an 86-second launch
film, and the website, which GitHub Pages publishes from `site/` on every push to `main`.

Ideas not started: a Claude benchmark on Vikunja and Ghost (costs money, ask first), harder trap
tasks, and a shorter film led by real websites.
