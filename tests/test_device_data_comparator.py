from copy import deepcopy
from dataclasses import fields

import pytest

from model.boiler_data import BoilerData
from model.burner_data import BurnerData
from model.device_data import DeviceData
from model.dhw_data import DHWData
from model.enums.boiler_status import BoilerStatus
from model.enums.component_status import ComponentStatus
from model.enums.dhw_operating_mode import DHWOperatingMode
from model.enums.valve_operating_mode import ValveOperatingMode
from model.fuel_data import FuelData
from model.return_data import ReturnData
from model.valve_data import ValveData
from services.device_data_comparator import DeviceDataComparator


@pytest.fixture
def api_data():
    return DeviceData(
        boiler=BoilerData(
            boiler_temperature=65.0, boiler_setting=70, boiler_status=BoilerStatus.WORK,
            boiler_pump_status=ComponentStatus.ON, outdoor_temperature=2.0,
            boiler_hysteresis=15, generated_energy_amount=43546.643,
            max_power_operating_time=608, medium_power_operating_time=1388,
            min_power_operating_time=678, standby_time=4043, boiler_efficiency=87
        ),
        burner=BurnerData(
            burner_power=10.5, flame_brightness=100, blower_efficiency=20,
            blower_max_efficiency=45, blower_status=ComponentStatus.ON,
            ignition_count=2951, max_burner_power=27.5, feeder_temperature=42.0,
            feeder_operating_time=57073
        ),
        dhw=DHWData(
            dhw_temperature=46.5, dhw_setting=45, dhw_pump_status=ComponentStatus.OFF,
            dhw_operating_mode=DHWOperatingMode.WINTER, dhw_hysteresis=5
        ),
        fuel=FuelData(
            fuel_level=28, burned_fuel_amount=10332, burned_fuel_in_24h=56.4,
            feeder_efficiency=10.1, fuel_caloric_value=5.0
        ),
        flow_return=ReturnData(return_temperature=58.0, return_pump_status=ComponentStatus.ON),
        valve=ValveData(
            valve_temperature=37.0, valve_setting=36, valve_pump_status=ComponentStatus.ON,
            valve_operating_mode=ValveOperatingMode.WEATHER_RADIATOR
        )
    )


def set_value(data: DeviceData, path: str, value):
    group, name = path.split(".")
    setattr(getattr(data, group), name, value)


