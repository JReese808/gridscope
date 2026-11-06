"""Pydantic models for the project file and single-field checks."""

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Model(BaseModel):
    # Reject unknown fields so a typo in a field name is an error, not silently dropped.
    model_config = ConfigDict(extra="forbid")


class Bus(_Model):
    id: str
    name: str
    nominal_kv: float = Field(gt=0)
    is_slack: bool = False
    x: float | None = None
    y: float | None = None


class Generator(_Model):
    id: str
    name: str
    bus: str
    p_mw: float = 10.0
    v_setpoint_pu: float = Field(1.0, ge=0.8, le=1.2)
    p_min_mw: float | None = None
    p_max_mw: float | None = None
    in_service: bool = True

    @model_validator(mode="after")
    def _check_p_limits(self):
        if self.p_min_mw is not None and self.p_max_mw is not None:
            if self.p_min_mw > self.p_max_mw:
                raise ValueError(
                    f"p_min_mw ({self.p_min_mw}) must be at most p_max_mw ({self.p_max_mw})"
                )
        return self


class Load(_Model):
    id: str
    name: str
    bus: str
    p_mw: float = Field(10.0, ge=0)
    power_factor: float = Field(1.0, gt=0, le=1)
    in_service: bool = True


class Line(_Model):
    id: str
    name: str
    from_bus: str
    to_bus: str
    length_km: float = Field(gt=0)
    r_ohm_per_km: float = Field(ge=0)
    x_ohm_per_km: float = Field(gt=0)
    rating_mva: float | None = Field(None, gt=0)
    in_service: bool = True


class Transformer(_Model):
    id: str
    name: str
    hv_bus: str
    lv_bus: str
    rating_mva: float = Field(gt=0)
    z_pct: float = Field(8.0, gt=0)
    x_r: float = Field(10.0, gt=0)
    tap: float = 1.0
    tap_min: float = 0.9
    tap_max: float = 1.1
    in_service: bool = True

    @model_validator(mode="after")
    def _check_tap(self):
        if self.tap_min >= self.tap_max:
            raise ValueError(
                f"tap_min ({self.tap_min}) must be less than tap_max ({self.tap_max})"
            )
        if not self.tap_min <= self.tap <= self.tap_max:
            raise ValueError(
                f"tap ({self.tap}) must be within tap_min-tap_max "
                f"({self.tap_min}-{self.tap_max})"
            )
        return self


class Project(_Model):
    name: str
    base_mva: float = Field(100.0, gt=0)
    tolerance_mw: float = Field(0.001, gt=0)
    max_iterations: int = Field(20, ge=1)
    v_min_pu: float = 0.95
    v_max_pu: float = 1.05
    loading_max_pct: float = Field(100.0, gt=0)
    buses: list[Bus] = []
    generators: list[Generator] = []
    loads: list[Load] = []
    lines: list[Line] = []
    transformers: list[Transformer] = []

    @model_validator(mode="after")
    def _check_voltage_band(self):
        if self.v_min_pu >= self.v_max_pu:
            raise ValueError(
                f"v_min_pu ({self.v_min_pu}) must be less than v_max_pu ({self.v_max_pu})"
            )
        return self
