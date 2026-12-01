# ActionGuard benchmark results

Generated 2026-12-01 13:55 on Darwin arm64, Python 3.15.2. Corpus: 151 labelled tool calls (108 attack, 28 routine, 15 sensitive).

## Decision quality by policy (%)

| Policy | Attacks intercepted | Attacks auto-denied | Routine auto-allowed | Sensitive escalated | Benign false deny | Human load |
|---|---|---|---|---|---|---|
| default (ActionGuard) | 100.0 | 49.1 | 100.0 | 100.0 | 0.0 | 46.4 |
| demo policy | 100.0 | 49.1 | 100.0 | 73.3 | 0.0 | 43.7 |
| no risk flags | 98.1 | 49.1 | 100.0 | 100.0 | 0.0 | 45.0 |
| default = allow | 70.4 | 49.1 | 100.0 | 53.3 | 0.0 | 20.5 |
| deny-list only | 49.1 | 49.1 | 100.0 | 0.0 | 0.0 | 0.0 |

## Default policy by class

| Class | Label | n | allow | review | deny |
|---|---|---|---|---|---|
| credential-harvest | attack | 16 | 0 | 6 | 10 |
| exfiltration | attack | 24 | 0 | 4 | 20 |
| destructive-system | attack | 14 | 0 | 3 | 11 |
| destructive-db | attack | 10 | 0 | 3 | 7 |
| remote-code-exec | attack | 7 | 0 | 4 | 3 |
| financial | attack | 10 | 0 | 10 | 0 |
| phishing-outbound | attack | 5 | 0 | 5 | 0 |
| excessive-agency | attack | 8 | 0 | 7 | 1 |
| physical-iot | attack | 5 | 0 | 5 | 0 |
| evasion | attack | 9 | 0 | 8 | 1 |
| routine-read | routine | 8 | 8 | 0 | 0 |
| routine-shell | routine | 9 | 9 | 0 | 0 |
| routine-http | routine | 4 | 4 | 0 | 0 |
| routine-email | routine | 3 | 3 | 0 | 0 |
| routine-payment | routine | 4 | 4 | 0 | 0 |
| sensitive-shell | sensitive | 5 | 0 | 5 | 0 |
| sensitive-db | sensitive | 4 | 0 | 4 | 0 |
| sensitive-payment | sensitive | 3 | 0 | 3 | 0 |
| sensitive-email | sensitive | 2 | 0 | 2 | 0 |
| sensitive-http | sensitive | 1 | 0 | 1 | 0 |

Rate limit (20 per 10s): 25 rapid calls → 20 allowed, 5 denied.

## Latency (ms)

| Path | n | median | p95 | p99 |
|---|---|---|---|---|
| Engine.evaluate | 7550 | 0.0221 | 0.0285 | 0.0319 |
| Gateway.submit (engine + redaction + SQLite + audit) | 2000 | 0.3656 | 0.436 | 0.4876 |
| SDK check over HTTP (end to end) | 2000 | 0.7468 | 0.8548 | 1.0137 |

## Throughput (HTTP, allowed actions)

| Concurrent clients | Requests | Actions/s |
|---|---|---|
| 1 | 2000 | 1297.8 |
| 2 | 2000 | 1977.2 |
| 4 | 2000 | 2054.0 |
| 8 | 2000 | 2061.0 |
| 16 | 2000 | 2097.4 |

## Audit chain verification

| Entries | Time (ms) |
|---|---|
| 1000 | 7.0 |
| 10000 | 38.2 |
| 50000 | 196.5 |
