# Deterministic Analysis Schools — First Delivery

## Fibonacci
Uses the latest alternating pair of confirmed swings. Retracement and extension levels are deterministic context only; the module never emits a BUY/SELL decision. Pivot confirmation is inherited from the non-repainting price-action swing detector.

## SMC / Liquidity price proxies
The implementation reports equal-high/low pools using an explicit price-unit tolerance, liquidity sweeps only after the reference swing has been confirmed, three-bar fair-value gaps, configurable displacement bars and premium/discount relative to a caller-selected dealing-range lookback. These are reproducible OHLC definitions, not claims about hidden institutional orders or an exchange order book.

## TPO profile
The TPO function is deliberately labelled `OHLC_RANGE_ESTIMATE`: each bar contributes one count to every price bin between its low and high. Session boundaries and timezone must be supplied by the caller. This is not tick-by-tick TPO.

## Volume Profile and Order Flow
The code reports these inputs as unavailable when only MT5 OHLC/tick-volume/real-volume aggregates exist. Per-price traded volume and qualified bid/ask volume are required before true Volume Profile, Footprint or Delta can be calculated.

## Safety
All outputs are evidence/context. None of these modules can submit, modify or close broker orders. Ambiguous or unavailable evidence must remain neutral and flow to the strategy synthesizer as a limitation, not as a guessed signal.
