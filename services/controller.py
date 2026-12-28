import base64
import traceback

import mariadb

import credentials
from model.enums.error_type import ErrorType
from model.notification_data import NotificationData
from services.app_data_service import AppDataService
from services.brager_api_service import BragerApiService
from services.db_service import DBService
from services.email_service import EmailService
from services.notification_service import NotificationService
from utils import date_utils
from utils.logger import logger


class Controller:
    data_service = AppDataService()
    db_service = DBService()
    email = base64.b64decode(credentials.brager_email).decode("utf-8")
    password = base64.b64decode(credentials.brager_password).decode("utf-8")

    def execute(self):
        try:
            last_fuel_level = self.data_service.get_last_fuel_level()
            # get all device data from Brager application
            try:
                device_data = BragerApiService(self.email, self.password).collect_device_data()
            except Exception:
                self._handle_error(ErrorType.READ_DATA_ERROR)
                raise

            notification_data = NotificationData(
                fuel_level=device_data.fuel.fuel_level,
                feeder_efficiency=device_data.fuel.feeder_efficiency
            )
            logger.info(f"Current fuel level: {notification_data.fuel_level}%. ")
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
