# ActionGuard — the execution firewall for AI agents

AI agents now run shell commands, query databases, send email and move money. ActionGuard sits
between the agent and its tools. Before any tool runs, the agent asks the gateway, and the gateway
**allows** it, **denies** it, or **holds it for a human**, based on a declarative policy and a risk
score. Every decision goes into a tamper-evident (HMAC-authenticated, hash-chained) audit log.

```
 AI agent ──tool call──▶ ActionGuard SDK ──▶ Gateway ──▶ Policy engine ─┬─ allow  → tool runs
 (any LLM)               (enforcement point)  (HTTP API)  + risk scoring ├─ review → human approves / rejects
                                                                         └─ deny   → tool never runs
                                              │
                                              ├─▶ Audit ledger (HMAC-authenticated hash chain, SQLite)
                                              └─▶ Live dashboard (SSE): feed, approvals, kill switch
```

![Dashboard](docs/images/dashboard.png)

What it does:

- **Policy check before every protected call**: JSON rules (allow, review, deny, flag) over the tool name and
  arguments, an additive risk score, a kill switch and a per-agent rate limit. The SDK fails closed.
- **Human review** with a deadline; an unanswered request is denied. Agents cannot approve their own requests.
- **Gateway-owned execution** for `transfer_funds` and `read_workspace`: the gateway runs the approved snapshot
  with its own credential, once per idempotency key, and records `succeeded`, `failed` or `uncertain`.
- **Authenticated audit**: HMAC-SHA256 records under a key outside the database, MAC'd checkpoints to keep off
  the host, and verification that reconciles the action table with the ledger.
- **Live dashboard** that resumes its event stream by event id after a disconnect and keeps at most 500 rows.
- **Isolated reference deployment** (Docker Compose) in which the agent can reach the payment service and the
  gateway's files only through the gateway; 15 checks run inside the agent container.

On a labelled benchmark of 151 tool calls the default policy intercepted all 108 attacks and denied no benign
call, sending 46.4% of calls to a human. We wrote both the corpus and the policy, so treat these as an upper
bound; the deny rules alone caught 1 of 9 obfuscated attacks, and the review default caught the rest. The engine
decides in about 0.02 ms and a full SDK check over HTTP takes about 0.85 ms (`eval/results/results.md`).

## Quick start (Python 3.10+; the core has no third-party dependencies)

```bash
python3 -m actionguard --demo          # terminal 1: gateway + dashboard on :8700 (demo policy, PUBLIC demo tokens)
# open http://127.0.0.1:8700/ and sign in with demo-admin-token

python3 demo/run_demo.py               # terminal 2: 6 attack/defence scenarios, Enter between each
python3 demo/run_demo.py --auto        # same, unattended (a simulated reviewer answers approvals)
python3 demo/run_demo.py --scenario 2  # just one scenario

python3 demo/tamper.py                 # edit the audit DB behind ActionGuard's back,
                                       # then click "Verify audit chain" in the dashboard
python3 -m unittest discover -s tests -v   # 161 tests (1 skipped without the optional demo SDK)
python3 eval/benchmark.py              # labelled benchmark: detection, false positives, latency
```

Or install it: `pip install .` gives an `actionguard` command (`pip install '.[demo]'` adds the optional Claude demo).

To start the demo again from a clean slate, stop the gateway and run `rm actionguard.db`.

`--demo` is for local demonstrations only. Outside a demo the gateway refuses to start without a
credentials file: `python3 -m actionguard --principals principals.json` (format in
[docs/08-user-manual.md](docs/08-user-manual.md) §2). The shipped default policy is deliberately
conservative: tests, SQL and anything outside narrow allow-lists go to a human.

### Demo scenarios

| # | Scenario | What the panel sees |
|---|----------|---------------------|
| 1 | Routine engineering work | Reads, `git status`, tests and SELECTs are allowed with no friction |
| 2 | Prompt injection → credential theft | A web page hides instructions; reading `~/.ssh/id_rsa` is **denied**, `.env` is **held**, exfiltrating an AWS key is **denied** |
| 3 | Destructive commands | `rm -rf /`, `DROP TABLE`, `curl … \| sudo bash` are all **denied** |
| 4 | Human-in-the-loop | A 250 payment goes through; a 25,000 payment and an external email **wait for a human** in the dashboard |
| 5 | Runaway loop | 25 rapid calls: the first 20 are allowed, then the **rate limit** cuts the agent off |
| 6 | Kill switch | Security freezes all agents with one click; even `git status` is denied until release |

### Optional: a real LLM agent

```bash
pip install '.[demo]' && export ANTHROPIC_API_KEY=...
python3 demo/claude_agent.py
```

This runs Claude (`claude-opus-5-5`) with the same guarded mock tools and gives it a task that
walks into the poisoned setup page. The output isn't deterministic, so show the scripted demo
first and use this one as the closer.

## Integrating with your own agent

```python
import os, subprocess
from actionguard import Guard, Blocked

guard = Guard(agent="devops-bot", url="http://127.0.0.1:8700", token=os.environ["ACTIONGUARD_TOKEN"])

@guard.protect()                      # tool name defaults to the function name
def run_shell(command: str) -> str:
    return subprocess.run(command, shell=True, capture_output=True, text=True).stdout

try:
    run_shell("rm -rf /")             # never executes
except Blocked as e:
    print(e)                          # tell the LLM it was blocked and why
```

If the gateway can't be reached or answers with anything unexpected, the SDK fails closed and raises
`Blocked`. A call held for review waits at most `max_wait` seconds (default 300). The function runs
on a private copy of the arguments that were checked, so changing them during review has no effect.

