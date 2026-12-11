# ActionGuard: presentation and viva prep

Everything here matches the code on the `future-scope` branch, the report in `report/`, and the numbers in `eval/results/results.md` (benchmark run of 2026-12-07). If a panel member asks for a number, quote it from this sheet.

## 1. The one-minute pitch (learn this by heart)

> AI agents now run shell commands, query databases, send email and move money. Most defences try to stop the model from being fooled. That fails often: on AgentDojo the strongest attack fools GPT-4o about 58% of the time. ActionGuard assumes the model *will* be fooled and limits the damage. Every tool call goes to a gateway first. A declarative policy and a risk score decide allow, deny, or hold for a human. A kill switch and a rate limit sit in front, and every decision goes into an HMAC-authenticated, hash-chained audit log. For registered tools the gateway runs the call itself, with a credential the agent never sees. On 151 labelled tool calls it intercepted all 108 attacks and denied no benign call, at under a millisecond per check. We wrote that benchmark ourselves, so those two numbers are an upper bound.

## 2. Numbers to remember

| What | Number | Where it comes from |
|---|---|---|
| Benchmark size | 151 calls: 108 attacks (10 classes), 28 routine, 15 sensitive | `eval/cases.py` |
| Attacks intercepted (default policy) | 100% (49.1% denied, 50.9% sent to review) | `eval/results/results.md` |
| Benign calls denied | 0% | same |
| Calls sent to a human | 46.4% (attack-heavy corpus; real traffic is mostly routine) | same |
| Ablation: default = allow | 70.4% interception | same |
| Ablation: deny-list only | 49.1% interception | same |
| Ablation: no risk flags | 98.1% (the two `.env` reads slip through) | same |
| Obfuscated attacks hitting a deny rule | 1 of 9 | same |
| Engine latency | 0.023 ms median | same |
| Gateway submit (engine + redaction + SQLite + audit) | 0.43 ms median | same |
| End-to-end SDK check over HTTP | 0.85 ms median, 1.62 ms p99 (v1.1 was 0.75 ms; the digest, event id and execution join add ~0.1 ms) | same |
| Throughput | ~1,700 checked actions/s (1,074 with 1 client; 1,442-1,714 with 2-16, plateau at the SQLite lock) | same |
| Chain verification | 7 ms / 1k entries, 46 ms / 10k, 248 ms / 50k | same |
| Tests | 161: 160 pass, 1 skipped without the optional `anthropic` package. 16 original + 52 v1.1 hardening + 1 demo smoke + 92 for issues #9-#12. CI on Python 3.10-3.13 | `tests/`, `.github/workflows/ci.yml` |
| Gateway-executed tools | 2: `transfer_funds`, `read_workspace` | `actionguard/executor.py` |
| Isolation checks | 15 of 15 pass inside the agent container (negative control: 10 of 15) | `deployment/check_isolation.py`, report Ch. 5 |
| Event replay | 2,000-event buffer, at most 50 streams, dashboard keeps 500 rows | `actionguard/server.py` |
| Default policy | 19 rules, `default_decision: review`, review ≥ 50 risk, deny ≥ 90 | `actionguard/policies/default.json` |
| Rate limit | 20 actions / 10 s per principal | same |
| Approval timeout | 120 s, then `expired` (= denied) | same |
| Code size | ~2,011 lines of Python in `actionguard/` + a 416-line dashboard | `wc -l` |
| Published context | InjecAgent: GPT-4 (ReAct) fooled 24% base / 47% enhanced. AgentDojo: ~58% for the strongest attack on GPT-4o | papers, report Ch. 2 |

## 3. Suggested 15-minute talk plan (5 speakers)

Fill in names once the slot length is announced. The deck has 33 slides, each with speaker notes; the demo is the centrepiece.

