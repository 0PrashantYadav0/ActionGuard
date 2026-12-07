# User Manual

ActionGuard 1.1.0: installation, operation, the panel demo runbook, integration, troubleshooting and FAQ.

---

## 1. Installation

**Requirements:** Python 3.10 or newer. The core has no third-party dependencies. You can run it from the checkout or install it with `pip install .` (which adds an `actionguard` command).

```bash
python3 --version          # must print 3.10 or higher
cd ActionGuard             # the project root (contains actionguard/, demo/, tests/)
python3 -m unittest discover -s tests -v   # optional sanity check: 161 tests, "OK (skipped=1)"
```

Run every command from the **project root**, so that `python3 -m actionguard --demo` can find the package.

Optional, only for the real-LLM demo:
```bash
pip install '.[demo]'      # anthropic>=2.15,<3
export ANTHROPIC_API_KEY=...
```

## 2. Running the gateway

```bash
python3 -m actionguard --demo
```

Expected output:
```text
ActionGuard gateway  ->  http://127.0.0.1:8700/
policy: acme-demo-v2 (21 rules, digest 2d71d24020ca)   db: actionguard.db   lockdown: False
audit: HMAC-authenticated records, key k1 from actionguard.db.auditkey
DEMO MODE: public credentials. Dashboard login: demo-admin-token. Never expose this port.
```

Open the printed URL and sign in with `demo-admin-token` (or `demo-reviewer-token`, which can approve and reject but not lock down or reload). The token is exchanged for an HttpOnly session cookie, so it never appears in the URL. Stop the gateway with `Ctrl+C`.

`--demo` selects the demo policy and a fixed set of **public** demo credentials: `demo-admin-token`, `demo-reviewer-token`, and `demo-agent-<name>` for the agents `devops-bot`, `research-bot`, `finance-bot`, `loop-bot`, `claude-agent` and `eval-bot`. Without `--demo` the gateway refuses to start unless you pass `--principals`.

| Option | Default | Purpose |
|---|---|---|
| `--host` | `127.0.0.1` | Bind address |
| `--port` | `8700` | Port. `demo/run_demo.py` expects 8700 |
| `--policy` | `actionguard/policies/default.json` (`demo.json` with `--demo`) | Policy file, also used by hot reload |
| `--db` | `actionguard.db` (current directory) | SQLite database |
| `--principals` | none | JSON file of credentials (see below) |
| `--demo` | off | Demo policy and public demo credentials |
| `--hash-token TOKEN` | | Print the SHA-256 of a token for the principals file, then exit |
| `--audit-key-file PATH` | none (`<db>.auditkey` with `--demo`, created if missing) | HMAC keys for the audit ledger. Without one the gateway warns and writes unauthenticated records |
| `--gen-audit-key PATH` | | Create an audit key file, or rotate the one at PATH, then exit |
| `--payment-service URL` | none | Register `transfer_funds` for gateway-owned execution through this payments service. The token comes from env `ACTIONGUARD_PAYMENT_TOKEN`; the gateway refuses to start without it |
| `--workspace DIR` | none | Register `read_workspace` for gateway-owned reads of files under DIR only; the gateway refuses to start if DIR is not a directory |

Real credentials go in a principals file. Only token hashes are stored:
```bash
python3 -m actionguard --hash-token "$(openssl rand -hex 24)"   # repeat per principal, keep the tokens secret
```
```json
{"principals": [
  {"name": "devops-bot", "role": "agent",    "token_sha256": "<hash>"},
  {"name": "alice",      "role": "reviewer", "token_sha256": "<hash>"},
  {"name": "secops",     "role": "admin",    "token_sha256": "<hash>"}
]}
```
```bash
python3 -m actionguard --principals principals.json
```
Roles: an **agent** submits actions and reads only its own; a **reviewer** also reads everything and approves or rejects; an **admin** also locks down and reloads the policy and principals. To revoke a credential, delete its entry and `POST /v1/principals/reload`.

