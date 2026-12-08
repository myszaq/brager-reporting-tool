from enum import Enum
from math import isclose, isfinite

from model.device_data import DeviceData
from model.enums.valve_operating_mode import ValveOperatingMode


class DeviceDataComparator:
    """Compare common API and Selenium parameters during the migration."""

    EXACT_FIELDS = (
        "boiler.boiler_setting",
        "boiler.boiler_status",
        "boiler.boiler_pump_status",
        "burner.blower_status",
        "burner.ignition_count",
        "burner.blower_max_efficiency",
        "burner.max_burner_power",
        "dhw.dhw_setting",
        "dhw.dhw_pump_status",
        "dhw.dhw_operating_mode",
        "dhw.dhw_hysteresis",
        "fuel.burned_fuel_in_24h",
        "fuel.feeder_efficiency",
        "flow_return.return_pump_status",
        "valve.valve_setting",
        "valve.valve_pump_status",
        "valve.valve_operating_mode",
    )

    RELATIVE_FIELDS = {
        "boiler.boiler_temperature": 5,
        "burner.burner_power": 8,
        "burner.blower_efficiency": 8,
        "burner.feeder_temperature": 5,
        "dhw.dhw_temperature": 6,
        "fuel.fuel_level": 4,
        "flow_return.return_temperature": 5,
        "valve.valve_temperature": 6
    }

    ABSOLUTE_FIELDS = {
        "fuel.burned_fuel_amount": 1,
        "burner.feeder_operating_time": 1,
        "burner.flame_brightness": 60,
        "boiler.outdoor_temperature": 1,
        "boiler.generated_energy_amount": 15,
    }

    def compare(self, api_data: DeviceData, selenium_data: DeviceData) -> list[str]:
        """Return all mismatches between the two data sources.

        :param api_data: Device data retrieved from the API.
        :param selenium_data: Device data retrieved using Selenium.
        :return: List of mismatch descriptions, empty if all common fields match.
        """
        mismatches = []
        for field in self.EXACT_FIELDS:
            if field == "valve.valve_setting":
                weather_modes = (
                    ValveOperatingMode.WEATHER_RADIATOR.value,
                    ValveOperatingMode.WEATHER_UNDERFLOOR.value,
                )
                api_mode, selenium_mode = self._get_values(
                    "valve.valve_operating_mode", api_data, selenium_data
                )
                # Selenium does not expose the calculated weather-based setting.
                if api_mode == selenium_mode and api_mode in weather_modes:
                    continue

            api, selenium = self._get_values(field, api_data, selenium_data)
            if api is None or selenium is None or api != selenium:
                mismatches.append(
                    f"{field}: API={api!r}, Selenium={selenium!r}; expected exact match."
                )

        for field, tolerance in self.RELATIVE_FIELDS.items():
            api, selenium = self._get_values(field, api_data, selenium_data)
            if not self._valid_numbers(api, selenium):
                mismatches.append(self._invalid_values(field, api, selenium))
                continue
            relative_tolerance = int(tolerance) / 100
            if not isclose(api, selenium, rel_tol=relative_tolerance, abs_tol=0.0):
                api_float = float(api)
                selenium_float = float(selenium)
                difference = abs(api_float - selenium_float) / max(abs(api_float), abs(selenium_float))
                mismatches.append(
                    f"{field}: API={api!r}, Selenium={selenium!r}; "
                    f"relative difference={difference:.3%}, "
                    f"allowed={relative_tolerance:.3%}."
                )

        for field, tolerance in self.ABSOLUTE_FIELDS.items():
            api, selenium = self._get_values(field, api_data, selenium_data)
            if not self._valid_numbers(api, selenium):
                mismatches.append(self._invalid_values(field, api, selenium))
                continue
            if not isclose(api, selenium, rel_tol=0.0, abs_tol=tolerance):
                mismatches.append(
                    f"{field}: API={api!r}, Selenium={selenium!r}; "
                    f"absolute difference={abs(api - selenium):.6g}, allowed={tolerance}."
                )

        return mismatches

    @staticmethod
    def _get_values(field: str, api_data: DeviceData, selenium_data: DeviceData) -> tuple:
        group, name = field.split(".")
        api = getattr(getattr(api_data, group), name)
        selenium = getattr(getattr(selenium_data, group), name)
        return (
            api.value if isinstance(api, Enum) else api,
            selenium.value if isinstance(selenium, Enum) else selenium,
        )

    @staticmethod
    def _valid_numbers(api, selenium) -> bool:
        return all(type(value) in (int, float) and isfinite(value) for value in (api, selenium))

    @staticmethod
    def _invalid_values(field: str, api, selenium) -> str:
        return f"{field}: API={api!r}, Selenium={selenium!r}; expected finite numeric values."
