from dataclasses import dataclass


@dataclass
class FuelData:
    fuel_level: int
    burned_fuel_amount: int
    burned_fuel_in_24h: float
    feeder_efficiency: float | None = None
    fuel_caloric_value: float | None = None
