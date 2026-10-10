from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ComponentRecord:
    component_id: str
    component_type: str
    lot_id: str
    measurements: dict[str, float]
    source_row: int


@dataclass
class ModuleAResult:
    status: str
    explanation: str
    score: float | None = None
    threshold: float | None = None
    available: bool = True
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class ModuleBResult:
    status: str
    risk: str
    explanation: str
    predicted_168h: float | None = None
    measurements: dict[str, Any] = field(default_factory=dict)
    predictions: dict[str, float] = field(default_factory=dict)
    available: bool = True
    details: dict[str, Any] = field(default_factory=dict)
