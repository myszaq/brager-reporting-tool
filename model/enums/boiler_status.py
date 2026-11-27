from enum import StrEnum


class BoilerStatus(StrEnum):
    STOP = "Stop"
    CLEANING = "Czyszczenie"
    IGNITING = "Rozpalanie"
    WORK = "Praca"
    DAMPING = "Wygaszanie"
    STANDBY = "Postój"
    SUSTAIN = "Podtrzymanie"
    BLOW = "Przedmuch"
    STABILISATION = "Stabilizacja"