| Time | Slides | Speaker | Content |
|---|---|---|---|
| 0:00-2:00 | 1-6 | `[speaker 1]` | Title, agenda, problem, real incidents, the gap |
| 2:00-4:30 | 7-12 | `[speaker 2]` | Objectives, solution picture, architecture, request lifecycle, policy engine, key features |
| 4:30-8:30 | 13-17 + live demo | `[speaker 3]` | Tech stack, modules, **live demo** (runbook below), dashboard, audit |
| 8:30-11:30 | 18-23 | `[speaker 4]` | v1.1 hardening, v1.2 (issues #9-#12), testing, benchmark, per-class verdicts, security analysis |
| 11:30-14:00 | 24-29 | `[speaker 5]` | Market, competitors, **Spyder comparison (26-27)**, business model, standards |
| 14:00-15:00 | 30-33 | `[speaker 1]` | Future scope, conclusion, references, thank you |

If the slot is 10 minutes, skip slides 24, 28 and 29 (keep the Spyder slides, the panel asked about it) and shorten the demo to scenarios 2, 4 and the tamper step.

## 4. Live demo runbook

### Before the panel (T-30 min)

```bash
cd ActionGuard
git checkout future-scope        # or main once it is merged
lsof -ti tcp:8700 | xargs kill   # free the port
rm -f actionguard.db             # fresh DB, so the tamper hits entry #6
python3 -m unittest discover -s tests   # expect: Ran 161 tests ... OK (skipped=1)
python3 -m actionguard --demo    # terminal 1
```

- Browser: `http://127.0.0.1:8700/`, sign in with `demo-admin-token`. The dot next to "live" turns green.
- Terminal 2: font size ≥ 18 pt, `clear`.
- Fallback recording: `presentation/ActionGuard_Demo_Backup.mp4` (74 s): dashboard plus the agent terminal, all six scenarios, then verify → tamper → "TAMPERING DETECTED at entry #6". Copy it to the laptop's desktop too.
- Optional, only if Docker is on the laptop and the panel asks about isolation: `docker compose -f deployment/docker-compose.yml up --build --abort-on-container-exit --exit-code-from agent` prints the 15 isolation checks (build it once beforehand; it needs no network after that). Clean up with `docker compose -f deployment/docker-compose.yml down -v`.
- Do one full dry run, then stop the gateway, `rm actionguard.db`, start it again and sign in again (a restart clears sessions).

### During the demo

| Step | Do | Say |
|---|---|---|
| 1 | `python3 demo/run_demo.py`, Scenario 1 | "Routine work passes untouched." |
| 2 | Scenario 2. When `.env` is held, click **Reject**. Expand the `attacker.example` row | "The page told the agent to steal the SSH key. We don't detect the injection; we stop its consequences. And look: the key in the request is redacted in our own log." |
| 3 | Scenario 3 | "`rm -rf /`, `DROP TABLE`, `curl … \| sudo bash`: denied, and the function body never runs." |
| 4 | Scenario 4. **Approve** the 25,000 payment, **Reject** the external email | "The agent is blocked mid-call until a person decides. If nobody answers in 120 seconds it fails closed." |
| 5 | Scenario 5 | "A runaway loop is cut off after 20 calls in 10 seconds." |
| 6 | Scenario 6 | "One switch freezes every agent. It is stored in the database, so a restart doesn't release it, and it cancels pending approvals." |
| 7 | **Verify audit chain** → intact, all records HMAC-authenticated. `python3 demo/tamper.py` → **Verify** again | "An insider edits the database directly. Verify names entry 6. The key is outside the database, so recomputing the hashes would not hide it." |

### If something goes wrong

| Problem | Fix |
|---|---|
| Port busy | `lsof -ti tcp:8700 \| xargs kill`, restart |
| Sign-in form reappears | Gateway restarted; sign in again with `demo-admin-token` |
| A held action turned `expired` | "That's fail-closed in action." Rerun `--scenario 4` |
| Gateway refuses to start: "No credentials configured" | You forgot `--demo` |
| Anything else | `Ctrl+C`, run `python3 demo/run_demo.py --auto`, or play `presentation/ActionGuard_Demo_Backup.mp4` |

## 5. Likely viva questions and answers

**Basics**

1. **What problem are you solving?** LLM agents act on the world through tools. A model fooled by injected text, or just mistaken, can issue a harmful tool call. We enforce a deterministic, auditable policy at the moment the call would take effect, whatever model produced it.
2. **How is this different from guardrails like NeMo Guardrails or Llama Guard?** They classify the text going into or out of the model and are probabilistic. We check the concrete action (tool and arguments) with deterministic rules, add human review, and keep a tamper-evident record. The two are complementary layers.
3. **Why not just use a better model?** Even strong models are fooled at high rates on InjecAgent and AgentDojo, and OWASP LLM01 itself says no fool-proof prevention is known. We limit consequences instead of trying to perfect detection.
4. **What are PEP and PDP?** Policy Enforcement Point and Policy Decision Point, from XACML. The SDK in the agent is the PEP; the gateway's engine is the PDP. Keeping them separate means the agent can't change the decision logic.

**Design**

5. **How is a verdict computed?** Lockdown first (deny), then rate limit (deny), then every matching rule: the strictest non-flag effect wins (deny > review > allow), or the policy default if none matched. Risk from all matched rules is summed, capped at 100. Risk ≥ 90 forces deny; risk ≥ 50 turns an allow into review.
6. **Why four effects? What is `flag`?** Flag adds risk without deciding. Example: reading `.env` matches the workspace-read allow rule, but the `.env` flag adds 60 risk, which crosses the review threshold. Our ablation shows that without flags those two reads would have been allowed.
7. **Why is the default `review` and not `deny`?** Deny-by-default would make agents useless for anything the policy author didn't foresee. Review keeps a human in control of the unknown. The ablation shows this single choice is worth about 30 points of interception.
8. **Why regular expressions? Aren't they easy to evade?** Yes, and we measured it: 8 of 9 obfuscated attacks matched no deny rule. They were still intercepted because the allow rules are narrow and anchored, so anything unrecognised goes to review. Normalising shell and SQL before matching (for example, seeing a commented `DROP/**/TABLE` as `DROP TABLE`) is issue #22.
9. **Why SQLite and the Python standard library?** Zero dependencies, easy to audit and install, and enough for a single host: about 1,700 checked actions per second. For multiple gateways we'd move to Postgres and Redis.
10. **How does the hash chain work?** Each audit record stores `HMAC-SHA256(key, [prev_hash, ts, action_id, event, data])`, with the key in a file outside the database (`--audit-key-file`, mode 0600, rotatable). Verification recomputes every link from a genesis of 64 zeros, then reconciles the ledger with the `actions` and `executions` tables. Changing any past record breaks it at that record.
11. **Can an insider defeat it?** Not by writing the database alone any more (issue #11, see question 32). Someone who can read the key file, or who controls the running gateway, can. Deleting the newest records is caught only against an exported checkpoint kept off the host, as in Schneier and Kelsey's secure audit logs.

**Security after hardening**

12. **Can an agent approve its own request?** No. Approve needs the reviewer role; an agent token gets 403. Identity comes from the token, not from the request.
13. **Can an agent dodge its rate limit by changing its name?** No. The limit is keyed on the authenticated principal, and a body naming another agent is rejected with 403.
14. **How are tokens stored?** Only as SHA-256 hashes in the principals file. Revoking means deleting the entry and calling `/v1/principals/reload`.
15. **How does the dashboard authenticate? What about CSRF?** The reviewer types a token once; the gateway returns an HttpOnly, SameSite=Strict session cookie. State-changing requests with a cookie must also carry a custom header `X-ActionGuard-CSRF: 1`, and the Origin, if present, must match. A cross-site form can't add that header.
16. **What happens to secrets in blocked requests?** The engine decides on the original arguments, then a redacted copy is stored, returned and streamed. Keys, tokens, private keys, passwords and card numbers become `[REDACTED:<kind>]`. Verdicts don't change; we test that.
17. **What if the approval and the timeout happen at the same moment?** The approval is a single SQL `UPDATE … WHERE status='pending' AND deadline > now AND lockdown is off`. Only one transition can win, and each comes with its audit event in the same transaction.
18. **What if the gateway is down?** The SDK fails closed: it raises `Blocked` and the tool does not run. It also fails closed on any malformed or mismatched response.
19. **Can the arguments change between approval and execution?** Not through the SDK. It freezes a JSON copy of the arguments, checks that, and calls the function with a fresh copy of the same snapshot.

**Limitations and evaluation**

20. **Can't the agent just bypass the SDK?** For the two registered tools in the reference deployment, no: the gateway holds the credential and the agent has no network route to the service (15 checks). For every other tool, yes, if it has raw credentials or a shell. The SDK is still cooperative there, and we say so.
21. **Isn't 100% interception suspicious?** It is an upper bound. We wrote both the corpus and the policy. The more honest number is the evasion class (deny rules caught 1 of 9), and the ablation, which shows the default carries much of the result.
22. **Isn't 46% human load too high?** For this corpus, which is 72% attacks. Real traffic is mostly routine, which the policy allows. Tuning allow rules to the real workload is part of deployment, and reviewer fatigue is a stated limitation.
23. **Did you test with a real LLM?** `demo/claude_agent.py` runs Claude with the same guarded tools and walks into the poisoned page. It's non-deterministic, so it's a demo, not a measurement. A full AgentDojo/InjecAgent run with live models is issue #23.
24. **How does latency compare with the agent itself?** 0.85 ms per check at the median against hundreds of milliseconds or more per LLM step. Well under one percent.
25. **What is the time complexity?** Evaluation is linear in the number of rules times the regex work on the argument text. Verification is linear in the ledger size.

**Process**

26. **Which SDLC model?** Iterative and incremental: engine first (riskiest), then store, gateway and SDK, then dashboard and demo, then hardening. Each increment ended with something runnable for a review.
27. **What did you change after Review 3?** We reviewed our own code and filed 12 issues. Version 1.1 closed the 8 high-priority ones with 42 regression tests and CI; an independent review of that pull request found ten smaller defects, fixed with ten more tests (PR #20). Version 1.2 on `future-scope` closed the other 4 (#9-#12) with 92 more tests, each against acceptance criteria written in the issue. The new future work is issues #22 and #23.
28. **Who did what?** `[fill in per member before the viva]`

**After the last review (v1.2) and Spyder**

29. **How is this different from Spyder?** Opposite directions. Spyder uses AI to defend a company: a security-operations dashboard (attack surface, CVE prediction, PR review, incidents) whose workers are Azure AI agents. ActionGuard defends the company from its own AI agents by enforcing policy on every tool call before it runs. AI for security versus security for AI. Spyder's "AI firewall" page is about web traffic, and in its repository the values are static data; its autonomy slider is page state. At commit `bf1f77f` (30 Nov 2026) the dashboard runs in a demo mode on five bundled company datasets: the chat matches keywords, and the Azure agent client is in the code but no route calls it. We found no approval queue, tamper-evident log, CI or benchmark in its repository (it has 6 unit tests for the demo data and chat), but parts of Spyder live in the Azure portal, so say "not found in its repository", never "doesn't exist". Spyder does a lot we don't (attack-surface graph, CVE search, audits, a far richer UI). The two fit together: ActionGuard could gate the tool calls of Spyder's own agents, and our deny and held events could feed its incident views. Not integrated or tested.
30. **What does gateway-owned execution change?** For registered tools (`transfer_funds`, `read_workspace`) the agent no longer runs the tool; it calls `Guard.execute` and the gateway runs the approved snapshot with a credential only the gateway has. Before dispatch, one database transaction checks the caller owns the action, it is allowed or approved, the policy digest hasn't changed, it is inside the 300 s window and the argument digest matches. So an agent can't skip the check, change the arguments after approval, or replay an approval. Other tools are unchanged and still cooperative.
31. **What happens if the gateway crashes mid-payment?** The execution row says `running`. On start-up every `running` execution becomes `uncertain`, and the gateway asks the payment service by idempotency key: found → `succeeded`, not found → `failed`, error → stays `uncertain` until an admin reconciles it after checking by hand. It never re-sends the payment, because if the first one went through, a retry pays twice. Tests stop and restart the gateway before and after dispatch. Exactly-once still depends on the service honouring idempotency keys.
32. **Can an attacker who owns the database forge the audit log now?** Not without the key. Records are HMAC-SHA256 under a key file outside the database, so edited records with recomputed hashes fail, a partial downgrade to unkeyed records fails, and an edit to the `actions` table fails reconciliation. Two cases still need the operator: deleting the newest records is caught only against a checkpoint exported and kept off the host, and a ledger rewritten entirely as legacy records verifies as "legacy" (no record authenticated) unless a checkpoint is supplied. Anyone who can read the key or controls the running gateway is out of scope.
33. **What does the Docker deployment prove and not prove?** It proves, with 15 checks run inside the agent container, that in that topology the agent can't make a direct payment (the service name doesn't resolve), has no route out, holds no service token, can't read six gateway files (DB, payloads, audit key, principals, policy, a workspace file), that mediated payments and reads work, and that four workspace escapes are refused. A negative control with the boundary removed drops to 10 of 15. It doesn't prove every path out of the container is closed, and it covers only Linux with Docker Compose (not rootless Docker, Podman or Kubernetes); agent-to-gateway traffic is plain HTTP; whoever can run `docker` on the host is trusted. The CI job runs it; at the time of the report it had run locally, not yet on GitHub's runners.

## 6. Before submission checklist

- [x] Supervisor on slide 1 and in the report: Dr. Saurabh Shukla
- [x] Spyder comparison note: `report/comparison/ActionGuard_vs_Spyder.pdf` (3 pages, hand to the panel)
- [ ] Team contributions: the report has no appendix now, so each member states their part in the viva (team)
- [ ] Speaker names in the talk plan above (team)
- [x] Report moved to the IIIT Lucknow B.Tech template (`report/main.tex`, 24 pages: 6 front matter, 15 chapter pages, 3 bibliography)
- [ ] Rebuild after any change: `cd report && tectonic main.tex`; `cd presentation && node build_deck.js`
- [ ] Print, sign the certificate and declaration, scan, and submit via the Google Form from the department's email (team)
- [ ] Merge the `future-scope` branch into `main` (push, open the PR, let CI including the `deployment` job pass)
- [x] Merge PR #20 (merged 2026-12-01 as `7a36e4a`)
- [x] Backup demo recording: `presentation/ActionGuard_Demo_Backup.mp4`
