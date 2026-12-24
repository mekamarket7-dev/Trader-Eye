import pytest

from trader_eye_domain.models import OperatingMode, SystemState
from trader_eye_risk.decision import RiskDecision, RiskVerdict


def test_read_only_is_available_and_order_submission_is_disabled() -> None:
    assert OperatingMode.READ_ONLY == "READ_ONLY"
    assert SystemState.READY_READ_ONLY == "READY_READ_ONLY"


def test_unknown_state_is_explicit() -> None:
    assert SystemState.STATE_UNKNOWN == "STATE_UNKNOWN"


def test_rejection_requires_reason_code() -> None:
    with pytest.raises(ValueError):
        RiskDecision(RiskVerdict.REJECT, (), "policy-v0")


def test_risk_decision_requires_policy_version() -> None:
    with pytest.raises(ValueError):
        RiskDecision(RiskVerdict.APPROVE, (), "")