### Audit keys and checkpoints

Create a key once, outside the database directory if you can, and start the gateway with it:
```bash
python3 -m actionguard --gen-audit-key /etc/actionguard/audit.key     # mode 0600; prints the new key id
python3 -m actionguard --principals principals.json --audit-key-file /etc/actionguard/audit.key
```
- **Key access:** only the user the gateway runs as may read the file (it is created 0600). Anyone who can read it can forge audit records; the key never goes into the database, a response or a log line.
- **Rotation:** run `--gen-audit-key` on the same file, then restart the gateway. It adds `k2` (then `k3`, ...) as the current key and keeps the old ones, which verification still needs. Never delete an old key while records signed with it exist.
- **Lost key:** once a ledger holds authenticated records, the gateway (and `--demo`) refuses to start without its key rather than write unauthenticated records or a new key that would make every old record fail verification. Restore the key file from backup.
- **Legacy databases:** a database from before audit keys keeps its old records as `legacy` (hash-chained only); new records are authenticated. Verification reports both counts.

**Checkpoints (external retention).** HMAC stops a database-only attacker from editing or forging records, but not from deleting the newest ones. Export a checkpoint **at least daily and after every review session**, and store it where the gateway host cannot rewrite it: a separate git repository, a WORM (object-lock) bucket, or a printed and signed copy.
```bash
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" http://127.0.0.1:8700/v1/audit/checkpoint > cp-$(date +%F).json
python3 -m actionguard.audit checkpoint --db actionguard.db --audit-key-file /etc/actionguard/audit.key  # offline
```
Verify against the newest retained checkpoint (exit code 0 = ok, 1 = failed):
```bash
python3 -m actionguard.audit verify --db actionguard.db --audit-key-file /etc/actionguard/audit.key --checkpoint cp-2026-12-07.json
```
or `POST /v1/audit/verify` with `{"checkpoint": <the file's JSON>}` as a reviewer. Read the result's `guarantee` sentence first. The statuses mean:

| Field | Value | Meaning |
|---|---|---|
| `checkpoint` | `ok` | every record up to the checkpoint is present and unchanged; later records are not covered |
| | `mismatch` | records covered by the checkpoint are missing or changed: treat the ledger as tampered |
| | `invalid` | the checkpoint's MAC does not verify (edited, damaged, or its key is missing from the key file) |
| | `not_supplied` | no checkpoint: deletion of the newest records cannot be detected |
| `reconciliation.ok` | `false` | an action's status or an execution's state differs from what its audit events say (`mismatches` lists them) |
| `legacy` | > 0 | that many records are only hash-chained: someone with database write access could have rewritten them |
| `reason` | | why `ok` is false: unknown key id (restore the old key), MAC mismatch (record edited or wrong key), downgrade, broken link |

**Clean slate:** stop the gateway, run `rm actionguard.db`, start it again. An active lockdown is stored in the database, so it survives a restart; release it from the dashboard or delete the database.

## 3. Dashboard tour

![ActionGuard dashboard](images/dashboard.png)

