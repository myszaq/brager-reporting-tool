import json
import os

from model.enums.error_type import ErrorType
from model.enums.fuel_notification_type import FuelNotificationType
from utils.config_provider import PROJECT_ROOT_DIR


class AppDataService:
    json_file_path = os.path.join(PROJECT_ROOT_DIR, "data", "persistence.json")
    data_dict: dict

    def __init__(self):
        if self._data_file_exists():
            self._read_data_file()
        else:
            # create template for output json without any data
            last_sms_date = {
                "fuel_notification": "",
                "feeder_notification": ""
            }
            brager_api = {
                "accessToken": "",
                "expiresAt": None
            }
            last_mail_date = {
                ErrorType.READ_DATA_ERROR.value: "",
                ErrorType.SAVE_DATA_ERROR.value: ""
            }
            AppDataService.data_dict = {
                "last_read_date": "",
                "last_sms_date": last_sms_date,
                "last_mail_date": last_mail_date,
                "last_notification_type": FuelNotificationType.OK_FUEL.value,
                "last_fuel_level": 0,
                "fuel_refill_dates": [],
                "brager_api": brager_api
            }
            self.save_data_file()

    def save_data_file(self):
        json_object = json.dumps(AppDataService.data_dict, indent=4)
        os.makedirs(os.path.dirname(self.json_file_path), exist_ok=True)
        with open(self.json_file_path, "w") as output_file:
            output_file.write(json_object)

    def get_last_read_date(self) -> str | None:
        if "last_read_date" in AppDataService.data_dict:
            return AppDataService.data_dict["last_read_date"]
        return None

    def set_last_read_date(self, last_read_date: str):
        AppDataService.data_dict["last_read_date"] = last_read_date

    def get_last_fuel_notification_sms_date(self) -> str | None:
        if "last_sms_date" in AppDataService.data_dict:
            return AppDataService.data_dict["last_sms_date"]["fuel_notification"]
        return None

    def set_last_fuel_notification_sms_date(self, last_sms_date: str):
        AppDataService.data_dict["last_sms_date"]["fuel_notification"] = last_sms_date

    def get_last_feeder_notification_sms_date(self) -> str | None:
        if "last_sms_date" in AppDataService.data_dict:
            return AppDataService.data_dict["last_sms_date"]["feeder_notification"]
        return None

    def set_last_feeder_notification_sms_date(self, last_sms_date: str):
        AppDataService.data_dict["last_sms_date"]["feeder_notification"] = last_sms_date

    def get_last_notification_type(self) -> FuelNotificationType | None:
        if "last_notification_type" in AppDataService.data_dict:
            return FuelNotificationType(AppDataService.data_dict["last_notification_type"])
        return None

    def set_last_notification_type(self, notification_type: FuelNotificationType):
        AppDataService.data_dict["last_notification_type"] = notification_type.value

    def get_last_mail_date(self, error_type: ErrorType) -> str | None:
        if "last_mail_date" in AppDataService.data_dict:
            return AppDataService.data_dict["last_mail_date"][error_type.value]
        return None

    def set_last_mail_date(self, last_mail_date: str, error_type: ErrorType):
        AppDataService.data_dict["last_mail_date"][error_type.value] = last_mail_date

    def get_last_fuel_level(self) -> int | None:
        if "last_fuel_level" in AppDataService.data_dict:
            return AppDataService.data_dict["last_fuel_level"]
        return None

    def set_last_fuel_level(self, last_fuel_level: int):
        AppDataService.data_dict["last_fuel_level"] = last_fuel_level

    def get_brager_api(self) -> dict | None:
        if "brager_api" in AppDataService.data_dict:
            return AppDataService.data_dict["brager_api"]
        return None

    def set_brager_api(self, brager_api: dict):
        AppDataService.data_dict["brager_api"] = brager_api

    def save_fuel_refill_date(self, refill_date: str):
        if "fuel_refill_dates" in AppDataService.data_dict:
            AppDataService.data_dict["fuel_refill_dates"].append(refill_date)
        else:
            AppDataService.data_dict["fuel_refill_dates"] = [refill_date]

    def _read_data_file(self):
        with open(self.json_file_path, "r") as input_file:
            AppDataService.data_dict = json.load(input_file)

    def _data_file_exists(self) -> bool:
        return os.path.exists(self.json_file_path)
