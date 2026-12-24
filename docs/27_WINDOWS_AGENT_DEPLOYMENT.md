
# Windows Agent deployment and recovery

## Intended execution model

The Agent is a foreground supervised Python process. For a personal MT5 desktop terminal, the supported Windows deployment bootstrap is a Task Scheduler task running in the **interactive user session**. Do not run it as LocalSystem: it must attach to the same logged-in MT5 terminal session. The task starts after user logon, waits 30 seconds, and restarts the process after exit. Inside the process, the supervisor captures every 15 seconds and retries failures with bounded exponential backoff.

## Install

1. Install MT5 and log in to the intended DEMO account.
2. Create/activate the project virtual environment and install the mt5, policy and windows-secrets extras: `python -m pip install -e ".[mt5,policy,windows-secrets]"`.
3. Provision non-secret settings and store the ingress HMAC key in Windows Credential Manager. Only the Ed25519 public verification key belongs on Windows; the private policy-signing key remains with the trusted issuer/Cloud Core. It is distinct from the Cloud Agent ingress HMAC key. The Agent can read the ingress HMAC key from Windows Credential Manager. Set it interactively with `python -m trader_eye_agent.secret_store set cloud-agent-hmac`; the CLI prompts twice and does not accept the secret as a command-line argument. The environment variable override is intended for development only.
4. In a PowerShell session under the MT5 user, run:

    .\scripts\install_windows_agent_task.ps1 -RepositoryPath "C:\Trader-Eye" -PythonExe "C:\Trader-Eye\.venv\Scripts\python.exe"

The installer validates that the selected Python environment can import the Agent, then registers a logon-triggered task using the current interactive user and limited privileges. It does not create or configure broker credentials, policy files, Cloud Core secrets or MT5 accounts.

Start/inspect:

    Start-ScheduledTask -TaskName "TraderEye-WindowsAgent"
    Get-ScheduledTask -TaskName "TraderEye-WindowsAgent"
    Get-ScheduledTaskInfo -TaskName "TraderEye-WindowsAgent"

Remove the task without deleting local state:

    .\scripts\remove_windows_agent_task.ps1

## Recovery behavior

- MT5/Cloud/network errors cause the supervisor to retry; local journal evidence remains on disk.
- Cloud request sequence is stored in a separate SQLite WAL database.
- Execution intents and risk-day state are stored in separate SQLite WAL databases.
- If the process is offline long enough to miss the risk-day continuity window, high-water-mark validity is lost and Risk Authority returns SAFE_HOLD. Restarting the process does not silently reset it.
- The task runs only after interactive logon. If the Windows user is logged out, the MT5 terminal session may not exist and the Agent will not provide 24/7 unattended operation.
- A task restart is not proof of successful recovery. Inspect the task last-run result, the local journal, MT5 terminal connection and the Cloud readiness endpoint.

## Not yet qualified

These scripts have not been executed on the owner's Windows/MT5 machine in this session. Actual Windows Task Scheduler behavior, MT5 attach/reconnect, sleep/resume, reboot, power loss, terminal auto-update and credential provisioning require a supervised DEMO qualification drill. The scheduled task is a deployment helper, not a certified Windows Service.


## Journal integrity and cycle cost

The complete SQLite hash chain is verified once when the runtime is constructed
at process startup. It is not rescanned on every 15-second market capture,
because that would make per-cycle CPU and memory cost grow linearly with the
entire journal history. Appends remain transactional and hash-linked. A
startup integrity failure prevents the Agent from starting; protect the
runtime directory with Windows ACLs and retain backups. This detects offline
tampering before recovery/startup, but is not a claim of tamper-proof storage
against a privileged local administrator.


## Historical evidence freshness gate

An operator's full-history attestation proves the requested coverage range,
not that the cached history is current. The Agent now separates
`history_coverage_complete` from `history_fresh`. A history cache older than
60 seconds makes `history_complete=false`, blocks risk-day state updates and
keeps reconciliation in SAFE_HOLD until a fresh MT5 history read succeeds.
Increasing `TRADER_EYE_HISTORY_REFRESH_SECONDS` above 60 seconds therefore
does not silently weaken the risk gate: the Agent may continue read-only
monitoring, but it cannot claim fresh complete history for risk eligibility.


The freshness age is measured after the MT5 history call completes against the
history query's actual end timestamp. Position freshness is timestamped
immediately after the current positions/orders read, not at the end of the
whole snapshot cycle; a slow history query therefore cannot make an old
positions snapshot appear fresh.


## Durable broker history journal

The Windows Agent now opens `SQLiteBrokerHistoryStore` at
`TRADER_EYE_HISTORY_DB` (default `runtime/broker-history.sqlite3`). Every
successful full-history refresh is persisted account-scoped: immutable deal
tickets are idempotent and a changed deal payload is a hard integrity conflict;
historical order state changes are retained as separate observations. The
runtime treats a deal conflict as history failure and SAFE_HOLD. The local
journal therefore preserves the evidence across process restarts rather than
keeping the only copy in the in-memory cache.
