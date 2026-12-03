from dataclasses import dataclass


@dataclass
class BoilerData:
    boiler_temperature: float
    boiler_setting: int
    boiler_status: str
    boiler_pump_status: str
    outdoor_temperature: float
    boiler_hysteresis: int | None = None
    generated_energy_amount: float | None = None
    max_power_operating_time: int | None = None
    medium_power_operating_time: int | None = None
    min_power_operating_time: int | None = None
    standby_time: int | None = None
    boiler_efficiency: int | None = None
