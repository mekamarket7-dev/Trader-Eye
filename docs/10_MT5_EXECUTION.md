# MT5 Adapter and execution boundary

The adapter translates platform data and capabilities into canonical contracts. It contains no strategy logic.

Implementation sequence:
1. Verify supported MT5 terminal and Python/bridge compatibility.
2. Implement read-only connection, health, account, symbol specs, quotes, orders and positions.
3. Record broker/terminal capabilities and timestamps.
4. Add simulated execution state machine tests.
5. Demo-only order submission requires a later reviewed phase and approval.

Never retry an unknown submission outcome without querying broker orders, positions and deals and reconciling the result.
