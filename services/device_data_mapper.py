from dataclasses import fields
from math import isfinite
from pathlib import Path
from re import fullmatch
from typing import Any, Callable, TypeAlias

import yaml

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

Parameters: TypeAlias = dict[str, dict[str, dict[str, Any]]]
ParameterSpec: TypeAlias = dict[str, Any]
Number: TypeAlias = int | float
RawValue: TypeAlias = Number | str
MappedValue: TypeAlias = int | float | str
Decoder: TypeAlias = Callable[[RawValue, Parameters, ParameterSpec], MappedValue]


class DeviceDataMapper:
    """Map Brager API snapshots to the existing BRT data model."""
    MAPPING_PATH = Path(__file__).resolve().parent.parent / "resources" / "brager_parameters_mapping.yml"
    MODELS = {
        "boiler": BoilerData,
        "valve": ValveData,
        "dhw": DHWData,
        "flow_return": ReturnData,
        "burner": BurnerData,
        "fuel": FuelData,
    }

    def __init__(self, mapping_path: Path | None = None):
        """Load the YAML mapping and verify that it matches the data model."""
        with open(mapping_path or self.MAPPING_PATH, encoding="utf-8") as file:
            self._mapping = yaml.safe_load(file)

        if not isinstance(self._mapping, dict) or self._mapping.keys() != self.MODELS.keys():
            raise ParameterValidationError("Invalid mapping sections.")

        for section, model in self.MODELS.items():
            if self._mapping[section].keys() != {field.name for field in fields(model)}:
                raise ParameterValidationError(f"Invalid mapping fields: {section}.")

        self._decoders: dict[str, Decoder] = {
            "component_status": self._decode_component_status,
            "generated_energy": self._decode_generated_energy,
            "boiler_status": self._decode_boiler_status,
            "uint32_counter": self._decode_uint32_counter,
            "valve_setting": self._decode_valve_setting,
            "valve_operating_mode": self._decode_valve_operating_mode,
            "dhw_operating_mode": self._decode_dhw_operating_mode,
        }

    def map(self, parameters: Parameters) -> DeviceData:
        """Convert a module snapshot into DeviceData or raise ParameterValidationError.
        No partial result is returned when any required field fails validation.
        """
        result = {}
        for section, model in self.MODELS.items():
            values = {}
            for name, spec in self._mapping[section].items():
                try:
                    values[name] = self._map_parameter(parameters, spec)
                except (ValueError, TypeError, KeyError, OverflowError, ZeroDivisionError) as ex:
                    raise ParameterValidationError(
                        f"{section}.{name} ({spec.get('group')}.{spec.get('parameter')}): {ex}"
                    ) from ex
            result[section] = model(**values)

        return DeviceData(**result)

    def _number(self, value: Any) -> Number:
        """Accept finite JSON numbers only, excluding booleans and strings."""
        if type(value) not in (int, float) or not isfinite(value):
            raise ParameterValidationError(f"Expected finite number, got {value!r}.")

        return value

    def _integer(self, value: Any) -> int:
        """Convert an integral number to int without truncating fractions."""
        value = self._number(value)
        if value != int(value):
            raise ParameterValidationError(f"Expected integer, got {value!r}.")

        return int(value)

    def _validate_range(self, value: Any, minimum: Number | None = None, maximum: Number | None = None) -> Number:
        """Check inclusive lower and upper limits, if specified."""
        value = self._number(value)
        if minimum is not None and value < self._number(minimum):
            raise ParameterValidationError(f"{value} below minimum {minimum}.")
        if maximum is not None and value > self._number(maximum):
            raise ParameterValidationError(f"{value} above maximum {maximum}.")

        return value

    def _read(self, parameters: Parameters, spec: ParameterSpec) -> RawValue:
        """Read an API value and validate its declared raw type, unit and limits."""
        group = parameters[spec["group"]]
        parameter = spec["parameter"]
        raw = group[parameter]["value"]

        if spec.get("raw_type", "number") == "str":
            if not isinstance(raw, str):
                raise ParameterValidationError(f"Expected string, got {raw!r}.")
            return raw

        value = self._number(raw)
        if "unit_code" in spec:
            unit = group["u" + parameter[1:]]["value"]
            if self._integer(unit) != spec["unit_code"]:
                raise ParameterValidationError(f"{parameter}: unexpected unit code {unit!r}.")
        if spec["group"] in ("P6", "P10") and spec.get("validate_api_range", True):
            minimum = group["n" + parameter[1:]]["value"]
            maximum = group["x" + parameter[1:]]["value"]

            if self._number(minimum) > self._number(maximum):
                raise ParameterValidationError(f"{parameter}: invalid API range.")
            self._validate_range(value, minimum, maximum)

        return value

    def _map_parameter(self, parameters: Parameters, spec: ParameterSpec) -> MappedValue:
        """Decode or scale one raw value, validate it and enforce its target type."""
        raw = self._read(parameters, spec)
        if "decoder" in spec:
            value = self._decoders[spec["decoder"]](raw, parameters, spec)
        else:
            value = self._number(raw) / spec["divisor"] if "divisor" in spec else self._number(raw)

        # Valve decoder validates the active setpoint itself; 0 is a disabled sentinel.
        if spec.get("decoder") != "valve_setting" and ("min" in spec or "max" in spec):
            self._validate_range(value, spec.get("min"), spec.get("max"))
        if spec["type"] == "int":
            return self._integer(value)
        if spec["type"] == "float":
            return float(self._number(value))
        if spec["type"] == "str" and isinstance(value, str):
            return value

        raise ParameterValidationError(f"Invalid target type or value: {spec['type']}.")

    def _input(self, parameters: Parameters, spec: ParameterSpec, name: str) -> Number:
        """Read an additional parameter declared in a decoder's inputs section."""
        input_spec = spec["inputs"][name]
        value = self._read(parameters, input_spec)

        return self._validate_range(value, input_spec.get("min"), input_spec.get("max"))

    def _decode_component_status(self, raw: RawValue, _parameters: Parameters, _spec: ParameterSpec) -> ComponentStatus:
        """Normalize observed automatic and manual component activity to ON/OFF.

        Bit 0 indicates availability, bit 1 automatic activity and bit 3
        manual activity. Reject all combinations not verified on this controller.
        """
        code = self._integer(raw)
        if code not in (1, 3, 9):
            raise ParameterValidationError(f"Unsupported component flags {code:#06x}.")

        return ComponentStatus.ON if code & 0x0A else ComponentStatus.OFF

    def _decode_generated_energy(self, raw: RawValue, _parameters: Parameters, _spec: ParameterSpec) -> float:
        """Parse the Polish cumulative energy reading in kWh."""
        if not isinstance(raw, str):
            raise ParameterValidationError(f"Expected energy string, got {raw!r}.")

        match = fullmatch(r"Energia: ([0-9]+),([0-9]{3}) kWh", raw)
        if match is None:
            raise ParameterValidationError(f"Invalid energy reading: {raw!r}.")

        return float(f"{match.group(1)}.{match.group(2)}")

    def _decode_valve_operating_mode(self, raw: RawValue, _parameters: Parameters, _spec: ParameterSpec) -> ValveOperatingMode:
        """Translate the numeric valve mode into the existing BRT enum."""
        modes = {
            0: ValveOperatingMode.OFF,
            1: ValveOperatingMode.NORMAL_UNDERFLOOR,
            2: ValveOperatingMode.WEATHER_UNDERFLOOR,
            3: ValveOperatingMode.NORMAL_RADIATOR,
            4: ValveOperatingMode.WEATHER_RADIATOR,
        }
        code = self._integer(raw)
        if code not in modes:
            raise ParameterValidationError(f"Unknown valve operating mode {code}.")

        return modes[code]

    def _decode_dhw_operating_mode(self, raw: RawValue, _parameters: Parameters,
                                   _spec: ParameterSpec) -> DHWOperatingMode:
        """Translate the numeric DHW mode into the existing BRT enum."""
        modes = {
            0: DHWOperatingMode.OFF,
            1: DHWOperatingMode.WINTER,
            2: DHWOperatingMode.SUMMER,
            3: DHWOperatingMode.AUTOMATIC,
        }
        code = self._integer(raw)
        if code not in modes:
            raise ParameterValidationError(f"Unknown DHW operating mode {code}.")

        return modes[code]

    def _decode_boiler_status(self, raw: RawValue, parameters: Parameters, spec: ParameterSpec) -> BoilerStatus:
        """Decode pellet burner phases and supported controller fallback states.

        The HT Tronic 900 snapshots use combustion mode 1. Burner phase bits
        take precedence when the controller advertises an applicable burner.
        Other combustion modes and unsupported controller states fail explicitly.
        """
        status = self._integer(raw)
        controller = self._integer(self._input(parameters, spec, "controller_flags"))
        # P5.s40 is the scraper/actuator status; retain the frontend's bit-0 condition.
        burner = self._integer(self._input(parameters, spec, "burner_flags"))
        mode = self._integer(self._input(parameters, spec, "combustion_mode"))
        general = self._integer(self._input(parameters, spec, "general_status"))
        context = (f"P5.s5={status:#06x}, P5.s4={controller:#06x}, "
                   f"P5.s40={burner:#06x}, P6.v13={mode}, P5.s0={general:#06x}")

        if parameters.get("P100", {}).get("v0", {}).get("value") is not None:
            raise ParameterValidationError(f"Unsupported P100 status override: {context}.")
        if mode != 1:
            raise ParameterValidationError(f"Unsupported combustion mode: {context}.")

        states = {
            0x0000: BoilerStatus.STOP,
            0x0100: BoilerStatus.CLEANING,
            0x0200: BoilerStatus.IGNITING,
            0x0300: BoilerStatus.WORK,
            0x0400: BoilerStatus.DAMPING,
            0x0500: BoilerStatus.STANDBY,
            0x0600: BoilerStatus.SUSTAIN,
            0x0700: BoilerStatus.BLOW,
            0x0800: BoilerStatus.STABILISATION,
        }
        # Bits 8–11 describe the burner phase. Other bits carry separate flags.
        phase = status & 0x0F00
        # P5.s0 bit 5 denotes output testing. BRT keeps the existing Stop status.
        if general & 0x20:
            if phase == 0:
                return BoilerStatus.STOP
            raise ParameterValidationError(f"Unexpected burner phase in test mode: {context}.")

        if controller & 0x20 or burner & 0x01:
            # The second availability branch supports phases 0–7 only.
            if phase in states and (controller & 0x20 or phase != 0x0800):
                return states[phase]
            raise ParameterValidationError(f"Unsupported burner phase: {context}.")

        # General controller status is used only when no burner rule applies.
        if general == 0:
            return BoilerStatus.STOP
        if general & 0x01 and not general & 0x2000:
            return BoilerStatus.WORK

        raise ParameterValidationError(f"Unsupported boiler status: {context}.")

    def _decode_uint32_counter(self, raw: RawValue, parameters: Parameters, spec: ParameterSpec) -> int:
        """Combine two 16-bit words into an unsigned 32-bit counter.

        API words may be represented as signed 16-bit integers. Mask each
        word after checking its range to recover its unsigned representation.
        """
        low = self._integer(raw)
        high = self._integer(self._input(parameters, spec, "high_word"))
        self._validate_range(low, -32768, 65535)
        self._validate_range(high, -32768, 65535)

        return ((high & 0xFFFF) << 16) | (low & 0xFFFF)

    def _decode_valve_setting(self, raw: RawValue, parameters: Parameters, spec: ParameterSpec) -> int:
        """Select the effective valve setpoint according to the operating mode.

        Normal modes use the manual setpoint; weather modes use the controller's
        calculated setpoint. A disabled valve retains the historical zero sentinel.
        Only the active calculated setpoint is required to be valid.
        """
        mode = self._decode_valve_operating_mode(
            self._input(parameters, spec, "operating_mode"), parameters, spec)
        self._validate_range(raw, spec.get("min"), spec.get("max"))

        if mode == ValveOperatingMode.OFF:
            return 0
        if mode in (ValveOperatingMode.NORMAL_UNDERFLOOR, ValveOperatingMode.NORMAL_RADIATOR):
            return self._integer(raw)

        return self._integer(self._input(parameters, spec, "calculated_setting"))


class ParameterValidationError(ValueError):
    """Indicate missing, invalid or unsupported Brager parameter data."""
