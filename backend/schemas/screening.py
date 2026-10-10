from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ScreeningSave(BaseModel):
    model_config = ConfigDict(extra="allow")

    screening_id: str
    user_email: str = "anonymous"
    filename: str = "screening.csv"
    total_components: int = 0
    pass_count: int = 0
    monitor_count: int = 0
    reject_count: int = 0
    module_a: list[dict[str, Any]] = Field(default_factory=list)
    module_b: list[dict[str, Any]] = Field(default_factory=list)
    results: list[dict[str, Any]] = Field(default_factory=list)
