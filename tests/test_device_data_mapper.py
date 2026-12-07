import json
from dataclasses import asdict
from pathlib import Path

import pytest
import yaml

from model.device_data import DeviceData
from services.device_data_mapper import DeviceDataMapper, ParameterValidationError

FIXTURES = Path(__file__).parent / "api_fixtures"
OFF = "Wyłączone"
ON = "Włączone"


def load_snapshot(name):
    """Load a recorded module payload, without the outer device ID."""
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def mapper():
    return DeviceDataMapper()


@pytest.fixture
def parameters():
    # Fresh dictionary for every test; mutations never leak to other tests.
    return load_snapshot("normal_work")


class TestDeviceDataMapper:

    def test_normal_work_snapshot(self, mapper, parameters):
        """Check every model field against independently specified values."""
        data = mapper.map(parameters)
        assert isinstance(data, DeviceData)
        assert asdict(data) == {
            "boiler": {
                "boiler_temperature": 67.0, "boiler_setting": 70,
                "boiler_status": "Praca", "boiler_pump_status": ON,
                "outdoor_temperature": 5.5, "boiler_hysteresis": 15,
                "generated_energy_amount": 42616.148,
                "max_power_operating_time": 604, "medium_power_operating_time": 1365,
                "min_power_operating_time": 621, "standby_time": 4043,
                "boiler_efficiency": 87,
            },
            "valve": {
                "valve_temperature": 35.0, "valve_setting": 34,
                "valve_pump_status": ON, "valve_operating_mode": "Pogodowy grzejnikowy",
            },
            "dhw": {
                "dhw_temperature": 44.0, "dhw_setting": 40,
                "dhw_pump_status": OFF, "dhw_operating_mode": "Zima", "dhw_hysteresis": 5,
            },
            "flow_return": {"return_temperature": 58.0, "return_pump_status": ON},
            "burner": {
                "burner_power": 10.5, "flame_brightness": 100, "blower_efficiency": 21,
                "blower_max_efficiency": 45, "blower_status": ON, "ignition_count": 2921,
                "max_burner_power": 27.5, "feeder_temperature": 44.0,
                "feeder_operating_time": 55732,
            },
            "fuel": {
                "fuel_level": 67, "burned_fuel_amount": 10106, "burned_fuel_in_24h": 62.7,
                "feeder_efficiency": 10.1, "fuel_caloric_value": 5.0,
            },
        }
        assert type(data.boiler.boiler_temperature) is float
        assert type(data.burner.feeder_operating_time) is int
        assert type(data.fuel.feeder_efficiency) is float
        assert isinstance(data.burner.blower_status, str)

    @pytest.mark.parametrize("name,blower,co,dhw,ret,temps", [
        ("diagnostic_1", OFF, OFF, OFF, OFF, (63, 49, 42.5, 39.5, 20.5, 4)),
        ("diagnostic_2", ON, ON, OFF, OFF, (62.5, 33.5, 42.5, 36, 18, 4)),
        ("diagnostic_3", ON, OFF, ON, OFF, (62.5, 38.5, 42, 35.5, 17.5, 4.5)),
        ("diagnostic_4", OFF, OFF, OFF, ON, (62, 50, 42.5, 38.5, 17, 4)),
        ("diagnostic_5", OFF, OFF, OFF, OFF, (59, 49.5, 43, 39.5, 17, 4)),
    ])
    def test_diagnostic_snapshots(self, mapper, name, blower, co, dhw, ret, temps):
        data = mapper.map(load_snapshot(name))
        assert data.boiler.boiler_status == "Stop"
        assert data.burner.blower_status == blower
        assert data.boiler.boiler_pump_status == co
        assert data.dhw.dhw_pump_status == dhw
        assert data.flow_return.return_pump_status == ret
        assert data.valve.valve_pump_status == OFF
        assert data.burner.blower_efficiency == 0
        assert data.burner.burner_power == 0.0
        assert data.burner.feeder_operating_time == 55751
        assert data.boiler.generated_energy_amount == 42632.876
        assert data.burner.ignition_count == 2922
        assert data.fuel.burned_fuel_amount == 10109
        assert (data.boiler.boiler_temperature, data.flow_return.return_temperature,
                data.dhw.dhw_temperature, data.valve.valve_temperature,
                data.burner.feeder_temperature, data.boiler.outdoor_temperature) == temps
        assert all(value is not None for section in asdict(data).values() for value in section.values())

    @pytest.mark.parametrize("code,expected", [(1, OFF), (3, ON), (9, ON)])
    @pytest.mark.parametrize("key,section,field", [
        ("s10", "burner", "blower_status"), ("s11", "boiler", "boiler_pump_status"),
        ("s12", "flow_return", "return_pump_status"), ("s19", "dhw", "dhw_pump_status"),
        ("s21", "valve", "valve_pump_status"),
    ])
    def test_component_flags(self, mapper, parameters, code, expected, key, section, field):
        parameters["P5"][key]["value"] = code
        assert getattr(getattr(mapper.map(parameters), section), field) == expected

    @pytest.mark.parametrize("code", [0, 2, 4, 8, 11, -1, 1.5, True, "3", None])
    def test_unsupported_component_flags(self, mapper, parameters, code):
        parameters["P5"]["s10"]["value"] = code
        with pytest.raises(ParameterValidationError, match=r"burner\.blower_status"):
            mapper.map(parameters)

    @pytest.mark.parametrize("phase,expected", [
        (0x0000, "Stop"), (0x0100, "Czyszczenie"), (0x0200, "Rozpalanie"),
        (0x0300, "Praca"), (0x0400, "Wygaszanie"), (0x0500, "Postój"),
        (0x0600, "Podtrzymanie"), (0x0700, "Przedmuch"), (0x0800, "Stabilizacja"),
    ])
    def test_boiler_phase(self, mapper, parameters, phase, expected):
        parameters["P5"]["s4"]["value"] = 0x20
        parameters["P5"]["s5"]["value"] = 0x1000 | phase
        assert mapper.map(parameters).boiler.boiler_status == expected

    @pytest.mark.parametrize("general,expected", [(0, "Stop"), (1, "Praca"), (32, "Stop")])
    def test_boiler_fallback(self, mapper, parameters, general, expected):
        for key in ("s4", "s5", "s40"):
            parameters["P5"][key]["value"] = 0
        parameters["P5"]["s0"]["value"] = general
        assert mapper.map(parameters).boiler.boiler_status == expected

    @pytest.mark.parametrize("changes", [
        {"s5": 0x0900}, {"s5": 0x0800}, {"s0": 32, "s5": 0x0300},
        {"s4": 0, "s40": 0, "s0": 0x2001},
    ])
    def test_unsupported_boiler_states(self, mapper, parameters, changes):
        for key, value in changes.items():
            parameters["P5"][key]["value"] = value
        with pytest.raises(ParameterValidationError, match=r"boiler\.boiler_status"):
            mapper.map(parameters)

    def test_unsupported_combustion_mode(self, mapper, parameters):
        parameters["P6"]["x13"]["value"] = 2
        parameters["P6"]["v13"]["value"] = 2
        with pytest.raises(ParameterValidationError, match="Unsupported combustion mode"):
            mapper.map(parameters)

    def test_unsupported_p100_override(self, mapper, parameters):
        parameters["P100"] = {"v0": {"value": 0}}
        with pytest.raises(ParameterValidationError, match="Unsupported P100 status override"):
            mapper.map(parameters)

    @pytest.mark.parametrize("mode,expected,setting", [
        (0, "Wyłączony", 0), (1, "Normalny podłogowy", 40),
        (2, "Pogodowy podłogowy", 34), (3, "Normalny grzejnikowy", 40),
        (4, "Pogodowy grzejnikowy", 34),
    ])
    def test_valve_modes(self, mapper, parameters, mode, expected, setting):
        parameters["P6"]["v52"]["value"] = mode
        if mode in (0, 1, 3):
            del parameters["P6"]["v130"]  # Inactive input must not be required.
        data = mapper.map(parameters)
        assert data.valve.valve_operating_mode == expected
        assert data.valve.valve_setting == setting

    @pytest.mark.parametrize("mode,expected", [(0, "Wyłączony"), (1, "Zima"),
                                               (2, "Lato"), (3, "Automatyczny Zima/Lato")])
    def test_dhw_modes(self, mapper, parameters, mode, expected):
        parameters["P6"]["v46"]["value"] = mode
        assert mapper.map(parameters).dhw.dhw_operating_mode == expected

    @pytest.mark.parametrize("key,value,field", [("v52", 5, "valve.valve_setting"),
                                                ("v46", 4, "dhw.dhw_operating_mode"),
                                                ("v130", 0, "valve.valve_setting"),
                                                ("v130", 76, "valve.valve_setting")])
    def test_invalid_operating_modes_or_setpoint(self, mapper, parameters, key, value, field):
        parameters["P6"][key]["value"] = value
        if key in ("v52", "v46"):
            parameters["P6"]["x" + key[1:]]["value"] = value
        with pytest.raises(ParameterValidationError, match=field.replace(".", r"\.")):
            mapper.map(parameters)

    @pytest.mark.parametrize("low,high,expected", [(0, 0, 0), (32767, 0, 32767),
        (-32768, 0, 32768), (-1, 0, 65535), (65535, 0, 65535),
        (0, 1, 65536), (-1, 1, 131071), (0, 401, 26279936)])
    def test_feeder_counter_words(self, mapper, parameters, low, high, expected):
        parameters["P4"]["v59"]["value"] = low
        parameters["P4"]["v60"]["value"] = high
        assert mapper.map(parameters).burner.feeder_operating_time == expected

    @pytest.mark.parametrize("low,high,expected", [(0, 0, 0), (-1, 0, 65535), (1, 1, 65537)])
    def test_fuel_counter_words(self, mapper, parameters, low, high, expected):
        parameters["P4"]["v61"]["value"] = low
        parameters["P4"]["v62"]["value"] = high
        assert mapper.map(parameters).fuel.burned_fuel_amount == expected

    @pytest.mark.parametrize("low,high", [(-32769, 0), (65536, 0), (0, 65536),
                                           (0, -32769), (1.5, 0), (0, 1.5), (65, 401)])
    def test_invalid_feeder_counter(self, mapper, parameters, low, high):
        parameters["P4"]["v59"]["value"] = low
        parameters["P4"]["v60"]["value"] = high
        with pytest.raises(ParameterValidationError, match=r"burner\.feeder_operating_time"):
            mapper.map(parameters)

    @pytest.mark.parametrize("raw,expected", [("Energia: 0000000,000 kWh", 0.0),
        ("Energia: 0000001,005 kWh", 1.005), ("Energia: 9999999,999 kWh", 9999999.999)])
    def test_energy_format(self, mapper, parameters, raw, expected):
        parameters["P11"]["v7"]["value"] = raw
        assert mapper.map(parameters).boiler.generated_energy_amount == expected

    @pytest.mark.parametrize("raw", [None, 42.5, "42,123", "Energia: 42.123 kWh",
        "Energia: 42,12 kWh", "Energia: 42,123 Wh", "Energia: -1,000 kWh",
        "Energia: 10000000,000 kWh", "Energia: 42,123 kWh\n"])
    def test_invalid_energy_format(self, mapper, parameters, raw):
        parameters["P11"]["v7"]["value"] = raw
        with pytest.raises(ParameterValidationError, match=r"boiler\.generated_energy_amount"):
            mapper.map(parameters)

    @pytest.mark.parametrize("raw", [None, True, "67", float("nan"), float("inf"),
                                      float("-inf"), [], {}, -0.5, 90.5])
    def test_invalid_temperature(self, mapper, parameters, raw):
        parameters["P4"]["v0"]["value"] = raw
        with pytest.raises(ParameterValidationError, match=r"boiler\.boiler_temperature"):
            mapper.map(parameters)

    @pytest.mark.parametrize("group,key,value,field", [
        ("P4", "v8", 100.5, "fuel.fuel_level"),
        ("P4", "v43", 1.5, "burner.ignition_count"),
        ("P4", "v43", -1, "burner.ignition_count"),
        ("P4", "v3", 61, "burner.feeder_temperature"),
        ("P4", "u0", 5, "boiler.boiler_temperature"),
        ("P6", "v9", 4, "boiler.boiler_hysteresis"),
        ("P6", "n9", 21, "boiler.boiler_hysteresis"),
        ("P6", "x9", 14, "boiler.boiler_hysteresis"),
        ("P10", "x2", 274, "burner.max_burner_power"),
        ("P10", "v5", 221, "fuel.feeder_efficiency"),
        ("P10", "x5", 300, "fuel.feeder_efficiency"), # Expanded API limit; BRT limit still applies.
    ])
    def test_validation(self, mapper, parameters, group, key, value, field):
        parameters[group][key]["value"] = value
        if group == "P10" and key == "x5":
            parameters[group]["v5"]["value"] = 230  # API accepts, BRT policy rejects.
        with pytest.raises(ParameterValidationError, match=field.replace(".", r"\.")):
            mapper.map(parameters)

    @pytest.mark.parametrize("group,key,field", [("P4", "v0", "boiler.boiler_temperature"),
        ("P4", "u0", "boiler.boiler_temperature"), ("P6", "n9", "boiler.boiler_hysteresis"),
        ("P10", "x2", "burner.max_burner_power"), ("P11", "v7", "boiler.generated_energy_amount"),
        ("P4", "v60", "burner.feeder_operating_time"), ("P6", "v130", "valve.valve_setting")])
    def test_missing_parameter(self, mapper, parameters, group, key, field):
        del parameters[group][key]
        with pytest.raises(ParameterValidationError, match=field.replace(".", r"\.")):
            mapper.map(parameters)

    def test_missing_group(self, mapper, parameters):
        del parameters["P10"]
        with pytest.raises(ParameterValidationError, match=r"burner\.max_burner_power"):
            mapper.map(parameters)

    def test_zero_and_boundary_values(self, mapper, parameters):
        for key, value in {"v0": 90, "v4": -50, "v8": 0, "v43": 0, "v39": 0}.items():
            parameters["P4"][key]["value"] = value
        data = mapper.map(parameters)
        assert data.boiler.boiler_temperature == 90.0
        assert data.boiler.outdoor_temperature == -50.0
        assert data.fuel.fuel_level == 0
        assert data.burner.ignition_count == 0
        assert data.boiler.max_power_operating_time == 0

    @pytest.mark.parametrize("change", ["missing_section", "extra_section", "missing_field", "extra_field"])
    def test_mapping_schema(self, tmp_path, change):
        mapping = yaml.safe_load(DeviceDataMapper.MAPPING_PATH.read_text(encoding="utf-8"))
        if change == "missing_section":
            del mapping["fuel"]
        elif change == "extra_section":
            mapping["extra"] = {}
        elif change == "missing_field":
            del mapping["boiler"]["boiler_efficiency"]
        else:
            mapping["boiler"]["extra"] = {}
        path = tmp_path / "mapping.yml"
        path.write_text(yaml.safe_dump(mapping), encoding="utf-8")
        with pytest.raises(ParameterValidationError, match="Invalid mapping"):
            DeviceDataMapper(path)

    def test_does_not_mutate_input(self, mapper, parameters):
        original = load_snapshot("normal_work")
        mapper.map(parameters)
        assert parameters == original