class TestDeviceDataComparator:
    def test_equal_snapshots(self, api_data):
        assert DeviceDataComparator().compare(api_data, deepcopy(api_data)) == []

    def test_api_only_fields_are_excluded(self, api_data):
        selenium = deepcopy(api_data)
        for name in (
            "boiler_hysteresis", "max_power_operating_time", "medium_power_operating_time",
            "min_power_operating_time", "standby_time", "boiler_efficiency"
        ):
            setattr(selenium.boiler, name, None)
        selenium.fuel.fuel_caloric_value = None
        assert DeviceDataComparator().compare(api_data, selenium) == []

    def test_enum_and_string_match(self, api_data):
        selenium = deepcopy(api_data)
        selenium.boiler.boiler_status = "Praca"
        selenium.boiler.boiler_pump_status = "Włączone"
        selenium.burner.blower_status = "Włączone"
        selenium.dhw.dhw_pump_status = "Wyłączone"
        selenium.dhw.dhw_operating_mode = "Zima"
        selenium.flow_return.return_pump_status = "Włączone"
        selenium.valve.valve_pump_status = "Włączone"
        selenium.valve.valve_operating_mode = "Pogodowy grzejnikowy"
        assert DeviceDataComparator().compare(api_data, selenium) == []

    @pytest.mark.parametrize("mode", [
        ValveOperatingMode.WEATHER_RADIATOR,
        ValveOperatingMode.WEATHER_UNDERFLOOR,
    ])
    def test_weather_valve_setting_is_ignored(self, api_data, mode):
        api_data.valve.valve_operating_mode = mode
        selenium = deepcopy(api_data)
        selenium.valve.valve_operating_mode = mode.value
        selenium.valve.valve_setting = 0
        assert DeviceDataComparator().compare(api_data, selenium) == []

    @pytest.mark.parametrize("mode", [
        ValveOperatingMode.NORMAL_RADIATOR,
        ValveOperatingMode.NORMAL_UNDERFLOOR,
    ])
    def test_manual_valve_setting_is_compared(self, api_data, mode):
        api_data.valve.valve_operating_mode = mode
        selenium = deepcopy(api_data)
        selenium.valve.valve_operating_mode = mode.value
        selenium.valve.valve_setting = 0
        result = DeviceDataComparator().compare(api_data, selenium)
        assert len(result) == 1
        assert "valve.valve_setting" in result[0]

    def test_different_valve_modes_are_reported(self, api_data):
        selenium = deepcopy(api_data)
        selenium.valve.valve_operating_mode = ValveOperatingMode.NORMAL_RADIATOR.value
        result = DeviceDataComparator().compare(api_data, selenium)
        assert len(result) == 1
        assert "valve.valve_operating_mode" in result[0]

    @pytest.mark.parametrize("value, matches", [(63, True), (62, True), (61, False)])
    def test_relative_tolerance(self, api_data, value, matches):
        selenium = deepcopy(api_data)
        selenium.boiler.boiler_temperature = value
        comparator = DeviceDataComparator()
        assert (comparator.compare(api_data, selenium) == []) is matches
        assert (comparator.compare(selenium, api_data) == []) is matches

    def test_relative_zero(self, api_data):
        selenium = deepcopy(api_data)
        api_data.burner.burner_power = selenium.burner.burner_power = 0.0
        assert DeviceDataComparator().compare(api_data, selenium) == []
        selenium.burner.burner_power = 0.1
        assert len(DeviceDataComparator().compare(api_data, selenium)) == 1

    @pytest.mark.parametrize("path, limit", [
        ("fuel.burned_fuel_amount", 1), ("burner.feeder_operating_time", 1),
        ("boiler.generated_energy_amount", 15)
    ])
    def test_absolute_tolerance(self, api_data, path, limit):
        selenium = deepcopy(api_data)
        group, name = path.split(".")
        value = getattr(getattr(api_data, group), name)
        comparator = DeviceDataComparator()
        for direction in (-1, 1):
            set_value(selenium, path, value + direction * limit)
            assert comparator.compare(api_data, selenium) == []
            set_value(selenium, path, value + direction * (limit + 1))
            assert len(comparator.compare(api_data, selenium)) == 1

    def test_all_mismatches_are_reported(self, api_data):
        selenium = deepcopy(api_data)
        selenium.boiler.boiler_setting = 71
        selenium.dhw.dhw_temperature = 42
        selenium.fuel.burned_fuel_amount += 2
        result = DeviceDataComparator().compare(api_data, selenium)
        assert len(result) == 3
        assert any("boiler.boiler_setting" in message for message in result)
        assert any("dhw.dhw_temperature" in message for message in result)
        assert any("fuel.burned_fuel_amount" in message for message in result)

    @pytest.mark.parametrize("path", [
        "dhw.dhw_hysteresis", "burner.feeder_temperature", "boiler.generated_energy_amount"
    ])
    def test_missing_common_value_is_reported(self, api_data, path):
        selenium = deepcopy(api_data)
        set_value(selenium, path, None)
        result = DeviceDataComparator().compare(api_data, selenium)
        assert len(result) == 1
        assert path in result[0]

    def test_rules_cover_all_common_fields(self, api_data):
        comparator = DeviceDataComparator()
        rules = (*comparator.EXACT_FIELDS, *comparator.RELATIVE_FIELDS, *comparator.ABSOLUTE_FIELDS)
        all_fields = {
            f"{group.name}.{field.name}"
            for group in fields(api_data)
            for field in fields(getattr(api_data, group.name))
        }
        excluded = {
            "boiler.boiler_hysteresis", "boiler.max_power_operating_time",
            "boiler.medium_power_operating_time", "boiler.min_power_operating_time",
            "boiler.standby_time", "boiler.boiler_efficiency", "fuel.fuel_caloric_value"
        }
        assert len(rules) == len(set(rules)) == 30
        assert set(rules) == all_fields - excluded
