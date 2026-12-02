# ActionGuard: presentation and viva prep

Everything here matches the code on `harden/p1` (PR #20) and the numbers in `eval/results/results.md`. If a panel member asks for a number, quote it from this sheet.

## 1. The one-minute pitch (learn this by heart)

> AI agents now run shell commands, query databases, send email and move money. Most defences try to stop the model from being fooled. That fails often: on AgentDojo the strongest attack fools GPT-4o about 58% of the time. ActionGuard assumes the model *will* be fooled and limits the damage. Every tool call goes to a gateway first. A declarative policy and a risk score decide allow, deny, or hold for a human. A kill switch and a rate limit sit in front, and every decision goes into a hash-chained audit log. On 151 labelled tool calls it intercepted all 108 attacks and denied no benign call, at about 0.75 ms per check.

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
| Engine latency | 0.022 ms median | same |
| End-to-end SDK check over HTTP | 0.75 ms median, 1.01 ms p99 | same |
| Throughput | ~2,000 checked actions/s (flat from 2 to 16 clients) | same |
| Chain verification | 7 ms / 1k entries, 197 ms / 50k entries | same |
| Tests | 69 (16 original + 52 hardening and review regressions + 1 optional smoke), CI on Python 3.10-3.13 | `tests/`, `.github/workflows/ci.yml` |
| Default policy | 19 rules, `default_decision: review`, review ≥ 50 risk, deny ≥ 90 | `actionguard/policies/default.json` |
| Rate limit | 20 actions / 10 s per principal | same |
| Approval timeout | 120 s, then `expired` (= denied) | same |
| Code size | ~970 lines of Python in `actionguard/` + a 314-line dashboard | `wc -l` |
| Published context | InjecAgent: GPT-4 (ReAct) fooled 24% base / 47% enhanced. AgentDojo: ~58% for the strongest attack on GPT-4o | papers, report Ch. 2 |

## 3. Suggested 15-minute talk plan (5 speakers)

Fill in names once the slot length is announced. The deck has 30 slides, each with speaker notes; the demo is the centrepiece.

| Time | Slides | Speaker | Content |
|---|---|---|---|
| 0:00-2:00 | 1-6 | `[speaker 1]` | Title, agenda, problem, real incidents, the gap |
| 2:00-4:30 | 7-12 | `[speaker 2]` | Objectives, solution picture, architecture, request lifecycle, policy engine, key features |
| 4:30-9:00 | 13-18 + live demo | `[speaker 3]` | Tech stack, modules, **live demo** (runbook below), dashboard, audit, hardening |
| 9:00-12:00 | 19-22 | `[speaker 4]` | Testing, benchmark, per-class verdicts, security analysis |
| 12:00-14:00 | 23-26 | `[speaker 5]` | Market, competitors, business model, standards (cut first if short on time) |
| 14:00-15:00 | 27-30 | `[speaker 1]` | Future scope, conclusion, references, thank you |

If the slot is 10 minutes, skip the four market slides and shorten the demo to scenarios 2, 4 and the tamper step.

## 4. Live demo runbook

### Before the panel (T-30 min)

```bash
cd ActionGuard
git checkout harden/p1           # or main once PR #20 is merged
lsof -ti tcp:8700 | xargs kill   # free the port
rm -f actionguard.db             # fresh DB, so the tamper hits entry #6
python3 -m unittest discover -s tests   # expect: Ran 69 tests ... OK (skipped=1)
python3 -m actionguard --demo    # terminal 1
```

- Browser: `http://127.0.0.1:8700/`, sign in with `demo-admin-token`. The dot next to "live" turns green.
- Terminal 2: font size ≥ 18 pt, `clear`.
- Fallback recording: `presentation/ActionGuard_Demo_Backup.mp4` (74 s): dashboard plus the agent terminal, all six scenarios, then verify → tamper → "TAMPERING DETECTED at entry #6". Copy it to the laptop's desktop too.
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
| 7 | **Verify audit chain** → intact. `python3 demo/tamper.py` → **Verify** again | "An insider edits the database directly. The chain breaks at exactly entry 6." |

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
8. **Why regular expressions? Aren't they easy to evade?** Yes, and we measured it: 8 of 9 obfuscated attacks matched no deny rule. They were still intercepted because the allow rules are narrow and anchored, so anything unrecognised goes to review. Parsing shell and SQL into syntax trees is future work.
9. **Why SQLite and the Python standard library?** Zero dependencies, easy to audit and install, and enough for a single host: about 2,000 checked actions per second. For multiple gateways we'd move to Postgres and Redis.
10. **How does the hash chain work?** Each audit row stores `SHA-256(prev_hash, ts, action_id, event, data)`. Verification recomputes every link from a genesis of 64 zeros. Changing any past row breaks every link after it.
11. **Can an insider defeat it?** Someone who can write the database can recompute the whole chain or delete the newest rows. We say so in the threat model. The fix (issue #11) is an HMAC key held outside the database plus exported checkpoints of the head hash, as in Schneier and Kelsey's secure audit logs.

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

20. **Can't the agent just bypass the SDK?** If it has raw credentials or a shell, yes. The SDK is cooperative, and we say so. Issues #9 and #10 move execution into the gateway and isolate the agent so the gateway is its only route to the tools.
21. **Isn't 100% interception suspicious?** It is an upper bound. We wrote both the corpus and the policy. The more honest number is the evasion class (deny rules caught 1 of 9), and the ablation, which shows the default carries much of the result.
22. **Isn't 46% human load too high?** For this corpus, which is 72% attacks. Real traffic is mostly routine, which the policy allows. Tuning allow rules to the real workload is part of deployment, and reviewer fatigue is a stated limitation.
23. **Did you test with a real LLM?** `demo/claude_agent.py` runs Claude with the same guarded tools and walks into the poisoned page. It's non-deterministic, so it's a demo, not a measurement. A full AgentDojo/InjecAgent run with live models is future work.
24. **How does latency compare with the agent itself?** 0.75 ms per check against hundreds of milliseconds or more per LLM step. Negligible.
25. **What is the time complexity?** Evaluation is linear in the number of rules times the regex work on the argument text. Verification is linear in the ledger size.

**Process**

26. **Which SDLC model?** Iterative and incremental: engine first (riskiest), then store, gateway and SDK, then dashboard and demo, then hardening. Each increment ended with something runnable for a review.
27. **What did you change after Review 3?** We reviewed our own code, filed 12 issues, and closed the 8 high-priority ones with 42 regression tests and CI. An independent review of that pull request found ten smaller defects, which we fixed with ten more tests before merging. The other 4 are the future-work list.
28. **Who did what?** `[fill in per member before the viva]`

## 6. Before submission checklist

- [ ] Supervisor name and designation in `report/main.tex` (title page, certificate, acknowledgement) and on slide 1 (`Guide: <Guide Name>` in `presentation/build_deck.js`)
- [ ] Team contributions table in `report/chapters/appendices.tex` (Appendix D)
- [ ] If the department sends an official LaTeX template, move `report/chapters/*.tex`, `references.bib` and `figures/` into it
- [ ] Rebuild: `cd report && tectonic main.tex`; `cd presentation && node build_deck.js`
- [ ] Print, sign the certificate and declaration, scan, and submit via the Google Form from the department's email
- [x] Merge PR #20 (merged 2026-12-01 as `7a36e4a`)
- [x] Backup demo recording: `presentation/ActionGuard_Demo_Backup.mp4`
