# System Architecture and Design (HLD + LLD)

> **Version 1.1 (December 2026):** the P1 hardening work (issues #1–#8) added per-principal credentials and roles, a persisted kill switch, approval deadlines enforced inside the database update, full policy validation with a policy digest, argument redaction, a conservative default policy with a separate demo policy, a hardened SDK, and packaging with CI. Behaviour that differs from this document is specified in [API spec §0](03-api-and-policy-spec.md#0-changes-in-11-hardening-issues-18) and [threat model §5](04-threat-model.md). Paths: the dashboard is now `actionguard/dashboard.html` and policies are in `actionguard/policies/`. In particular, the sections here that describe a single `ACTIONGUARD_ADMIN_TOKEN`, expiry on each request, a two-table schema and a 20-rule policy describe version 1.0; version 1.1 uses per-principal credentials, a background expiry worker with deadlines checked inside the approving update, a third `settings` table, a new `revoked` status, and a 19-rule default policy. Chapter 4 of the project report describes the 1.1 design in full.

This document describes how ActionGuard is built. Every name used here (classes, functions, endpoints, columns, rule ids) is taken from the source in `actionguard/`.

---

## 1. Architectural style

### 1.1 PEP / PDP separation
ActionGuard follows the XACML access-control model:

| Role | ActionGuard component | Responsibility |
|---|---|---|
| **PEP**: Policy Enforcement Point | `Guard` in `actionguard/sdk.py`, running inside the agent process | Intercepts each tool call, asks for a decision, runs the function body only on `allowed`/`approved` |
| **PDP**: Policy Decision Point | `Engine` in `actionguard/engine.py` | Pure decision logic: lockdown, rate limit, rule matching, risk |
| **PAP**: Policy Administration Point | `actionguard/policies/default.json` + `POST /v1/policy/reload` | Where the policy is written and activated |
| **PIP / state** | `Store` in `actionguard/store.py` | Persists actions, statuses and the audit chain |

Keeping the decision out of the agent process matters for two reasons. The policy, admin token, approvals and audit log are not in memory that a compromised agent controls. And one gateway can serve many agents.

### 1.2 Sidecar gateway
The gateway is a separate local process on `127.0.0.1:8700`, deployed next to the agent like a service-mesh sidecar. It is language-neutral (plain HTTP + JSON). The Python SDK is a convenience client.

### 1.3 Layering inside the gateway

```mermaid
flowchart TB
    H["HTTP layer: make_handler() / Handler<br/>routing, JSON parsing, validation, admin auth, SSE"]
    G["Application layer: Gateway<br/>submit, resolve, expire, set_lockdown, reload_policy, publish"]
    E["Domain layer: Engine + Policy<br/>(no I/O)"]
    S["Persistence layer: Store<br/>SQLite actions + audit"]
    H --> G
    G --> E
    G --> S
```

`Gateway` holds no HTTP code, so the tests can drive it directly (`tests/test_actionguard.py` reads `gw.store` in `GatewayTests`).

---

## 2. Component diagram

```mermaid
flowchart LR
    subgraph AgentProc["Agent process"]
        LLM["LLM agent loop"]
        Guard["Guard (SDK / PEP)<br/>protect(), check()"]
        Tools["Tool functions<br/>(demo/mock_tools.py)"]
        LLM --> Guard --> Tools
    end

    subgraph GatewayProc["Gateway process: python3 -m actionguard --demo"]
        HTTP["ThreadingHTTPServer + Handler"]
        GW["Gateway"]
        ENG["Engine (PDP)"]
        POL["Policy"]
        STO["Store"]
        PUB["Subscribers: list of queue.Queue"]
        HTTP --> GW
        GW --> ENG --> POL
        GW --> STO
        GW --> PUB
    end

    PFile[("actionguard/policies/default.json")]
    DB[("actionguard.db<br/>actions, audit")]
    Dash["Dashboard<br/>actionguard/dashboard.html"]

    Guard -- "POST /v1/actions<br/>GET /v1/actions/{id}" --> HTTP
    POL -.->|"Policy.load"| PFile
    STO --> DB
    Dash -- "GET /v1/*, admin POSTs" --> HTTP
    PUB -- "SSE /v1/events" --> Dash
```

## 3. Deployment diagram

```mermaid
flowchart TB
    subgraph Host["Host machine (developer laptop / VM)"]
        subgraph P1["Process: agent (Python 3.10+)"]
            A1["Agent code + actionguard.sdk"]
        end
        subgraph P2["Process: gateway (python3 -m actionguard --demo)"]
            S1["ThreadingHTTPServer<br/>bind 127.0.0.1:8700<br/>daemon threads per connection"]
        end
        F1[("actionguard.db (SQLite file)")]
        F2[("actionguard/policies/default.json")]
        subgraph P3["Browser"]
            B1["Dashboard<br/>/?token=..."]
        end
        A1 -- "HTTP loopback" --> S1
        B1 -- "HTTP + SSE loopback" --> S1
        S1 --> F1
        S1 --> F2
    end
    Env["Env var ACTIONGUARD_ADMIN_TOKEN"] -.-> P2
```

CLI flags: `--host` (default `127.0.0.1`), `--port` (default `8700`), `--policy` (default `actionguard/policies/default.json`), `--db` (default `actionguard.db` in the project root).

---

## 4. Data-flow diagrams

### 4.1 DFD Level 0 (context diagram)

```mermaid
flowchart LR
    Agent["AI agent (via SDK)"]
    Admin["Security admin"]
    Auditor["Auditor"]
    AG(("0.0<br/>ActionGuard"))

    Agent -- "proposed action (agent, tool, args)" --> AG
    AG -- "action record: status, risk, reasons" --> Agent
    Admin -- "approve / reject, lockdown, policy reload (+ token)" --> AG
    AG -- "live events, stats, pending actions" --> Admin
    Auditor -- "verify request" --> AG
    AG -- "chain verdict (ok, head / broken_at)" --> Auditor
```

### 4.2 DFD Level 1

```mermaid
flowchart LR
    Agent["AI agent"]
    Admin["Admin"]
    Auditor["Auditor"]

    P1(("1.0 Validate request"))
    P2(("2.0 Evaluate policy"))
    P3(("3.0 Record action + audit"))
    P4(("4.0 Publish events"))
    P5(("5.0 Admin operations"))
    P6(("6.0 Expire stale approvals"))
    P7(("7.0 Verify chain"))

    D1[("D1 Policy file")]
    D2[("D2 actions table")]
    D3[("D3 audit table")]
    D4[("D4 Engine memory: lockdown, rate windows")]

    Agent -- "JSON body" --> P1
    P1 -- "valid agent, tool, args" --> P2
    D1 -- "rules, thresholds" --> P2
    D4 <-->|"lockdown flag, timestamps"| P2
    P2 -- "verdict" --> P3
    P3 --> D2
    P3 --> D3
    P3 -- "action" --> P4
    P4 -- "SSE" --> Admin
    P3 -- "action record" --> Agent
    Admin -- "token + command" --> P5
    P5 -- "lockdown on/off" --> D4
    P5 -- "status update" --> D2
    P5 -- "event" --> D3
    P5 -- "reload" --> D1
    P5 --> P4
    D2 -- "pending older than timeout" --> P6
    P6 --> D2
    P6 --> D3
    P6 --> P4
    Auditor --> P7
    D3 --> P7
    P7 -- "ok / broken_at" --> Auditor
```

Process 6.0 runs lazily. `Gateway.expire()` is called at the start of every `GET` request, before every approve or reject (`Gateway.resolve`), and on each 15-second SSE keepalive tick, not by a dedicated timer thread. Running it before a decision means an overdue action cannot be approved. Because a waiting SDK polls `GET /v1/actions/{id}` every second, expiry is observed within about one poll interval of the deadline.

---

## 5. Sequence diagrams

### 5.1 Allowed action

```mermaid
sequenceDiagram
    autonumber
    participant L as LLM agent
    participant S as Guard (SDK)
    participant H as Gateway HTTP
    participant E as Engine
    participant D as Store (SQLite)
    participant B as Dashboard (SSE)
    L->>S: run_shell(command="git status")
    S->>H: POST /v1/actions {agent, tool:"run_shell", args}
    H->>H: validate NAME_RX, args is object
    H->>E: evaluate(agent, tool, args)
    E->>E: lockdown? no. rate limit? no
    E->>E: match rules -> allow-safe-shell (allow, 0)
    E-->>H: {decision:"allow", risk:0, reasons}
    H->>D: record() -> INSERT actions (status "allowed") + audit "evaluated"
    H-->>B: data: {"type":"action", ...}
    H-->>S: 201 action (status "allowed")
    S->>S: run the function body
    S-->>L: tool result
```

### 5.2 Denied action

```mermaid
sequenceDiagram
    autonumber
    participant L as LLM agent
    participant S as Guard (SDK)
    participant H as Gateway
    participant E as Engine
    participant D as Store
    L->>S: read_file(path="~/.ssh/id_rsa")
    S->>H: POST /v1/actions
    H->>E: evaluate
    E-->>H: deny, risk 100, [deny-credential-access]
    H->>D: INSERT status "denied" + audit "evaluated"
    H-->>S: 201 action (status "denied")
    S-->>L: raise Blocked("ActionGuard blocked read_file [denied]: Touching SSH keys, ...")
    Note over S,L: The function body never runs. The agent receives the reason text.
```

### 5.3 Human review with polling and expiry

```mermaid
sequenceDiagram
    autonumber
    participant S as Guard (SDK)
    participant H as Gateway
    participant D as Store
    participant R as Reviewer (dashboard)
    S->>H: POST /v1/actions transfer_funds(amount=25000)
    H->>D: INSERT status "pending" (review-large-payment, risk 40)
    H-->>R: SSE action (pending card appears)
    H-->>S: 201 status "pending"
    S->>S: on_pending(action) callback
    loop every poll_seconds (default 1.0 s)
        S->>H: GET /v1/actions/{id}
        H->>D: expire_stale(approval_timeout)
        H-->>S: action (status)
    end
    alt Reviewer approves
        R->>H: POST /v1/actions/{id}/approve (Bearer token, by)
        H->>D: expire_stale(approval_timeout)
        H->>D: UPDATE ... WHERE status='pending' -> "approved" + audit "approved"
        H-->>R: SSE action
        S->>H: GET /v1/actions/{id}
        H-->>S: status "approved"
        S->>S: run the function body
    else Reviewer rejects
        R->>H: POST /v1/actions/{id}/reject
        H->>D: "rejected" + audit "rejected"
        S->>H: GET /v1/actions/{id}
        H-->>S: status "rejected"
        S->>S: raise Blocked
    else Nobody answers within 120 s
        S->>H: GET /v1/actions/{id}
        H->>D: expire_stale(): "expired", decided_by "timeout" + audit "expired"
        H-->>S: status "expired"
        S->>S: raise Blocked (fail closed)
    end
```

### 5.4 Kill switch

```mermaid
sequenceDiagram
    autonumber
    participant A as Admin (dashboard)
    participant H as Gateway
    participant E as Engine
    participant D as Store
    participant S as Any agent SDK
    A->>H: POST /v1/lockdown {"enabled": true, "by": "security-team"} + Bearer
    H->>H: _is_admin() (hmac.compare_digest)
    H->>E: engine.lockdown = True
    H->>D: audit "lockdown_on"
    H-->>A: SSE {"type":"lockdown","data":{"enabled":true}} -> red banner
    S->>H: POST /v1/actions run_shell("git status")
    H->>E: evaluate -> lockdown first -> deny, risk 100, rule "lockdown"
    H-->>S: status "denied" -> Blocked
    A->>H: POST /v1/lockdown {"enabled": false}
    H->>E: engine.lockdown = False
    H->>D: audit "lockdown_off"
```

---

## 6. State diagram: action status lifecycle

```mermaid
stateDiagram-v2
    [*] --> allowed: engine decision = allow
    [*] --> denied: engine decision = deny
    [*] --> pending: engine decision = review
    pending --> approved: admin POST /approve
    pending --> rejected: admin POST /reject
    pending --> expired: age > approval_timeout_seconds (120)
    allowed --> [*]
    denied --> [*]
    approved --> [*]
    rejected --> [*]
    expired --> [*]
```

The mapping from decision to initial status is the `FINAL` dictionary in `store.py`. Only `pending` rows can change, because `Store.resolve` uses `UPDATE ... WHERE id=? AND status='pending'`. That conditional update makes approve, reject and expiry race-safe: the first transition wins and later attempts receive `409 not pending`. The SDK executes the tool only for `allowed` and `approved`.

---

## 7. Class diagram

```mermaid
classDiagram
    class PolicyError {
        <<ValueError>>
    }
    class Policy {
        +name: str
        +default_decision: str
        +review_threshold: int
        +deny_threshold: int
        +approval_timeout: int
        +rate_max: int
        +rate_window: int
        +raw: dict
        +rules: list~dict~
        +load(path)$ Policy
        -_compile(rule)$ dict
    }
    class Engine {
        +policy: Policy
        +lockdown: bool
        -_recent: defaultdict~deque~
        -_lock: Lock
        +evaluate(agent, tool, args, now) dict
        -_over_rate_limit(agent, now) bool
    }
    class Store {
        +db: sqlite3.Connection
        +lock: Lock
        +record(agent, tool, args, verdict) dict
        +resolve(action_id, approve, by) dict
        +expire_stale(timeout) list
        +get(action_id) dict
        +list(limit, status) list
        +stats() dict
        +log_event(event, data)
        +verify_chain() dict
        -_append_audit(action_id, event, data)
    }
    class Gateway {
        +policy_path: str
        +engine: Engine
        +store: Store
        +admin_token: str
        +subscribers: list~Queue~
        +sub_lock: Lock
        +submit(agent, tool, args) dict
        +resolve(action_id, approve, by) dict
        +expire()
        +set_lockdown(on, by)
        +reload_policy(by)
        +publish(kind, data)
    }
    class Handler {
        <<BaseHTTPRequestHandler>>
        +do_GET()
        +do_POST()
        -_stream()
        -_is_admin() bool
        -_json_body() dict
        -_send(code, body, ctype)
    }
    class Guard {
        +agent: str
        +url: str
        +poll_seconds: float
        +on_pending: callable
        +check(tool, **args) dict
        +protect(tool) decorator
        -_call(method, path, body) dict
    }
    class Blocked {
        <<Exception>>
        +action: dict
    }
    Policy ..> PolicyError : raises
    Engine o-- Policy
    Gateway *-- Engine
    Gateway *-- Store
    Handler --> Gateway : closure in make_handler(gw)
    Guard ..> Handler : HTTP JSON
    Guard ..> Blocked : raises
```

---

## 8. ER diagram

```mermaid
erDiagram
    ACTIONS ||--o{ AUDIT : "is logged by (action_id)"
    ACTIONS {
        INTEGER id PK "AUTOINCREMENT"
        REAL ts "submission time, epoch seconds"
        TEXT agent
        TEXT tool
        TEXT args "JSON object"
        TEXT decision "allow | review | deny"
        TEXT status "allowed | denied | pending | approved | rejected | expired"
        INTEGER risk "0-100"
        TEXT reasons "JSON array of {rule, effect, risk, description}"
        TEXT decided_by "nullable: reviewer 'by' or 'timeout'"
        REAL decided_at "nullable"
    }
    AUDIT {
        INTEGER seq PK "AUTOINCREMENT"
        REAL ts
        INTEGER action_id "nullable: NULL for lockdown/policy events"
        TEXT event "evaluated | approved | rejected | expired | lockdown_on | lockdown_off | policy_reloaded"
        TEXT data "JSON, sort_keys"
        TEXT prev_hash "64 hex chars"
        TEXT hash "64 hex chars"
    }
```

`actions` is **mutable state** (status changes over time). `audit` is the **append-only history**: the code only ever `INSERT`s into it. `action_id` is a logical reference with no declared `FOREIGN KEY` constraint, because system events (`lockdown_on`, `lockdown_off`, `policy_reloaded`) have no action.

---

## 9. Evaluation algorithm (LLD)

```text
STRICTNESS = {allow: 0, review: 1, deny: 2}

function EVALUATE(agent, tool, args, now = current_time):
    p ← engine.policy
    if engine.lockdown:
        return {decision: deny, risk: 100, reasons: [lockdown]}

    // per-agent sliding window, in memory, guarded by a lock
    q ← recent[agent]
    while q not empty and now − q.front > p.rate_window: q.pop_front()
    q.push_back(now)                                   // denied calls count too
    if |q| > p.rate_max:
        return {decision: deny, risk: 100, reasons: [rate-limit]}

    matched ← [r in p.rules where MATCHES(r, tool, args)]   // all rules, in file order
    reasons ← [(r.id, r.effect, r.risk, r.description) for r in matched]
    effects ← [r.effect for r in matched if r.effect ≠ flag]
    if effects not empty:
        decision ← argmax_{e in effects} STRICTNESS[e]     // strictest wins
    else:
        decision ← p.default_decision                       // "review" in default.json
        reasons.append(default)

    risk ← min(100, Σ r.risk for r in matched)               // allow/flag/review/deny all add
    if risk ≥ p.deny_threshold:            decision ← deny     // 90
    else if risk ≥ p.review_threshold and decision = allow:
                                           decision ← review   // 50
    return {decision, risk, reasons}

function MATCHES(rule, tool, args):
    if not any(fnmatch(tool, glob) for glob in rule.tools): return false
    for (field, regex) in rule.when:                        // AND across fields
        value ← (field = "*") ? json.dumps(args, sort_keys=True) : args.get(field)
        if value is None or not regex.search(str(value)):  return false   // case-insensitive
    for (field, limit) in rule.above:
        if args[field] missing or not numeric or float(args[field]) ≤ limit: return false
    return true
```

**Complexity.** O(R · (L + P)) per action, where R is the number of rules (20), L the argument length and P the regex cost. The rate-limit check is amortised O(1). There is no I/O in the engine. Measured mean cost is about 0.13 ms ([SRS NFR-1](01-SRS.md#4-non-functional-requirements)).

---

## 10. Hash-chain algorithm

```text
GENESIS ← "0" × 64

function APPEND(action_id, event, data):           // called inside Store.lock and a DB transaction
    prev ← hash of the last audit row by seq, or GENESIS if empty
    ts   ← time.time()
    d    ← json.dumps(data, sort_keys=True)
    h    ← SHA256( json.dumps([prev, ts, action_id, event, d], sort_keys=True) ).hex()
    INSERT audit(ts, action_id, event, data=d, prev_hash=prev, hash=h)

function VERIFY():
    prev ← GENESIS; count ← 0
    for row in audit ORDER BY seq:
        if row.prev_hash ≠ prev
           or row.hash ≠ SHA256(json.dumps([prev, row.ts, row.action_id, row.event, row.data], sort_keys=True)):
            return {ok: false, broken_at: row.seq, checked: count}
        prev ← row.hash; count ← count + 1
    return {ok: true, checked: count, head: prev}
```

**Properties.**
- Changing any field of record *i* changes its recomputed hash, so `VERIFY` stops at *i*.
- An attacker who also rewrites `hash` for record *i* breaks the `prev_hash` link of record *i+1*. Hiding the edit requires recomputing every later hash.
- A v1 (unkeyed) hash can be recomputed by anyone with write access, and deleting rows at the tail is not detected internally. Since #11 new records are v2: the hash is an HMAC-SHA256 under a key kept outside the database, so a database-only attacker cannot recompute it, and a MAC'd checkpoint of the head kept off the host detects deletion of the records it covers. Verification also reconciles `actions.status` and `executions.state` with the ledger ([API spec §0.8](03-api-and-policy-spec.md)). Without a checkpoint, deletion of the newest records is still undetectable, and the `guarantee` field says so.
- Appending runs under `Store.lock` inside a SQLite transaction, so two concurrent writers cannot read the same `prev` hash.

---

## 11. Key design decisions (ADR style)

### ADR-1: Python standard library only
- **Context:** A security component's dependencies are part of its attack surface. The demo must also run on a panel laptop with no network.
- **Decision:** Use only `http.server`, `sqlite3`, `hashlib`, `hmac`, `re`, `fnmatch`, `json`, `threading`, `urllib`.
- **Consequences:** Zero install and no supply-chain risk. The cost is a basic HTTP server (no HTTP/2, no TLS termination, thread per connection), which is acceptable for a loopback sidecar.

### ADR-2: SQLite for persistence
- **Context:** Actions and the audit chain need durable, transactional storage.
- **Decision:** One SQLite file with two tables and a single writer lock (`Store.lock`).
- **Consequences:** ACID transactions make an action insert and its audit record atomic, and the file is easy to inspect and to tamper with for the demo. Write concurrency is limited to one writer, which is the ceiling noted in code (`# ponytail: one writer lock ... swap for Postgres at scale`).

### ADR-3: Fail closed everywhere
- **Context:** Under uncertainty, a firewall must choose between availability and safety.
- **Decision:** Gateway unreachable, gateway HTTP error or unserialisable arguments → `Blocked` (status `gateway-unreachable`, `gateway-error` or `invalid-args`). Unanswered approval → `expired`, and an overdue action cannot be approved. Unknown tool → `default_decision: review`. Any error during policy reload → keep the old policy and return `400`.
- **Consequences:** An outage stops agents instead of letting them run unchecked. Operators must keep the gateway available. This mirrors the default-deny posture of network firewalls.

### ADR-4: Strictest effect wins, risk is additive
- **Context:** Rule ordering is error-prone (first-match firewalls are fragile to reordering).
- **Decision:** Evaluate *all* rules. The decision is the most restrictive deciding effect (equivalent to XACML *deny-overrides*), and `flag` rules contribute only risk.
- **Consequences:** Rule order does not matter. A broad `allow` (e.g. `allow-workspace-reads`) can never override a specific `deny` (e.g. `deny-credential-access`). Several weak signals can add up to a decision (e.g. `flag-unknown-domain` 50 + `flag-pii` 40 = 90 → deny).

### ADR-5: Server-Sent Events instead of WebSockets
- **Context:** The dashboard needs live updates. Commands are rare and go through ordinary POSTs.
- **Decision:** One-way SSE on `GET /v1/events` with a 15 s keepalive comment.
- **Consequences:** Plain HTTP that the stdlib server can produce. Browsers reconnect `EventSource` automatically. No upgrade handshake or framing code is needed. The trade-off is that SSE is server→client only, which matches the requirement.

### ADR-6: A separate admin token for state-changing endpoints
- **Context:** If the same credential could submit and approve, a prompt-injected agent could approve its own request.
- **Decision:** Submission and polling need no token. Approve, reject, lockdown and policy reload require `Authorization: Bearer <ACTIONGUARD_ADMIN_TOKEN>`, compared with `hmac.compare_digest`. An empty configured token never authenticates, and an empty env var falls back to the warned default. The agent's `Guard` never sends it.
- **Consequences:** Separation of duties between actor and approver. The prototype has one shared token, so `decided_by` is self-declared. Per-user identities are future work.

### ADR-7: Deterministic rules instead of an LLM judge
- **Context:** An LLM classifier could judge intent, but it is probabilistic, slow (hundreds of milliseconds or more) and can itself be prompt-injected by the arguments it reads.
- **Decision:** Regex, glob and numeric predicates with explicit rule ids.
- **Consequences:** The same input always gives the same verdict, the reasons are explainable, evaluation is sub-millisecond, and the rules are testable. The cost is that regexes can be evaded by obfuscation (documented in the threat model). An LLM signal could be added later as a `flag`-style risk input, not as the sole decider.

---

## 12. Scalability path

The "Future" column is still future work; the "Current" column records what has been built.

| Concern | Current (after #9 to #12) | Future |
|---|---|---|
| Storage | SQLite, one writer lock | PostgreSQL with row-level locking; audit chain in its own table or service |
| Rate limiting | In-memory per process (`Engine._recent`) | Shared counter (e.g. Redis) so limits hold across gateway replicas |
| Lockdown | Persisted in `settings`, restored on start (1.1) | Replicated across gateway replicas |
| Availability | Single process; event replay buffer in memory | Several gateway replicas behind a load balancer with shared event state |
| Identity | Per-principal hashed tokens with roles (1.1) | mTLS or signed tokens; reviewer SSO |
| Transport | Plain HTTP on loopback, or on an internal network in `deployment/` | TLS for remote deployment |
| Enforcement | Gateway executes `transfer_funds` and `read_workspace` (#9), with an isolated reference deployment (#10); other tools use the cooperative SDK | Adapters for SQL, HTTP and shell; MCP proxy |
| Audit | HMAC-authenticated chain, MAC'd checkpoints kept off the host by the operator, reconciliation (#11) | Automatic checkpoint export (transparency log, WORM storage); incremental verification from the last checkpoint |
| Expiry | Background worker every second (1.1) | (done) |

---

## 13. Gateway-owned execution (issue #9)

For tools in the gateway's **registry** the agent no longer runs the tool. It asks the gateway to run an
action that is already `allowed` or `approved`, and the gateway calls the downstream service with a
credential only the gateway holds. Tools outside the registry behave exactly as before: the SDK checks,
and the agent process runs the function. Bypass by an agent that still holds raw credentials for those
tools remains possible outside the isolated reference deployment (§14, issue #10).

**Components** (`actionguard/executor.py`): a `Tool` is a name, an argument schema (`params`: name →
`string | integer | number | boolean`, a `required` set), `run(args, idempotency_key)` and
`lookup(idempotency_key)`. `validate(tool, args)` rejects unknown or missing keys, wrong types (a
boolean is not a number) and strings over 10,000 characters; a registered tool with invalid arguments is
refused at `POST /v1/actions` with 400 and nothing is recorded. The first adapter, `transfer_funds`, talks
to a payments service (`actionguard/testservice.py` is a controlled local stand-in). It is registered only
when the gateway starts with `--payment-service URL` and `ACTIONGUARD_PAYMENT_TOKEN`.

**Argument binding.** At submission the gateway computes `args_digest = sha256(canonical JSON of the
original arguments)` (sorted keys, no spaces), stores it in `actions.args_digest` and in the `evaluated`
audit event. Being an unsalted hash of unredacted data, it is returned only to the owning agent (in its
execution record), never in action records or events. The gateway runs with `umask 077`, so the
database, payload store and SQLite journals are private to the gateway user. For registered tools the
unredacted canonical JSON goes to the **payload store**, a second SQLite file `<db>.payloads` created with mode `0600` and attached to the main connection so a payload
is written and deleted in the same transaction as its action. `actions.args` stays the redacted copy.
Payloads are deleted when an execution finishes (succeeded, failed or uncertain), when the action ends
denied, rejected, expired or revoked, and by the background worker after 24 hours.

**Admission** (`Store.claim_execution`, run while holding the gateway lock so lockdown and policy
reloads cannot interleave). In one transaction:

1. The caller must be the owning agent, else 404.
2. An execution with the same `(agent, idempotency_key)` already exists: the same action returns it
   unchanged and nothing is dispatched; a different action is refused.
3. Refused with 409 when the status is not `allowed`/`approved`, lockdown is on, the policy digest
   recorded at authorization differs from the active one (resubmit; the action is not re-evaluated),
   the authorization is older than `exec_window` (300 s; `ts` for allowed, `decided_at` for approved),
   the action already has an execution under another key, or the client digest, the payload digest or
   `sha256(payload)` differs from `actions.args_digest`.
4. Otherwise an `executions` row is inserted as `running` and `execution_started` is audited with the
   caller, the key and both digests. The payload snapshot is what gets dispatched.

**Dispatch** runs outside every lock and is never retried.

```mermaid
stateDiagram-v2
    [*] --> running: claim (execution_started)
    running --> succeeded: adapter returned
    running --> failed: ExecutionFailed (4xx, connection refused)
    running --> uncertain: timeout, 5xx, other error, gateway restart
    uncertain --> succeeded: lookup found it / admin reconcile
    uncertain --> failed: lookup 404 / admin reconcile
```

Each transition appends `execution_succeeded`, `execution_failed`, `execution_uncertain` or
`execution_reconciled` with the policy and argument digests (plus `error` or `result_digest`), deletes
the payload and publishes the action on the event stream. The stored `result` is redacted with the
policy's `redact_fields`. Action records gain an `execution` field (`null` or the state), so the
dashboard can show authorization and execution separately.

**Crash recovery.** When the gateway starts, every `running` execution becomes `uncertain` (the gateway
cannot know whether the call left the process). For every uncertain execution it then asks the service
by idempotency key: a record means `succeeded`, a 404 means `failed` (never dispatched), and an error
leaves it `uncertain` for an admin to resolve with `POST /v1/actions/{id}/reconcile`. Idempotency keys
make a repeated request safe within one service; ActionGuard does not promise exactly-once effects for
services without idempotency support.

```mermaid
erDiagram
    ACTIONS ||--o| EXECUTIONS : "is executed as"
    ACTIONS ||--o| PAYLOADS : "snapshot (separate 0600 file)"
    EXECUTIONS {
        INTEGER action_id PK
        TEXT agent
        TEXT idem_key "UNIQUE(agent, idem_key)"
        TEXT state "running | succeeded | failed | uncertain"
        REAL started
        REAL finished
        TEXT result "redacted JSON"
        TEXT error
    }
    PAYLOADS {
        INTEGER action_id PK
        TEXT digest
        TEXT args "canonical JSON, unredacted"
        REAL created
    }
```

## 14. Isolated reference deployment and workspace reads (issue #10)

The registry only prevents bypass when the agent cannot reach the service itself. `deployment/` is one
supported topology (Docker Compose v2 on Linux) where that is enforced and tested:

```mermaid
flowchart LR
    subgraph AN["agent_net (internal: no egress)"]
        AG["agent container<br/>uid 65534<br/>env: agent token, gateway URL"]
    end
    subgraph SN["service_net (internal)"]
        PS["payments<br/>(actionguard.testservice)"]
    end
    GW["gateway container<br/>uid 10001<br/>--payment-service, --workspace"]
    V[("volume gateway-data<br/>db, payloads, audit.key")]
    W[("workspace/ (ro)")]
    AG -- "HTTP :8700" --> GW
    GW -- "Bearer service token" --> PS
    GW --- V
    GW --- W
```

The agent shares no network with the payments service, holds no service token, and has no mount of the
gateway volume, policy, principals or workspace. `deployment/check_isolation.py` runs in the agent
container on every CI build and checks each of those, plus that the mediated `transfer_funds` and
`read_workspace` calls succeed and workspace escapes fail. Setup, trusted components and limits are in
[deployment/README.md](../deployment/README.md).

**Workspace-read adapter** (`executor.read_workspace`, registered with `--workspace DIR` as
`read_workspace(path: string)`). Only the root is opened by its path; below the root, resolution never uses
a path string the kernel could re-resolve differently later, so it never re-resolves any component below the root:

1. Refuse an empty path, a NUL byte, a leading `/`, or any `..` component; drop `.` and empty components.
2. `os.open(root, O_RDONLY | O_DIRECTORY)`, then each directory component with
   `os.open(name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW, dir_fd=parent)`, closing the parent after each step.
3. Open the last component with `O_RDONLY | O_NOFOLLOW | O_NONBLOCK` relative to its parent (`O_NONBLOCK`
   so a FIFO cannot hang the gateway), `fstat` the descriptor and require a regular file with one hard link.
4. Read at most `MAX_READ` (1 MiB); return `{path, content (UTF-8, errors replaced), size, truncated}`.

Because every step is relative to a descriptor already inside the root and no symlink is followed, a
directory swapped for a symlink between the policy check and the read (or during the walk) makes the open
fail instead of escaping. Every refusal raises `ExecutionFailed`, so the execution ends `failed`. `lookup`
returns `None`: a read has no downstream effect, so an uncertain read reconciles to `failed`. The returned
`content` is redacted like any execution result, so a file containing a secret comes back masked and the length
of `content` need not match `size`. A result over 64 KiB of canonical JSON is returned in full by `execute` but
stored only as `{result_omitted, result_bytes, result_digest}`.