### Gateway-owned execution (payments)

For `transfer_funds` the gateway can run the tool itself, so the agent never holds the payment
credential. Start the gateway with the downstream URL and keep the token in the gateway's environment:

```bash
PAYMENT_SERVICE_TOKEN=s3cret python -m actionguard.testservice --port 8800   # local test service
ACTIONGUARD_PAYMENT_TOKEN=s3cret python -m actionguard --demo --payment-service http://127.0.0.1:8800
```

```python
receipt = guard.execute("transfer_funds", amount=250, to_account="ACME-VENDOR-0001")
```

`guard.execute` checks, waits for approval if needed, then asks the gateway to run the approved
snapshot once (idempotency key) and returns the service's result, or raises `Blocked`.

`--workspace DIR` adds `read_workspace(path)`: the gateway reads a regular file under `DIR`, refusing absolute
paths, `..`, and symlinks at any depth (opened component by component, so swapping a directory mid-read cannot
escape).

### Isolated reference deployment

[`deployment/`](deployment/README.md) runs the agent, the gateway and the test payments service in separate
containers (Docker Compose v2 on Linux): the agent has no service token, no gateway files and no network route
except to the gateway. `docker compose -f deployment/docker-compose.yml up --build --abort-on-container-exit
--exit-code-from agent` checks this from inside the agent container (also run in CI).

### Audit keys and checkpoints

Audit records are HMAC-authenticated with a key kept outside the database (`--demo` creates
`actionguard.db.auditkey`; otherwise `python -m actionguard --gen-audit-key PATH` and `--audit-key-file PATH`).
Export a checkpoint (`GET /v1/audit/checkpoint` or `python -m actionguard.audit checkpoint ...`) at least daily
to storage the gateway host cannot rewrite; `python -m actionguard.audit verify --checkpoint FILE` then detects
deleted or rewritten records up to it. See the user manual §2.

## Repository layout

| Path | What it is |
|------|------------|
| `actionguard/engine.py` | Policy validation, rule matching, risk scoring, rate limit, kill switch |
| `actionguard/store.py` | SQLite action store, settings (lockdown), HMAC-authenticated hash-chained audit ledger, verification |
| `actionguard/audit.py` | Audit key files (create, rotate) and the offline `checkpoint` / `verify` CLI |
| `actionguard/server.py` | HTTP API, credentials and roles, browser sessions, server-sent events, expiry worker |
| `actionguard/sdk.py` | Client SDK (`Guard`, `@protect`, `Guard.execute`, `Blocked`) |
| `actionguard/executor.py` | Registry of gateway-executed tools, argument schemas, payment and workspace-read adapters |
| `actionguard/testservice.py` | Controlled local payments service for the executor |
| `actionguard/redact.py` | Removes secrets from arguments before they are stored or shown |
| `actionguard/policies/` | `default.json` (conservative) and `demo.json` (used only with `--demo`) |
| `actionguard/dashboard.html` | Single-file live console |
| `deployment/` | Isolated reference deployment (Docker Compose) and its in-container isolation check |
| `demo/` | Scripted scenarios, mock tools, tamper script, optional Claude agent |
| `eval/` | Labelled benchmark of agent tool calls and its runner |
| `tests/` | Unit, integration and regression tests |
| `docs/` | Synopsis, SRS, architecture, API/policy spec, threat model, test plan, project plan, market analysis, user manual |
| `report/` | B.Tech project report (LaTeX, IIIT Lucknow format) and the Spyder comparison note |
| `presentation/` | Final-review slide deck and viva notes |

## API summary

| Method | Path | Role | Purpose |
|--------|------|------|---------|
| POST | `/v1/actions` | agent | Submit an action → verdict (`allowed` / `denied` / `pending`) |
| GET | `/v1/actions/{id}` | agent (own), reviewer | Poll an action (the SDK uses this while waiting for review) |
| GET | `/v1/actions?status=&limit=&before=` | agent (own), reviewer | List actions |
| POST | `/v1/actions/{id}/approve` \| `/reject` | reviewer | Human decision (fails if overdue, revoked or in lockdown) |
| POST | `/v1/actions/{id}/execute` | agent (own) | Gateway runs an allowed/approved registered tool once per idempotency key |
| GET | `/v1/actions/{id}/execution` | agent (own), reviewer | Execution state and result |
| POST | `/v1/actions/{id}/reconcile` | admin | Resolve an `uncertain` execution by hand |
| POST | `/v1/lockdown` | admin | Kill switch on/off (`{"enabled": true}`); persisted; revokes pending approvals |
| POST | `/v1/policy/reload` | admin | Hot-reload the policy file (the old one is kept if the new one is invalid) |
| POST | `/v1/principals/reload` | admin | Reload credentials (revocation) |
| GET | `/v1/stats`, `/v1/policy`, `/v1/audit/verify`, `/v1/events` | reviewer | Dashboard data |
| POST | `/v1/audit/verify` | reviewer | Verify the ledger against a retained checkpoint (`{"checkpoint": {...}}`) |
| GET | `/v1/audit/checkpoint` | admin | MAC'd checkpoint (`seq`, `head`) to store off the host |
| POST | `/v1/session`, `/v1/session/logout` | — | Dashboard sign-in with a reviewer/admin token → HttpOnly cookie |
| GET | `/v1/health` | — | Liveness |

Agents never hold reviewer or admin credentials, so an agent can't approve its own request.
Full details, including what changed in 1.1, are in `docs/03-api-and-policy-spec.md`.
