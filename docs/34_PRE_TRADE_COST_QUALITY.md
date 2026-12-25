# Pre-Trade Cost and Execution Quality Contract

## Purpose

The cost model is a deterministic, fail-closed estimator. It does not send, modify,
or close orders. Its approval is not a trade signal and does not override the
account risk authority.

Implementation: `packages/risk-engine/src/trader_eye_risk/cost_model.py`.

## Required evidence

Every evaluation requires:
- Broker-native symbol and BUY/SELL direction.
- Account currency and tick-value currency identity.
- Positive finite entry, stop and target prices; positive volume, point size,
  tick size and loss-side tick value per lot.
- Current spread and the signed-policy spread ceiling.
- Round-turn commission per lot and its currency.
- Slippage estimate per side.
- Total swap estimate and its currency.
- Estimated execution latency and policy ceiling.
- Quote age and policy ceiling.
- Explicit session permission and news-blackout state.
- Minimum net reward-to-risk threshold.

Unknown or malformed evidence rejects the cost evaluation. Currency conversion is
not performed. Tick value, commission and swap must already be expressed in the
account deposit currency. A currency mismatch rejects the evaluation; callers
must not silently convert using stale or unverified rates.

## Calculation

For point value per lot:

`value_per_point = tick_value_loss_per_lot * point_size / tick_size`

`spread_cost = value_per_point * spread_points * volume_lots`

`slippage_cost = value_per_point * slippage_points_per_side * 2 * volume_lots`

`commission_cost = commission_per_lot_round_turn * volume_lots`

`total_cost = spread_cost + slippage_cost + commission_cost + swap_cost_total`

Gross stop risk and gross reward are calculated from price distance divided by
tick size, multiplied by loss-side tick value and volume. Net reward subtracts
total costs; net risk adds total costs to gross stop risk. The gate rejects
non-positive net reward or net reward-to-risk below the configured minimum.

## Safety boundaries

- The model does not perform currency conversion.
- Swap is supplied as a total amount for the proposed holding period; no holding
  horizon or broker triple-swap calendar is inferred.
- Commission must be a round-turn per-lot amount. Broker minimums, tiered fees,
  and per-side charging must be normalized by the caller from broker evidence.
- Slippage and latency are estimates until calibrated from timestamped demo fills.
- No quote-to-order latency distribution, partial-fill model, requote model,
  market impact model, or gap-through-stop model is claimed.
- A passing result means only that supplied inputs satisfy this model and policy.
  It does not prove execution quality, profitability, or expected win rate.
- Do not enable order submission based solely on this gate.

## Verification

Unit tests cover deterministic cost arithmetic, missing inputs, spread/latency
limits, news blackout, invalid stop geometry, malformed Decimal inputs, non-finite
values and currency identity failures. Broker calibration remains a Demo acceptance
requirement for every enabled instrument class.

## Composition with deterministic risk sizing

`assess_trade_with_cost_gate` in `risk-engine/assessment.py` is the composed
pre-trade API. It first runs account/policy/ledger risk sizing. If risk does not
approve, cost evaluation is not run. If risk approves, the caller-provided cost
volume is replaced with the exact risk-approved lot volume before costs are
calculated. The final result carries both the risk assessment and cost report.

Missing, malformed or unknown cost evidence maps to `SAFE_HOLD`; explicit
economic/policy failures map to `REJECT`. A symbol or direction mismatch between
proposal and cost inputs is rejected. This API remains a deterministic assessment
primitive only; the current Windows Agent is READ_ONLY and has no order-send path.
