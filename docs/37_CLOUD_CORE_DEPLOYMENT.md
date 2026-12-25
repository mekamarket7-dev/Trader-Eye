# Cloud Core deployment record

## Railway resources

Created as a dedicated Trader Eye deployment boundary; do not reuse the MyTwin project.

- Project: `trader-eye-cloud-core`
- Project ID: `217c4709-18cc-49a6-ba3f-2a70acf86992`
- Environment: `production`
- Environment ID: `95e1e76e-5896-4f58-9278-24b4c4ae6db4`
- Service: `cloud-core`
- Service ID: `1d678857-a4eb-4843-a0b6-0ee8f6a80115`
- Dockerfile: `/Dockerfile.cloud-core`
- Health check: `/internal/health/ready`
- Restart policy: `ON_FAILURE`, 5 retries
- Sleep mode: disabled

The service has no deployment yet. Its GitHub source is staged, not live:

- Repository: `mekamarket7-dev/Trader-Eye`
- Branch: `main`
- Pending Railway patch: `47c7a40b-3d2a-4fba-8a73-009cf6cccc c7` (staged source/config patch; verify current patch in Railway before committing).

No compute service was deployed and no Cloud Core credentials were added. Do not accept/commit the staged Railway patch until the sealed variables below are ready.

## Required sealed variables

Provision the first Demo Agent locally using [Agent provisioning runbook](36_AGENT_PROVISIONING.md), then add these two values from the generated local secret bundle to the Railway service as sealed variables:

- `TRADER_EYE_AGENT_DATABASE_URLS_JSON`
- `TRADER_EYE_AGENT_KEYS_JSON`

Never commit the generated bundle, paste it into chat, or put it in GitHub Actions variables/logs. The Windows Agent HMAC secret is the same per-Agent key and must be installed through Windows Credential Manager using the supported Agent secret-store command.

## Activation sequence

1. Confirm the current `main` HEAD and green CI/Security/Package Check.
2. Provision the first account-bound PostgreSQL principal and HMAC key using the local runbook.
3. Set both Cloud Core variables as sealed Railway service variables.
4. Verify the staged source and Dockerfile path still point to the intended `main` revision.
5. Commit the staged Railway patch to trigger the first deployment.
6. Verify `/internal/health/live` and `/internal/health/ready`; readiness must fail closed if any Agent database identity cannot be verified.
7. Configure the Windows Agent URL and HMAC key in its local secret store.
8. Run signed snapshot and closed-bar ingestion, replay rejection, and cross-Agent isolation checks using the Demo account only.
9. Keep MT5 `READ_ONLY`. No order submission until a separate Demo execution qualification plan and explicit authorization.

## Cost boundary

The project and empty service are only a deployment scaffold. No service instance has been deployed. Do not provision a paid database, GPU, hosted AI provider, or additional Railway compute as part of this phase. Prefer the existing Supabase project and free/open-source libraries while respecting free-tier quotas.
