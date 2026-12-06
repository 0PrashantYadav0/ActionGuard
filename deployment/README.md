# Isolated reference deployment (issue #10)

Gateway-owned execution (#9) only stops bypass if the agent cannot reach the protected service, hold its
credential, or read the gateway's files. This directory is one tested deployment where that holds.

**Supported platform: Docker Compose v2 on Linux** (Docker Engine with the compose plugin). It also runs
under Docker Desktop or colima on macOS, but only Linux is supported and tested in CI.

## Run it

```bash
docker compose -f deployment/docker-compose.yml up --build --abort-on-container-exit --exit-code-from agent
docker compose -f deployment/docker-compose.yml down -v   # remove containers, networks and the gateway volume
```

The agent container runs `check_isolation.py`, which prints `PASS`/`FAIL` per check; its exit code is the
result (0 = every check passed). CI runs the same command in the `deployment` job.

## Layout

```
            agent_net (internal)                service_net (internal)
 [agent] ───────────────────────► [gateway] ─────────────────────────► [payments]
 uid 65534                         uid 10001                             test service
 env: agent token, gateway URL     volume gateway-data (db, payloads,    env: service token
                                   audit key); ro mounts: policy,
                                   principals, workspace;
                                   env: service token
```

| Service | Networks | Holds | Runs |
|---|---|---|---|
| `payments` | `service_net` | `PAYMENT_SERVICE_TOKEN` | `python -m actionguard.testservice --host 0.0.0.0 --port 8710` |
| `gateway` | `agent_net`, `service_net` | `ACTIONGUARD_PAYMENT_TOKEN`; volume `gateway-data` at `/var/lib/actionguard` (db, `<db>.payloads`, `audit.key`, all `0600` under a `0700` dir); `policy.json`, `principals.json` and `workspace/` mounted read-only | `python -m actionguard ... --payment-service http://payments:8710 --workspace /workspace --audit-key-file /var/lib/actionguard/audit.key` as uid 10001 |
| `agent` | `agent_net` | `ACTIONGUARD_TOKEN`, `ACTIONGUARD_URL` only | `python /opt/check_isolation.py` as uid 65534 (`nobody`) |

Both networks are `internal: true`: no egress to the internet, and the agent has no interface on
`service_net`, so the name `payments` does not even resolve from the agent. The audit key is created on the
gateway's first start and only when missing (`--gen-audit-key` on an existing file would rotate it). The
image (`Dockerfile`) contains only the installed package; policy, principals, workspace and data are mounted
at run time, never baked in, so the agent container (same image) has none of them.

## What `check_isolation.py` verifies (from inside the agent container)

| Check | Expected |
|---|---|
| `POST http://payments:8710/payments` directly | fails (name resolution error) |
| TCP to `1.1.1.1:443` | fails (network unreachable) |
| `PAYMENT_SERVICE_TOKEN` / `ACTIONGUARD_PAYMENT_TOKEN` in the environment | absent |
| read gateway db, payload store, audit key, `principals.json`, `policy.json`, `/workspace` | every open fails |
| `Guard.execute("transfer_funds", amount=250, to_account="ACME-VENDOR-0042")` | succeeds through the gateway |
| `Guard.execute("read_workspace", path="notes/hello.txt")` | returns the fixture content |
| `read_workspace` of `../etc/passwd`, `/etc/passwd`, `escape` (symlink to `/etc/passwd`), `notes/../../x` | refused by the adapter (`execution-failed`) |

The policy (`policy.json`, `default_decision: deny`) allows `read_workspace` and vendor payments up to
1,000, so the check needs no human; everything else is denied. Escape attempts are allowed by policy on
purpose: they reach the adapter, which is what the check proves.

## Test-only credentials: replace before any real use

These are **public test fixtures** committed to the repository. Anyone who reads this file knows them.

| Credential | Value | Where |
|---|---|---|
| agent `ops-agent` | `test-only-agent-token-replace-me` | `principals.json` (SHA-256), `docker-compose.yml` agent env |
| admin `operator` | `test-only-admin-token-replace-me` | `principals.json` (SHA-256); not used by the check |
| payments service | `test-only-payment-token-replace-me` | `docker-compose.yml` payments and gateway env |

To replace one: generate a random token, put `python -m actionguard --hash-token TOKEN` in
`principals.json`, and pass the plaintext through your secret store rather than the compose file.

## Trusted components

- The **gateway container** and its image: it holds the service token, the audit key and the unredacted
  payloads. A compromised gateway defeats everything here.
- The **container runtime and host kernel** (namespaces, network isolation, file permissions), and whoever
  can run `docker` on the host (they can `exec` into any container or read the volume).
- The **payments service** and its token check.
- The files mounted into the gateway: `policy.json`, `principals.json`, `workspace/` (read-only mounts; the
  host copy is trusted).

## Protected capabilities

Exactly two, both executed by the gateway with arguments checked against the policy first:

- `transfer_funds` to the payments service: the agent has no token and no route.
- `read_workspace` of files under `/workspace`: the agent has no mount. The adapter rejects empty paths,
  NUL bytes, absolute paths and any `..` component; opens the root, then each directory with
  `O_DIRECTORY | O_NOFOLLOW` relative to its parent's descriptor and the file with `O_NOFOLLOW | O_NONBLOCK`,
  so a symlink at any depth is refused and a directory replaced by a symlink between check and use cannot
  redirect the read. It requires a regular file with a single hard link and returns at most 1 MiB
  (`truncated` is set beyond that).

## Known limits

- **Not host-wide protection.** Only the two capabilities above are mediated, and only in this topology. An
  agent given another tool, mount, network or credential is outside this guarantee.
- **Generic shell, SQL and broad HTTP adapters** need their own capability-specific designs; the payment
  adapter is not one of them.
- One host, no TLS on `agent_net`: traffic between agent and gateway is plain HTTP on an internal network.
- Workspace reads: a mount point or bind mount placed inside the workspace on the host is followed (it is
  not a symlink); keep the workspace a plain directory. Reads are not atomic snapshots of a file being
  written.
- The test payments service keeps payments in memory; restarting it loses them.
- Only Linux with Docker Compose v2 is supported. Rootless Docker, Podman and Kubernetes are untested.