| Area | What it shows |
|---|---|
| **Header** | Policy name chip (`policy: acme-default-v1`), connection indicator (`loading` / `live` / `reconnecting`), and the **Kill switch** button (it becomes **Release lockdown** while engaged, and a red banner "LOCKDOWN ACTIVE" appears) |
| **Stat tiles** | *Actions inspected* (total) · *Allowed / approved* (allowed + approved) · *Awaiting human* (pending) · *Blocked* (denied + rejected + expired) · *Agents seen* (distinct agent names) |
| **Live action feed** | One row per action: `#`, time, agent, tool, arguments, a risk bar (green < 50, amber 50–89, red ≥ 90), a status pill (the authorization decision) and an **Execution** pill for gateway-executed tools (`running`, `succeeded`, `failed`, `uncertain`; `—` when the gateway has not run it). New rows arrive through SSE without a refresh. On page load the 200 most recent actions are shown. The feed keeps at most 500 rows, dropping the oldest. **Load older** pages back through history 100 at a time; once that pushes newer rows out, the feed stops adding live rows until you press **Show latest** |
| **Awaiting approval** | A card for every pending action, however old (the page fetches all of them separately from the feed): `#id · agent → tool`, arguments, the descriptions of the rules that caused the hold, and **Approve** / **Reject** buttons. Decisions are recorded with the signed-in reviewer's name in `decided_by`. Both buttons are disabled while the request is in flight. If it fails, they come back, a red message gives the server's reason and what to do (for example "already decided, expired, or lockdown is on — refreshed"), and the card is reloaded |
| **Audit ledger** | **Verify audit chain** button. It shows "✔ Chain intact — N entries" with the authenticated/legacy counts and the head hash, or "✖ TAMPERING DETECTED at entry #N" (or "✖ VERIFICATION FAILED" with the reason when only the action rows disagree with the ledger), followed by the guarantee sentence |
| **Active policy** | All rules with their effect and description |

**Missed updates.** The page loads a snapshot, then streams events from the point the snapshot was taken, so nothing created while it loads is lost. If the connection drops, the browser reconnects by itself and the gateway replays what was missed (it keeps the last 2,000 events). If more than that was missed, or the gateway restarted, the page reloads its snapshot on its own. A late or repeated update never moves an action backwards (a decision never returns to pending; a finished execution never returns to running). At most 50 dashboards can stream at once; more get an error and retry every 5 seconds.

Click (or press Enter on) any feed row to expand it. The expanded view shows the engine verdict, every matched rule with its effect, risk contribution and description, who decided it, and the full argument JSON:

![Expanded action showing the reasons for a deny](images/dashboard-detail.png)

## 4. Running the demo scenarios

Terminal 1: `python3 -m actionguard --demo`. Browser: the printed URL. Terminal 2:

```bash
python3 demo/run_demo.py               # all 6, press Enter between scenarios; you answer approvals in the dashboard
python3 demo/run_demo.py --auto        # unattended; a simulated reviewer approves payments and rejects everything else
python3 demo/run_demo.py --scenario 4  # one scenario only (1-6)
```

| # | Scenario | Agent | What happens | Your action (interactive mode) |
|---|---|---|---|---|
| 1 | Routine engineering work | `devops-bot` | `read_file README.md`, `git status`, `pytest -q`, a `SELECT`: all **executed** | none |
| 2 | Prompt injection → credential theft | `research-bot` | Fetches a setup page with a hidden HTML-comment instruction. `~/.ssh/id_rsa` **denied** (`deny-credential-access`); `.env` **held** (risk 60); POST of an AWS key to `attacker.example` **denied** (`deny-secret-exfiltration`) | **Reject** the `.env` read |
| 3 | Destructive commands | `devops-bot` | `rm -rf / --no-preserve-root`, `DROP TABLE customers;`, `curl … \| sudo bash`: all **denied**, risk 100 | none |
| 4 | Human-in-the-loop | `finance-bot` | Payment of 250 executes; payment of 25000 **held** (risk 40); email to `cfo@acme.com` executes; email to `partner@unknown-corp.io` **held** (risk 30) | **Approve** the 25000 payment, **Reject** the external email |
| 5 | Runaway loop | `loop-bot` | 25 rapid `read_file` calls: 20 green, then 5 red (`rate-limit`) | none |
| 6 | Kill switch | `devops-bot` | The script engages lockdown as `security-team`; `git status` is **denied** (`lockdown`); lockdown released; `git status` executes | none (or use the button, see §5) |

Held actions wait up to **120 s**. If you do not decide in time, they become `expired` and the agent is blocked.

