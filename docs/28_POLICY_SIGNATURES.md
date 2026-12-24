# Ed25519 risk-policy signatures

## Trust model

Risk policies are signed with Ed25519. The private key belongs only to the trusted policy issuer/Cloud Core. The Windows Agent stores only the public verification key, so compromising the desktop Agent does not provide the ability to forge a less restrictive policy. The policy signature is independent from the HMAC key used for Windows Agent → Cloud Core ingestion.

## Key generation

Run this only in a trusted issuer environment. Do not run it on the Windows Agent host. The private key must be stored directly in the issuer secret manager; never commit it or paste it into chat.

```python
import base64
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, PublicFormat, NoEncryption

private = Ed25519PrivateKey.generate()
private_raw = private.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
public_raw = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
print('PRIVATE_B64=' + base64.b64encode(private_raw).decode())
print('PUBLIC_B64=' + base64.b64encode(public_raw).decode())
```

Provision PRIVATE_B64 only to the trusted policy issuer as its secret. Provision PUBLIC_B64 to the Windows Agent as TRADER_EYE_POLICY_VERIFY_KEY_B64. The public key is not secret, but it must still be changed through a controlled deployment process.

## Signing and installing a policy

The issuer constructs a validated RiskPolicy JSON file and signs it with the private key using scripts/sign_risk_policy.py. The required payload includes `max_total_open_risk_fraction` and `max_symbol_open_risk_fraction`; the required ordering is `risk_per_trade_fraction <= max_symbol_open_risk_fraction <= max_total_open_risk_fraction <= max_daily_loss_fraction`. The value is a hard account-wide open-stop-risk ceiling, not a target or a guaranteed loss limit. Set TRADER_EYE_POLICY_PRIVATE_KEY_B64 only in the trusted issuer environment, then run: python scripts/sign_risk_policy.py policy.json signed-policy-envelope.json. The resulting JSON envelope contains payload, signature and algorithm=Ed25519. The script refuses to overwrite an existing envelope unless --force is supplied. The issuer should deliver the envelope through an authenticated channel; this repository does not yet include the production policy issuer API or automatic policy-sync endpoint.

On Windows, configure TRADER_EYE_POLICY_VERIFY_KEY_B64 and TRADER_EYE_POLICY_CACHE, then install the signed envelope:

```powershell
$env:TRADER_EYE_POLICY_VERIFY_KEY_B64 = '<base64-public-key>'
python -m trader_eye_agent.policy_install C:\\secure\\risk-policy-envelope.json
```

The installer verifies the Ed25519 signature, expiry, account binding, policy identity and strictly increasing version before atomically replacing the local cache. The Agent then re-verifies the cached policy on each snapshot cycle. Missing, invalid, expired or mismatched policies cause SAFE_HOLD.

## Rotation and operational limits

- The current local cache supports one public verification key at a time. Rotate only through a coordinated deployment that updates the verifier before installing a policy signed by the new key.
- Policy identity and broker account binding cannot change in-place; versions must increase monotonically.
- The Windows Agent must never receive the private key.
- The production policy issuer, owner approval workflow, key rotation overlap, revocation channel and automatic policy delivery remain unimplemented.
- No policy is shipped by default. Until a valid policy is provisioned, the account risk state remains SAFE_HOLD and Demo Execution is prohibited.

## Offline emergency kill switch

The new `scripts/set_risk_kill_switch.py` utility issues a strictly newer
Ed25519-signed policy version with `kill_switch=true`. It requires the
private key only through `TRADER_EYE_POLICY_PRIVATE_KEY_B64` in the trusted
offline issuer environment, writes the envelope atomically with restrictive
file permissions, and never embeds the private key in the artifact.

Example:

```powershell
python scripts/set_risk_kill_switch.py .\\policy.json .\\emergency-stop.json --enable --version 2 --expires-at-utc 2026-12-25T12:00:00+00:00
```

Transfer the signed envelope to the Windows Agent through an approved secure
channel, then install it with `python -m trader_eye_agent.policy_install
emergency-stop.json`. The next runtime policy read blocks new-trade
eligibility. Disabling the switch requires a newer policy version and the
explicit phrase `--confirm-resume RESUME_TRADING`.

**Scope:** this is a new-entry kill switch only. It does not liquidate, modify,
or close existing broker positions. MT5/SL/TP and the operator's emergency
position-management procedure remain separate.


Policy schema note: the signed `max_total_open_risk_fraction` and
`max_symbol_open_risk_fraction` fields are mandatory in the current schema. Older policy envelopes that omit it fail validation and
must be reissued with a strictly higher version before the updated Agent can
leave SAFE_HOLD. The current account-risk snapshot also records
`remaining_open_risk_capacity` as a cash amount; Cloud Core validates that a
READY new-trade budget does not exceed this capacity before persistence.
