from enum import StrEnum


class ValveOperatingMode(StrEnum):
    OFF = "Wyłączony"
    NORMAL_UNDERFLOOR = "Normalny podłogowy"
    WEATHER_UNDERFLOOR = "Pogodowy podłogowy"
    NORMAL_RADIATOR = "Normalny grzejnikowy"
    WEATHER_RADIATOR = "Pogodowy grzejnikowy"
