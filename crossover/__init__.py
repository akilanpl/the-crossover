"""The CrossOver Phase 2 application domain core.

Offline-first: this package performs no network I/O, reads no credentials,
and connects to no databases or cloud services. All external effects sit
behind ports (see provider.py, storage.py, quota.py stores) with in-memory
adapters for tests.
"""
from crossover.enums import (
    CautionLevel,
    DataConfidence,
    Familiarity,
    LifecycleStatus,
    ObservationQuality,
    PollResult,
    PresentedTier,
    Provenance,
    ReservationState,
    RiskTier,
    TrainState,
)

__all__ = [
    "CautionLevel",
    "DataConfidence",
    "Familiarity",
    "LifecycleStatus",
    "ObservationQuality",
    "PollResult",
    "PresentedTier",
    "Provenance",
    "ReservationState",
    "RiskTier",
    "TrainState",
    "__version__",
]

__version__ = "0.2.0"
