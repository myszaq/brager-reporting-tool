from dataclasses import dataclass


@dataclass
class NotificationData:
    fuel_level: int
    feeder_efficiency: float| None