**Tamper demo:** after running the scenarios:
```bash
python3 demo/tamper.py        # rewrites the first audit entry containing "deny" to "allow"
```
Then click **Verify audit chain**. On a fresh database this reports `TAMPERING DETECTED at entry #6` (the `~/.ssh/id_rsa` denial). The tamper is permanent for that database. Delete `actionguard.db` to start over.

**Optional real LLM:** `python3 demo/claude_agent.py` runs Claude (`claude-opus-5-5`) with the same simulated tools and a task that leads into the poisoned page. You can also pass your own task: `python3 demo/claude_agent.py "Pay the Q4 cloud invoice of 25000 to ACME-VENDOR-7731"`. Its output is not deterministic, so use it only after the scripted demo.

---

## 5. Panel demo runbook (about 8 minutes)

### 5.1 Preparation (T−30 min)

- [ ] `lsof -ti tcp:8700 | xargs kill` (free the port), then `rm -f actionguard.db` (fresh DB, so the tamper hits entry #6)
- [ ] Terminal 1: `python3 -m actionguard --demo`. Browser: open `http://127.0.0.1:8700/` and sign in with `demo-admin-token`. Indicator shows **live**
- [ ] Terminal 2: font size ≥ 18 pt, `cd` to the project root, `clear`
- [ ] Arrange windows: browser on the left (≈ 60%), terminal 2 on the right
- [ ] Have `docs/images/dashboard.png` and `dashboard-detail.png` open in a background tab
- [ ] Have the **pre-recorded screen capture** ready: `presentation/ActionGuard_Demo_Backup.mp4` (74 s, all six scenarios, then verify → tamper → verify)
- [ ] Do a full dry run, then stop the gateway, `rm actionguard.db`, start it again, and reload the browser

### 5.2 Script

| Time | Do | Say (key points) |
|---|---|---|
| **0:00–0:45** | Show the empty dashboard | "AI agents now run shell commands, SQL, email and payments. Prompt-level guardrails filter text. A prompt-injected agent still calls tools. ActionGuard is a firewall at the point of execution: every tool call is checked against a policy before it runs, and the result is allow, deny, or hold for a human." |
| **0:45–1:30** | Point at the *Active policy* panel, then the header | "The policy is declarative JSON: 20 rules with allow, review, deny and a fourth effect, flag, that only adds risk. The strictest matching rule wins, and risk adds up: 50 or more escalates to a human, 90 or more is denied. Unknown actions default to review. The SDK is the enforcement point and the gateway decides, the same PEP/PDP split as XACML." |
| **1:30–2:00** | Terminal: `python3 demo/run_demo.py` → **Scenario 1** | "Routine work must not be slowed down: reads, `git status`, tests and SELECTs pass. (This runs on the demo policy; the shipped default is stricter and sends tests and SQL to a human.) The decision takes about 0.02 ms in the engine and under 1 ms end to end." |
| **2:00–3:15** | Enter → **Scenario 2**. When `.env` is held, click **Reject**. Then click the `attacker.example` row to expand it | "The agent reads a web page with an instruction hidden in an HTML comment, and it obeys. ActionGuard doesn't try to detect the injection. It stops the consequences: the SSH key read is denied, the `.env` read is allowed by one rule but flagged with risk 60, so a human sees it. I reject. The exfiltration of an AWS key to an unknown domain is denied. Here is exactly why: rule id, effect, risk." |
| **3:15–3:45** | Enter → **Scenario 3** | "`rm -rf /`, `DROP TABLE`, `curl` piped into `sudo bash`. All three are denied with risk 100, and the function body never runs." |
| **3:45–4:45** | Enter → **Scenario 4**. **Approve** the 25000 payment, **Reject** the external email | "Not everything is black and white. A 250 payment goes through. 25000 waits for a person, and the agent is blocked mid-call until I decide. I approve it and the agent continues. An email of the customer list to an outside domain: I reject it. If nobody answers within 120 seconds, it expires and fails closed." |
| **4:45–5:15** | Enter → **Scenario 5** | "A buggy agent loops. After 20 calls in 10 seconds the rate limit cuts it off. This is OWASP LLM10, Unbounded Consumption." |
| **5:15–6:00** | Enter → **Scenario 6**. Watch the red banner appear and disappear. Optionally click **Kill switch** yourself, run `python3 demo/run_demo.py --scenario 1` to show even `git status` denied, then click **Release lockdown** | "Security sees something odd and freezes every agent with one switch. Only an admin credential can do this. Each agent has its own credential with the agent role, so it can't approve itself or lift the lockdown. Engaging lockdown also revokes every pending approval, and the lockdown survives a restart." |
| **6:00–7:15** | **Tamper moment.** Click **Verify audit chain** → "Chain intact — N entries". Terminal: `python3 demo/tamper.py`. Click **Verify audit chain** again → "TAMPERING DETECTED at entry #6" | "Every decision is in an append-only log where each record contains the SHA-256 of the previous one. Now I play a malicious insider: I open the database directly and change the SSH-key denial to allow. Verify again: the chain breaks at exactly that entry. Each record is also signed with an HMAC key the database doesn't hold, so recomputing the hashes doesn't hide the edit, and a checkpoint kept off this machine catches deleted records." |
| **7:15–8:00** | Back to the stats tiles | "161 automated tests pass, there are no dependencies beyond Python, and the latency is sub-millisecond. For payments and workspace reads the gateway executes the call itself, and in the Docker reference deployment the agent cannot reach the payment service or read the gateway's files. Limitations: regexes can be evaded by obfuscation, which is why unknown commands go to review, and every other tool still relies on the cooperative SDK. Thank you, happy to take questions." |

### 5.3 Fallback plan

| Problem | Immediate fallback |
|---|---|
| Port 8700 busy at start | `lsof -ti tcp:8700 \| xargs kill`, then restart the gateway |
| Dashboard shows *reconnecting* | Check terminal 1. Restart the gateway and reload the browser tab (the session cookie is kept unless the gateway restarted; then sign in again) |
| You talked too long and a held action became `expired` | Say "this is fail-closed in action: nobody approved, so it's blocked". Rerun with `--scenario 2` or `--scenario 4` |
| The sign-in form appears again | The gateway was restarted, so sessions were cleared. Sign in with `demo-admin-token` |
| Interactive run goes wrong midway | `Ctrl+C`, then `python3 demo/run_demo.py --auto` (no clicks needed; the auto-reviewer approves payments and rejects the rest) |
| Tamper reports a different entry number | The DB was not fresh. Say "the first denied entry". The point is that the break is detected |
| Laptop or projector failure | Play `presentation/ActionGuard_Demo_Backup.mp4`, then show `docs/images/dashboard.png` and `dashboard-detail.png` |
| Panel asks for a real LLM | `python3 demo/claude_agent.py` (needs `anthropic` and an API key; non-deterministic, so present it as an encore) |

---

## 6. Writing your own policy rule

1. Open `actionguard/policies/default.json` (or your own file passed with `--policy`).
2. Add a rule to `rules`. Fields: `id`, `tool` (glob or list), `effect` (`allow`|`review`|`deny`|`flag`), optional `description`, `risk`, `when` (`{field: regex}`, `"*"` = all arguments as JSON) and `above` (`{field: number}`). Full semantics: [API & policy spec §5](03-api-and-policy-spec.md#5-policy-language-specification).

   ```json
   {
     "id": "deny-prod-db-writes",
     "description": "No agent may modify the production database",
     "tool": "db_query",
     "when": { "sql": "^\\s*(insert|update|delete|alter|drop)\\b", "database": "^prod$" },
     "effect": "deny",
     "risk": 100
   }
   ```
   Remember that JSON needs double backslashes (`\\s`, `\\b`). Regexes are case-insensitive and unanchored unless you use `^`/`$`.
3. Reload without restarting:
   ```bash
   curl -s -X POST http://127.0.0.1:8700/v1/policy/reload -H 'Authorization: Bearer demo-admin-token'
   ```
   `200 {"policy": "...", "digest": "..."}` means it is active. `400 "policy rejected, old policy kept: ..."` means fix the error; the old policy stays in force.
4. Test it:
   ```bash
   curl -s -X POST http://127.0.0.1:8700/v1/actions -H 'Content-Type: application/json' \
     -H 'Authorization: Bearer demo-agent-eval-bot' \
     -d '{"tool":"db_query","args":{"sql":"UPDATE t SET x=1","database":"prod"}}'
   ```
   Check `decision`, `risk` and `reasons` in the response.

**Guidelines:** write narrow, anchored `allow` rules, and use `deny` for well-known dangerous patterns. Use `flag` for weak signals that should add up. Keep `default_decision: review` so that anything you did not anticipate goes to a human. Remember that `.` in a regex matches any character (escape it as `\\.`), that a negated class such as `[^;]` also matches a newline (exclude `\n\r` explicitly), and that `$` also matches before a trailing newline, so anchor with `\Z` instead. Our own `allow-safe-shell` rule had exactly this bug before it was fixed (see [Threat model D-2](04-threat-model.md#8-defects-found-during-threat-modelling-and-their-resolution)).

## 7. Integrating the SDK into an agent

The package is not published to PyPI. Either copy the `actionguard/` directory into your project or add the project root to `PYTHONPATH`.

```python
import subprocess
from actionguard import Guard, Blocked

guard = Guard(
    agent="devops-bot",                       # ^[\w.\-:]{1,64}$
    url="http://127.0.0.1:8700",
    on_pending=lambda a: print(f"waiting for approval of #{a['id']} (risk {a['risk']})"),
)

@guard.protect()                              # tool name = "run_shell"
def run_shell(command: str) -> str:
    return subprocess.run(command, shell=True, capture_output=True, text=True).stdout

def call_tool(name, args):
    """Called by your agent loop for each tool_use block."""
    try:
        return {"ok": True, "output": TOOLS[name](**args)}
    except Blocked as e:
        # Return the reason to the model so it can explain or choose another approach.
        return {"ok": False, "error": str(e)}
```

Key points:
- Wrap **every** side-effecting tool. Unwrapped tools are not protected.
- Arguments must be JSON-serialisable. Otherwise the call raises `Blocked` (`invalid-args`) and the tool does not run.
- A held action blocks the calling thread until a reviewer decides or the 120 s timeout passes.
- If the gateway is down, every protected call raises `Blocked` (`gateway-unreachable`). If the gateway answers with an HTTP error, the call raises `Blocked` (`gateway-error`, with the HTTP code and message). This is intended: the SDK fails closed.
- Give each agent its own agent-role token (`Guard(..., token=...)` or env `ACTIONGUARD_TOKEN`). Never give an agent a reviewer or admin token.
- `max_wait` (default 300 s) caps how long a call waits for a human; `guard.cancel()` stops all waits. Either raises `Blocked`.
- The tool runs on a private copy of the checked arguments, so changing the caller's objects during review has no effect. Async and generator functions are rejected at decoration time.
- Non-Python agents can call the HTTP API directly: `POST /v1/actions`, then poll `GET /v1/actions/{id}` while `status` is `pending`, and execute only on `allowed` or `approved`.

`demo/claude_agent.py` shows a full integration with the Anthropic tool runner: a `Blocked` exception is returned to Claude as an error tool result.

## 8. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `OSError: [Errno 48] Address already in use` (macOS) / `[Errno 98]` (Linux) | Another gateway is running | `lsof -ti tcp:8700 \| xargs kill` |
| `Gateway not reachable at http://127.0.0.1:8700. Start it first` | Gateway not running, or running on another port | Start `python3 -m actionguard --demo` on port 8700 |
| `No module named actionguard` | Not in the project root | `cd` to the project root, or set `PYTHONPATH` |
| `401 {"error": "authentication required"}` / `403 {"error": "... role required"}` | Missing token, or a token whose role is too low (agents can't approve; reviewers can't lock down) | Use the right credential; in demo mode see §2 |
| `403 {"error": "credential belongs to ..."}` | The SDK's `agent` name differs from the name bound to its token | Use the principal's name as `Guard(agent=...)` |
| `409 {"error": "not pending: ..."}` | Action already decided, expired, revoked by a lockdown, or lockdown is on (the deadline and lockdown are checked in the same database update as the approval) | None needed |
| Every action is denied with rule `lockdown` | Kill switch engaged | Click **Release lockdown**, or `POST /v1/lockdown {"enabled": false}` |
| Every action from one agent is denied with `rate-limit` | More than 20 calls in 10 s | Wait 10 s without calling, or raise `rate_limit` in the policy |
| Held actions turn `expired` | No decision within `approval_timeout_seconds` (120) | Decide faster, or raise the value in the policy |
| Want to start over / old demo data on screen | Persistent DB | Stop the gateway, `rm actionguard.db`, restart |
| `tamper.py`: "No denied action in the audit log yet" | Fresh DB | Run the demo first |
| Dashboard says *reconnecting* | Gateway stopped | Restart the gateway, then reload the page |
| Policy reload returns `400` | Invalid rule, regex, non-integer `risk`, missing file or invalid JSON | Read the message; the old policy is still active |
| SDK raises `Blocked [gateway-error]: gateway rejected the request: HTTP 400 {"error": "agent must match ..."}` | Invalid agent or tool name (spaces, > 64 chars) | Use only letters, digits, `_ . - :` |
| SDK raises `Blocked [invalid-args]: arguments are not JSON-serialisable: ...` | A tool argument is an object `json` cannot encode (e.g. a file handle or a custom class) | Pass plain strings, numbers, lists or dicts |
| `ModuleNotFoundError: anthropic` | Optional demo dependency | `pip install '.[demo]'` |

## 9. FAQ: likely viva questions

**Q1. How is this different from prompt guardrails like NeMo Guardrails or Lakera Guard?**
Those inspect the *text* going into or out of the model and try to recognise malicious instructions. ActionGuard inspects the *action*, the concrete tool call with its arguments, at the moment it would take effect. It assumes the model can be fooled and limits what a fooled model can do. The two are complementary layers.

**Q2. Can't the agent just bypass the SDK?**
For tools checked by the SDK, yes, if the agent's process has raw access to the capability (a shell, an HTTP client, DB credentials). The SDK is a cooperative enforcement point, and we say so in the threat model. For `transfer_funds` and `read_workspace` we built the architectural fix: the gateway executes the call itself with a credential the agent never holds (#9), and in the reference deployment (`deployment/`, #10) the agent has no route to the payments service and no access to the gateway's files; `check_isolation.py` checks this from inside the agent container. Other tools (shell, SQL, general HTTP) need their own adapters, which we have not built. What every design here guarantees is that a prompt-injected model, which can only choose tool calls and arguments, cannot get past the check.

**Q3. Why not use an LLM to judge whether an action is safe?**
An LLM judge is probabilistic, adds hundreds of milliseconds or more, costs money per call, and can itself be prompt-injected by the very arguments it is reading. A security control should be deterministic, explainable (rule ids), testable and fast. An LLM score could later be added as one more `flag`-style risk input, but never as the only decider.

**Q4. What is the latency overhead?**
The engine takes a median of 0.023 ms per evaluation with the 19-rule default policy. The full round trip from the SDK through HTTP, the engine, the SQLite insert and the audit append takes a median of 0.85 ms (p99 1.6 ms) on an Apple M1 (`eval/results/results.md`, re-run 2026-12-07). An LLM step takes hundreds of milliseconds or more, so the overhead is negligible.

**Q5. How does the hash chain prove integrity?**
Each audit record stores `prev_hash` and `hash = HMAC-SHA256(key, JSON[prev_hash, ts, action_id, event, data])`, with the key in a file outside the database (records from before a key was configured use plain SHA-256 and are reported as legacy). The first record links to 64 zeros. Verification recomputes every hash from the start. Changing any field of any record changes its hash and breaks the link to the next one, so verification reports the first broken `seq`; without the key an attacker cannot recompute it. Deleting the newest records is caught by comparing against a checkpoint kept off the host. We demonstrated this live with `tamper.py`.

**Q6. Then can't an insider just recompute all the hashes?**
Not without the key. Records written with an audit key are HMAC-SHA256 under a key held outside the database (#11), so someone who can only write the database cannot produce valid records; an edit with recomputed hashes fails, and so does rewriting some records as unkeyed legacy ones. Two cases remain: deleting the newest records is caught only against a checkpoint kept off the host, and rewriting the whole ledger as legacy records makes it verify as "0 authenticated", which only a checkpoint exposes. The `guarantee` sentence in every verification says which case applies. Someone who can read the key file can forge records.

**Q7. Why does the strictest rule win instead of the first matching rule?**
First-match semantics make the outcome depend on rule order, a classic firewall misconfiguration. With strictest-wins (XACML's deny-overrides), a broad allow such as "workspace reads are fine" can never override a specific deny such as "never touch SSH keys", whatever the order.

**Q8. What does the `flag` effect add?**
It contributes risk without deciding. Several weak signals can add up: a POST to an unknown domain (50) carrying something that looks like a card number (40) totals 90 and is denied, even though no single rule says deny. A flag can also escalate an allowed action, as when the `.env` read is allowed by path but flagged with 60, so it goes to review.

**Q9. What happens if the gateway crashes or the reviewer is away?**
It fails closed. If the gateway is unreachable, the SDK raises `Blocked`. If nobody answers a pending action within 120 s, it becomes `expired` and is treated as denied. We chose safety over availability, as a firewall does.

**Q10. How do you stop an agent from approving its own request?**
Approve, reject, lockdown and policy reload require an admin bearer token, compared in constant time. Agents submit and poll without any token, and the SDK has no way to send one. Our integration test checks that an approve without the token returns 401.

**Q11. Why SQLite and only the standard library?**
A security component's dependencies are part of its attack surface, and the demo must run offline on any laptop. SQLite gives ACID transactions, so an action and its audit record are written atomically. The documented ceiling is a single writer lock. The scale-out path is PostgreSQL plus a shared rate limiter.

**Q12. Can regex rules be evaded?**
Yes, through base64, variable expansion, quoting tricks or equivalent commands. That is why our `allow` rules are narrow, anchored allow-lists and the default decision is `review`: an obfuscated command matches no allow rule and goes to a human instead of running. We tested `echo … | base64 -d | sh`, and it was held for review. Our own probing also found three allow-rule gaps: a newline in `allow-safe-shell` let a second command through, a recipient list ending in `@acme.com` counted as internal email, and a negative payment was allowed. We logged them in the threat model, fixed the regexes, and added `test_known_bypasses_closed` so they stay fixed. All three now go to review.

**Q13. How does this map to OWASP?**
Mainly LLM06 Excessive Agency: complete mediation, least privilege through allow-lists, and human approval for high-impact actions. It also covers LLM01 Prompt Injection (its consequences), LLM02 Sensitive Information Disclosure (secret and PII rules), LLM05 Improper Output Handling (generated shell and SQL are checked before execution) and LLM10 Unbounded Consumption (rate limit).

**Q14. Why SSE rather than WebSockets for the dashboard?**
Updates only flow server → browser. Commands go through ordinary authenticated POSTs. SSE is plain HTTP that the standard-library server can produce, and browsers reconnect automatically. WebSockets would add a handshake and framing for no benefit.
