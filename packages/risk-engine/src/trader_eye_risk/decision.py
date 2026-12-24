"""Fail-closed risk decision primitives."""

from dataclasses import dataclass
from enum import StrEnum


class RiskVerdict(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    SAFE_HOLD = "SAFE_HOLD"


@dataclass(frozen=True, slots=True)
class RiskDecision:
    verdict: RiskVerdict
    reason_codes: tuple[str, ...]
    policy_version: str

    def __post_init__(self) -> None:
        if not self.policy_version.strip():
            raise ValueError("policy_version is required")
        if self.verdict is not RiskVerdict.APPROVE and not self.reason_codes:
            raise ValueError("non-approval decisions require reason codes")
