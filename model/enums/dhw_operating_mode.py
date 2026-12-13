from enum import StrEnum


class DHWOperatingMode(StrEnum):
    OFF = "Wyłączony"
    WINTER = "Zima"
    SUMMER = "Lato"
    AUTOMATIC = "Automatyczny Zima/Lato"
