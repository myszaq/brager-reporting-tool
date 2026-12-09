import base64
import traceback
from dataclasses import asdict, dataclass
from datetime import datetime
from pprint import pformat

import mariadb

import secrets
from model.device_data import DeviceData
from model.enums.error_type import ErrorType
from model.notification_data import NotificationData
from services.app_data_service import AppDataService
from services.brager_api_service import BragerApiService
from services.brager_service import BragerService
from services.db_service import DBService
from services.device_data_comparator import DeviceDataComparator
from services.email_service import EmailService
from services.notification_service import NotificationService
from utils import date_utils
from utils.config_provider import ConfigProvider
from utils.date_utils import SQL_DATETIME_FORMAT
from utils.logger import logger


@dataclass
class BragerData:
    fuel_level: int
    boiler_status: str
    boiler_temperature: str


class Controller:
    data_service = AppDataService()
    db_service = DBService()

    full_fuel_level = 100
    low_fuel_level = ConfigProvider.get_brager_config_option("low_fuel_level")
    critical_fuel_level = ConfigProvider.get_brager_config_option("critical_fuel_level")
    recipients_list = ConfigProvider.get_router_config_option("recipients")
    email = base64.b64decode(secrets.brager_email).decode("utf-8")
    password = base64.b64decode(secrets.brager_password).decode("utf-8")

    # noinspection PyBroadException
    def execute(self):
        try:
            last_fuel_level = self.data_service.get_last_fuel_level()
            # Collect both sources independently during the migration experiment.
            api_device_data = None
            api_started_at = datetime.now()
            try:
                api_device_data = BragerApiService(self.email, self.password).collect_device_data()
            except Exception:
                logger.exception("API data collection failed.")
                self._handle_error(ErrorType.READ_DATA_ERROR)
            api_finished_at = datetime.now()

            selenium_device_data = None
            selenium_started_at = datetime.now()
            try:
                selenium_device_data = BragerService().collect_device_data()
            except Exception:
                logger.exception("Selenium data collection failed.")
                self._handle_error(ErrorType.READ_DATA_ERROR, screenshot_path="logs/error_screenshot.png")
            selenium_finished_at = datetime.now()

            # The primary source is deliberately selected in code, not in config.yml.
            device_data = selenium_device_data
            if api_device_data is not None and selenium_device_data is not None:
                try:
                    mismatches = DeviceDataComparator().compare(api_device_data, selenium_device_data)
                    if mismatches:
                        self._report_mismatches(
                            mismatches, api_device_data, selenium_device_data, api_started_at,
                            api_finished_at, selenium_started_at, selenium_finished_at
                        )
                    else:
                        logger.info("API and Selenium device data match within the configured comparison tolerances.")
                except Exception:
                    logger.exception("Device data comparison or reporting failed.")
            else:
                logger.warning("Device data comparison skipped: one or both sources failed.")

            if device_data is None:
                logger.error("Primary data source failed. Skipping database write and fuel notifications.")
                return

            notification_data = NotificationData(
                fuel_level=device_data.fuel.fuel_level,
                boiler_status=device_data.boiler.boiler_status,
                boiler_temperature=device_data.boiler.boiler_temperature
            )
            logger.info(f"Current fuel level: {notification_data.fuel_level}%. "
                        f"Boiler temperature: {notification_data.boiler_temperature}°C. "
                        f"Boiler status: {notification_data.boiler_status}.")
            self.data_service.set_last_read_date(date_utils.get_current_datetime())
            self.data_service.set_last_fuel_level(notification_data.fuel_level)
            self.data_service.save_data_file()

            previous_full_level = last_fuel_level if (device_data.fuel.fuel_level == 100 and last_fuel_level != 100) else None
            # save the content of device_data to DB
            try:
                self.db_service.save_device_data(device_data, previous_full_level)
            except (mariadb.Error, Exception):
                self._handle_error(ErrorType.SAVE_DATA_ERROR)
                raise

            NotificationService().set_notification_data(notification_data).send_sms_notification()
        except Exception as e:
            logger.error("An error occurred during the execution of the program. Exception: %s", e, exc_info=True)

    def _report_mismatches(
        self, mismatches: list[str], api_data: DeviceData, selenium_data: DeviceData,
        api_started_at: datetime, api_finished_at: datetime,
        selenium_started_at: datetime, selenium_finished_at: datetime
    ):
        """Log and email all differences and both complete snapshots."""
        differences = "\n".join(f"- {mismatch}" for mismatch in mismatches)
        report = (
            f"Device data comparison: {len(mismatches)} mismatch(es).\n\n"
            f"API collection: {api_started_at.strftime(SQL_DATETIME_FORMAT)} - {api_finished_at.strftime(SQL_DATETIME_FORMAT)}\n"
            f"Selenium collection: {selenium_started_at.strftime(SQL_DATETIME_FORMAT)} - {selenium_finished_at.strftime(SQL_DATETIME_FORMAT)}\n\n"
            f"Mismatches:\n{differences}\n\n"
            f"API DeviceData:\n{pformat(asdict(api_data), sort_dicts=False)}\n\n"
            f"Selenium DeviceData:\n{pformat(asdict(selenium_data), sort_dicts=False)}"
        )
        logger.warning("%s", report)
        EmailService().set_error_type(ErrorType.DATA_COMPARISON_ERROR).set_error_log(report).send_email()

    def _handle_error(self, error_type: ErrorType, screenshot_path: str | None = None):
        # noinspection PyBroadException
        try:
            email_service = EmailService()
            email_service.set_error_type(error_type)
            if screenshot_path is not None:
                email_service.set_screenshot_path(screenshot_path)

            email_service.set_attachment_path("logs/app_execution.log")
            email_service.set_error_log(traceback.format_exc())
            email_service.send_email()
        except Exception:
            logger.exception("Error notification failed.")
