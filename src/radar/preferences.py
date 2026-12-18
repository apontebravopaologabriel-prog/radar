"""Optional ranking criteria stored inside the existing market search profile."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Priorities(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)

    min_salary: float | None = Field(None, ge=0, le=1_000_000)
    max_km: float | None = Field(None, gt=0, le=500)
    regime: Literal['any', 'general', 'avoid_mype'] = 'any'
    schedule: Literal['any', 'weekdays', 'daytime'] = 'any'
    weekday_end: str | None = Field(None, pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    saturday_end: str | None = Field(None, pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    avoid_temporary: bool = False
    avoid_license: bool = False
    mype_percent: int = Field(100, ge=0, le=100)
    fees_percent: int = Field(100, ge=0, le=100)


def selected_market() -> str:
    from radar.careers import active_pack
    from radar.query_context import CURRENT_QUERY

    scope = CURRENT_QUERY.get()
    return (scope.values().get('market_id') if scope else None) or active_pack().id
