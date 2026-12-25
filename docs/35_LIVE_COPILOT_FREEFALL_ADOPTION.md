# Live Copilot — Freefall evaluation and adoption decision

Date: 2026-12-25
Target branch: `main`
Status: architecture decision; no Freefall runtime or third-party executable has been installed or merged.

## Decision

Use the official `walidboulanouar/freefall` repository as a reviewed upstream reference and selectively reuse/adapt its MIT-licensed engineering for the Windows live screen/voice client. Do not vendor the whole application, run its installer, add it as an unreviewed runtime dependency, or connect it directly to MT5 execution.

Official source: https://github.com/walidboulanouar/freefall
License: MIT (retain copyright and license notices for any copied or substantial portions).
The similarly named `INSTINCTx/freefall-Open-source-Skydive-voice-screen-agent` is a fork/look-alike, not the upstream source; do not use it as the source of truth.

## What was verified

- Upstream README describes timestamped, change-gated screen streaming, voice input, partial transcripts, a fast decision model, streaming command dispatch, a safety gate, a kill switch, and a local WebSocket client/brain protocol.
- The protocol carries JPEG screen frames and PCM16 24 kHz mono audio over a per-session WebSocket. The documented default endpoint is loopback (`127.0.0.1`).
- The Windows implementation uses Windows.Graphics.Capture/D3D11, UI Automation, process-bound private capture, and user-input monitoring.
- The upstream project is MIT licensed. Its license requires retaining the copyright and permission notice in copies or substantial portions.
- Upstream explicitly labels Windows as preview. The Windows client is a headless CLI, not the polished floating desktop companion shown by the macOS app.
- The Windows client defaults to dry-run. Its README says Drive mode is refused because the headless client has no consent UI; real-desktop Windows tests have not been run by upstream. Background mode requires a process-bound private target.
- The upstream Live mode is documented as preview. The current Windows CLI does not provide the complete always-on microphone/voice/overlay experience required by Trader Eye.
- Upstream security documentation says screen frames, voice, and accessibility text may be sent to configured model/decision/STT providers. It claims no remote telemetry, but that is an upstream claim, not an independent security certification.
- Upstream documents limitations in password-field/password-manager masking. Browser extensions/web vaults and application-specific/custom controls are not universally protected. A stale frame hold causes a pause, but that does not make screen sharing risk-free.
- The upstream dependency set is pinned, but it is large and includes network/model adapters and input-control code. It must not be copied wholesale without a file-by-file review and dependency/license/security scan.

## Fit against Trader Eye

Trader Eye's current Windows Agent is Python and read-only. Its MT5 adapter is authoritative for broker observations, and its local risk authority is the only permitted future route for trading authorization. The Freefall Windows client is Rust and preview-stage. Directly dropping it into the existing Python Agent would mix runtimes and trust boundaries without delivering the desired user experience.

Freefall can accelerate the Windows capture/automation layer, but it does not provide a ready-made Trader Eye Android client. Android requires a separate native implementation using Android's supported screen-capture and foreground-service permission model, with Accessibility only where necessary and explicitly consented.

## Required integration boundary

1. Run the screen/voice client as a separate local process, isolated from the MT5 Agent and Cloud Core.
2. Bind its local control channel to loopback only; authenticate the local session with an ephemeral per-launch token. Reject non-loopback endpoints by default.
3. Default to read-only observation. Start with an explicitly selected MT5 window, not whole-desktop capture. Never silently fall back from private-window capture to full-screen capture.
4. Show a persistent OS-visible capture indicator and disclose exactly which screen/audio/text data is sent to which provider before the first transmission. Consent is per provider/recipient set and must be revocable immediately.
5. Never capture or transmit password fields, credential-manager windows, broker login dialogs, API-key dialogs, payment fields, or Trader Eye secret settings. If masking/target identity cannot be established, stop sending frames (fail closed).
6. Do not persist raw screen frames or microphone audio. Do not include typed content, prompts, screenshots, or account identifiers in logs. Keep only bounded, redacted timing and event metadata.
7. Require a local kill switch (Esc twice), immediate physical-input takeover, bounded frame age, bounded command duration, and release-all on stop, disconnect, crash, or shutdown.
8. Do not expose a general shell, arbitrary process launch, file-system access, or unrestricted UI automation to the Copilot.
9. Screen automation must not submit, modify, or close broker orders. All trading actions must be represented as typed intents and pass through Trader Eye's deterministic Risk Authority, explicit operator confirmation, MT5 adapter, and broker reconciliation. A conversational question is never an execution command.
10. Cloud/model providers receive only the minimum data required for the selected feature. Provider allowlists are controlled by Trader Eye configuration, not by model output or MCP callers.

## Planned implementation sequence

### Phase A — isolated observation prototype (no order control)
- Add a dedicated Copilot process boundary and a versioned local event contract.
- Adapt the upstream Windows capture and frame-throttling concepts after reviewing each reused source file.
- Implement a small always-on-top, non-activating Windows HUD with visible capture state, mute/pause/stop, and open-dashboard actions.
- Add active-window/private capture first; full-screen sharing remains a separately disclosed opt-in.
- Connect market/position context through read-only typed events from Trader Eye; do not let screen-agent code access MT5 directly.
- Add tests for consent, target binding, stale frames, redaction, loopback authentication, stop/takeover, and absence of execution capabilities.

### Phase B — voice and discussion
- Add continuous microphone streaming and low-latency speech interaction, with explicit provider disclosure and local mute.
- Add structured trade-context retrieval and evidence-backed discussion.
- Keep every answer advisory unless the user invokes a separate, typed execution workflow.

### Phase C — guarded computer actions
- Permit only a narrow allowlist of non-trading desktop actions.
- Add a separate confirmation surface for consequential actions.
- Keep all broker order actions outside screen automation and behind Risk Authority.

### Phase D — Android
- Implement a native Android client independently; do not port Windows capture/input code.
- Use MediaProjection with foreground-service disclosure and explicit user initiation/stop. Use Accessibility only for narrowly scoped actions and only after explaining the permission.
- Android app must not attempt to bypass OS permission prompts or app security boundaries.

## Acceptance gates before enabling live observation

- Source provenance pinned to an exact upstream commit; copied files and MIT notices inventoried.
- Review of all copied/modified source, transitive dependencies, build scripts, update paths, network destinations, and permissions.
- SAST, dependency audit, secret scan, SBOM, and reproducible build evidence.
- Windows VM and real-device tests for capture scope, privacy masking, multi-monitor, DPI, lock screen, UAC/elevated windows, sleep/resume, disconnect, crash, and emergency stop.
- Latency measurements for capture-to-observation, audio-to-first-response, and event-to-copilot notification under representative chart load.
- No trading-order capability exposed to the Copilot process; tests prove the boundary.
- User-facing consent, persistent indicator, and immediate stop verified.

## Current outcome

Freefall is a useful engineering reference and a potential source of selectively reusable MIT code. It is **not** safe or complete enough to install wholesale as Trader Eye's production Copilot. No third-party code has been merged by this decision. Implementation must proceed behind the boundaries and acceptance gates above; until then, Trader Eye remains read-only and no Demo/live order execution is enabled.
