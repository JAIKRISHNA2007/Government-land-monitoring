"""Operational failures that callers can distinguish and report safely."""

from enum import StrEnum


class ResultStatus(StrEnum):
    OK = "ok"
    PARTIAL = "partial"
    BLOCKED = "blocked"
    INSUFFICIENT = "insufficient"
    FAILED = "failed"


class LandwatchError(Exception):
    status = ResultStatus.FAILED


class AccessBlocked(LandwatchError):
    status = ResultStatus.BLOCKED


class InvalidData(LandwatchError):
    pass


class InsufficientData(LandwatchError):
    status = ResultStatus.INSUFFICIENT


class QuotaExceeded(AccessBlocked):
    pass


class ArtifactUnavailable(AccessBlocked):
    pass
