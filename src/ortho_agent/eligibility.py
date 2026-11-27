"""Insurance eligibility.

`FakeEligibility` stands in for Stedi's 270/271 check so evals are repeatable.
The Stedi test-mode adapter will implement the same `check` method.
"""

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Coverage:
    member_id: str
    payer: str
    plan_type: str  # PPO, HMO, Original Medicare
    active: bool
    dob: date


class EligibilityError(Exception):
    """The payer could not be reached or returned an unclear answer."""


class FakeEligibility:
    def __init__(self, members: list[Coverage] | None = None, fail: bool = False):
        self.members = {m.member_id.upper(): m for m in members or []}
        self.fail = fail

    def check(self, payer: str, member_id: str, dob: date) -> Coverage | None:
        """The member's coverage, or None if the payer has no such member with that date of birth."""
        if self.fail:
            raise EligibilityError("payer did not respond")
        m = self.members.get(member_id.strip().upper())
        if m is None or m.dob != dob or m.payer.lower() != payer.strip().lower():
            return None
        return m
