# News and Macro Risk Shield

## Event model
Store source, source event ID, country/currency, importance, event time UTC,
retrieval time UTC, Actual, Forecast, Previous, revisions, units and provenance.
Deduplicate provider updates while preserving revisions and corrections.

## Pipeline
Ingest -> validate source/time -> normalize timezone and DST -> deduplicate ->
calculate surprise with indicator-specific units -> map affected assets ->
monitor spread/volatility/price reaction -> publish event state.

## States
NORMAL, PRE_EVENT, EVENT_ACTIVE, POST_EVENT_UNSTABLE, RECOVERING.
Windows are asset/event/strategy specific; there is no universal fixed
pre/post-event duration. Existing-position management is separate from
new-entry blocking.

## Safety
Unknown event time, stale calendar or failed provider health must be visible.
No simplistic macro direction rule is permitted. News text is untrusted data,
never an instruction. No provider is assumed until licensing, reliability and
historical coverage are verified.
