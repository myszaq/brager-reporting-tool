from typing import Any

from model.boiler_data import BoilerData
from model.burner_data import BurnerData
from model.device_data import DeviceData
from model.dhw_data import DHWData
from model.fuel_data import FuelData
from model.return_data import ReturnData
from model.valve_data import ValveData
from page_objects.bragerconnect.components_page import AboutDevicePage, BlowerPage, BoilerPage, BurnerPage, DHWPage, FeederPage, ValvePage
from page_objects.bragerconnect.dashboard_page import DashboardPage
from page_objects.bragerconnect.modules_page import ModulesPage
from services.browser_client import BrowserClient
from services.login_service import LoginService
from utils import utils
from utils.config_provider import ConfigProvider
from utils.logger import logger
from utils.selenium_helpers import SeleniumHelpers


class BragerService:
    page_url = ConfigProvider.get_brager_config_option("brager_url")
    module_name = ConfigProvider.get_brager_config_option("module_name")

    def __init__(self):
        self.sh = None
        self.temp_data: dict[str, Any] = {}
        self._driver = None
        self._modules_page = None
        self._dashboard_page = None

    def collect_device_data(self) -> DeviceData:
        logger.info("Connecting to BragerOne application.")
        with BrowserClient(headless=True) as client:
            self._driver = client.driver
            self._dashboard_page = DashboardPage(client.driver)
            self._modules_page = ModulesPage(client.driver)
            self.sh = SeleniumHelpers(client.driver)

            client.driver.set_page_load_timeout(30)
            try:
                try:
                    utils.run_method_with_retry(client.open, self.page_url, on_retry=client.refresh)
                except Exception as e:
                    logger.error(f"Could not open page {self.page_url}! Exception: %s", e)
                    raise

                login_service = LoginService(client)
                utils.run_method_with_retry(login_service.brager_login, on_retry=self.sh.refresh_page)
                utils.run_method_with_retry(self._dashboard_page.wait_for_dashboard_loaded, self.module_name, on_retry=self.sh.refresh_page)
                logger.info("Reading device data from BragerOne application.")

                # collect available data from the dashboard or specific components pages
                boiler_data = self._get_boiler_data()
                return_data = self._get_return_data()
                burner_data = self._get_burner_data()
                valve_data = self._get_valve_data()
                dhw_data = self._get_dhw_data()
                fuel_data = self._get_fuel_data()

                # do not break collecting data if there was an error during log out
                try:
                    self._dashboard_page.logout()
                except Exception as e:
                    logger.error(f"Logging out from the application failed! Exception: %s", e)

                logger.info("Device data has been read and collected successfully.")
                return DeviceData(
                    boiler=boiler_data,
                    valve=valve_data,
                    dhw=dhw_data,
                    flow_return=return_data,
                    burner=burner_data,
                    fuel=fuel_data
                )
            except Exception as e:
                logger.error("Could not collect device data from Brager page! Exception: %s", e, exc_info=True)
                self.sh.save_screenshot("logs/error_screenshot.png")
                raise

    def _get_boiler_data(self) -> BoilerData:
        boiler_temperature = self._dashboard_page.get_boiler_temperature()
        boiler_setting = self._dashboard_page.get_boiler_setting()
        boiler_status = self._dashboard_page.get_boiler_status()
        boiler_pump_status = self._dashboard_page.get_boiler_pump_status()
        self.temp_data["fuel_level"] = self._dashboard_page.get_fuel_level()
        self.temp_data["return_temperature"] = self._dashboard_page.get_return_temperature()
        self.temp_data["return_pump_status"] = self._dashboard_page.get_return_pump_status()

        # the remaining data require opening specific components pages
        utils.run_method_with_retry(self._modules_page.open_components_page, on_retry=self.sh.refresh_page)

        boiler_page = BoilerPage(self._driver)
        outdoor_temperature = boiler_page.get_outdoor_temperature()

        about_device_page = AboutDevicePage(self._driver)
        generated_energy_amount = about_device_page.get_generated_energy_amount()

        return BoilerData(boiler_temperature=boiler_temperature, boiler_setting=boiler_setting, boiler_status=boiler_status,
                          boiler_pump_status=boiler_pump_status, outdoor_temperature=outdoor_temperature,
                          generated_energy_amount=generated_energy_amount)

    def _get_valve_data(self) -> ValveData:
        valve_page = ValvePage(self._driver)
        temperature = valve_page.get_valve_temperature()
        setting = valve_page.get_valve_setting()
        pump_status = valve_page.get_valve_pump_status()
        operating_mode = valve_page.get_valve_operating_mode()

        return ValveData(valve_temperature=temperature, valve_setting=setting, valve_pump_status=pump_status,
                         valve_operating_mode=operating_mode)

    def _get_dhw_data(self) -> DHWData:
        dhw_page = DHWPage(self._driver)
        temperature = dhw_page.get_dhw_temperature()
        setting = dhw_page.get_dhw_setting()
        pump_status = dhw_page.get_dhw_pump_status()
        operating_mode = dhw_page.get_dhw_operating_mode()
        hysteresis = dhw_page.get_dhw_hysteresis()

        return DHWData(dhw_temperature=temperature, dhw_setting=setting, dhw_pump_status=pump_status,
                       dhw_operating_mode=operating_mode, dhw_hysteresis=hysteresis)

    def _get_return_data(self) -> ReturnData:
        return_temperature: float | None = self.temp_data.get("return_temperature")
        if return_temperature is None:
            raise ValueError("The parameter return_temperature was not retrieved correctly.")

        return_pump_status: str | None = self.temp_data.get("return_pump_status")
        if return_pump_status is None:
            raise ValueError("The parameter return_pump_status was not retrieved correctly.")

        return ReturnData(return_temperature=return_temperature, return_pump_status=return_pump_status)

    def _get_burner_data(self) -> BurnerData:
        burner_page = BurnerPage(self._driver)

        flame_brightness = burner_page.get_flame_brightness()
        ignition_count = burner_page.get_ignition_count()
        burner_power = burner_page.get_burner_power()
        self.temp_data["burned_fuel_in_24h"] = burner_page.get_burned_fuel_in_24h()

        blower_page = BlowerPage(self._driver)
        blower_efficiency = blower_page.get_blower_efficiency()
        blower_max_efficiency = blower_page.get_blower_max_efficiency()
        blower_status = blower_page.get_blower_status()

        feeder_page = FeederPage(self._driver)
        feeder_operating_time = feeder_page.get_feeder_operating_time()
        feeder_temperature = feeder_page.get_feeder_temperature()
        self.temp_data["burned_fuel_amount"] = feeder_page.get_burned_fuel_amount()
        max_burner_power = feeder_page.get_max_burner_power()
        self.temp_data["feeder_efficiency"] = feeder_page.get_feeder_efficiency()

        return BurnerData(burner_power=burner_power, flame_brightness=flame_brightness,
                          blower_efficiency=blower_efficiency, blower_max_efficiency=blower_max_efficiency,
                          blower_status=blower_status, ignition_count=ignition_count, max_burner_power=max_burner_power,
                          feeder_temperature=feeder_temperature, feeder_operating_time=feeder_operating_time)

    def _get_fuel_data(self) -> FuelData:
        fuel_level: int | None = self.temp_data.get("fuel_level")
        if fuel_level is None:
            raise ValueError("The parameter fuel_level was not retrieved correctly.")

        burned_fuel_amount: int | None = self.temp_data.get("burned_fuel_amount")
        if burned_fuel_amount is None:
            raise ValueError("The parameter burned_fuel_amount was not retrieved correctly.")

        burned_fuel_in_24h: float | None = self.temp_data.get("burned_fuel_in_24h")
        if burned_fuel_in_24h is None:
            raise ValueError("The parameter burned_fuel_in_24h was not retrieved correctly.")

        feeder_efficiency = self.temp_data.get("feeder_efficiency")
        if feeder_efficiency is None:
            raise ValueError("The parameter feeder_efficiency was not retrieved correctly.")

        return FuelData(fuel_level=fuel_level, burned_fuel_amount=burned_fuel_amount,
                        burned_fuel_in_24h=burned_fuel_in_24h, feeder_efficiency=feeder_efficiency)
