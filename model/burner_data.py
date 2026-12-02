from dataclasses import dataclass


@dataclass
class BurnerData:
    burner_power: float
    flame_brightness: int
    blower_efficiency: int
    blower_max_efficiency: int | None = None
    blower_status: str | None = None
    ignition_count: int | None = None
    max_burner_power: float | None = None
    feeder_temperature: float | None = None
    feeder_operating_time: int | None = None
