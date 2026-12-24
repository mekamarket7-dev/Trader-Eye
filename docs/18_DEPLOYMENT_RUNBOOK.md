# Deployment Runbook

## Current release boundary
The current Windows Agent build is READ_ONLY and performs a one-shot broker
snapshot. It is not a continuously running managed Windows service and does
not execute orders. Do not install it on a live account as a trading system.

## Read-only installation
1. Use a dedicated Windows host with a supported MT5 desktop terminal.
2. Install Python 3.11 x64 and the terminal from the broker/vendor.
3. Log in interactively to a demo account; do not pass credentials to Trader Eye.
4. Install `pip install -e ".[mt5]"` from a reviewed source revision.
5. Configure READ_ONLY, explicit symbol allowlist and a protected journal path.
6. Run once and verify terminal identity, account currency, symbol metadata,
   quote timestamps, open orders and positions against the terminal UI.
7. Preserve sanitized logs and journal integrity evidence.

## Rollback
Stop the process, preserve the journal and build metadata, revert to the last
reviewed commit, then verify no background process remains. This build has no
trading side effects to roll back.

## Release prohibition
No automatic deployment to live, no live credentials in CI, and no release
promotion without passing acceptance gates and explicit owner approval.
