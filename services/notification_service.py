from model.enums.fuel_notification_type import FuelNotificationType
from model.notification_data import NotificationData
from services.app_data_service import AppDataService
from services.router_service import RouterService
from utils import date_utils
from utils.config_provider import APP_VERSION, ConfigProvider
from utils.logger import logger

LOW_FUEL_MESSAGE_TPL = ("Witaj {0}! Poziom paliwa w zasobniku kotła spadł do {1}%! "
                        "Uzupełnij proszę pellet jak najszybciej.\nBragerReportingTool {2}")
CRITICAL_FUEL_MESSAGE_TPL = ("Witaj {0}! Zostało tylko {1}% paliwa w zasobniku! Musisz natychmiast "
                             "uzupełnić pellet, w przeciwnym razie dojdzie do zatrzymania kotła.\n"
                             "BragerReportingTool {2}")
REFILL_FUEL_MESSAGE_TPL = ("Witaj {0}! Poziom pelletu został właśnie uzupełniony do 100%. Nic nie musisz robić :)\n"
                           "BragerReportingTool {1}")
FEEDER_EFFICIENCY_MESSAGE_TPL = ("Witaj {0}! Wykryto przekroczenie wydajności podajnika z max {1:.1f} kg/h do {2:.1f} kg/h!\n"
                                 "BragerReportingTool {3}")


class NotificationService:
    FULL_FUEL_LEVEL = 100
    low_fuel_level: int = ConfigProvider.get_notification_config_option("low_fuel_level")
    critical_fuel_level: int = ConfigProvider.get_notification_config_option("critical_fuel_level")
    recipients_list: list[dict[str, str]] = ConfigProvider.get_router_config_option("recipients")
    # time intervals expressed in minutes
    low_fuel_notification_interval: int = ConfigProvider.get_notification_config_option("low_fuel_notification_interval")
    critical_fuel_notification_interval: int = ConfigProvider.get_notification_config_option("critical_fuel_notification_interval")
    warning_notification_types = [FuelNotificationType.LOW_FUEL, FuelNotificationType.CRITICAL_FUEL]

    def __init__(self):
        self._data_service = AppDataService()
        self._router_service = RouterService()
        self._notification_data: NotificationData

    def set_notification_data(self, notification_data: NotificationData):
        self._notification_data = notification_data
        return self

    def send_sms_notification(self):
        self._check_feeder_efficiency()
        notification_type = self._get_notification_type()

        if notification_type not in self.warning_notification_types:
            logger.info("Currently fuel is at optimal level.")
        if not self._should_send_sms(notification_type):
            return

        current_datetime = date_utils.get_current_datetime()
        messages = {}
        if notification_type != FuelNotificationType.OK_FUEL:
            notification_message = {
                FuelNotificationType.LOW_FUEL: LOW_FUEL_MESSAGE_TPL,
                FuelNotificationType.CRITICAL_FUEL: CRITICAL_FUEL_MESSAGE_TPL,
                FuelNotificationType.REFILL_FUEL: REFILL_FUEL_MESSAGE_TPL,
            }[notification_type]
            args = (APP_VERSION,)

            if notification_type == FuelNotificationType.REFILL_FUEL:
                self._data_service.save_fuel_refill_date(current_datetime)
            else:
                args = (self._notification_data.fuel_level, *args)
            messages = self._prepare_messages(notification_message, *args)
            self._data_service.set_last_fuel_notification_sms_date(current_datetime)

        # record the attempt before the first POST, even if a later recipient fails
        self._data_service.set_last_notification_type(notification_type)
        self._data_service.save_data_file()

        if notification_type == FuelNotificationType.LOW_FUEL:
            logger.info("Detected low fuel level: %d%%! Sending SMS notification.", self._notification_data.fuel_level)
        elif notification_type == FuelNotificationType.CRITICAL_FUEL:
            logger.info("Detected critical fuel level: %d%%! Sending SMS notification.", self._notification_data.fuel_level)
        elif notification_type == FuelNotificationType.REFILL_FUEL:
            logger.info("Detected recent fuel refill. Sending SMS notification.")
        self._send_messages(messages)

    def _check_feeder_efficiency(self):
        feeder_efficiency = self._notification_data.feeder_efficiency
        if feeder_efficiency is None:
            return

        feeder_threshold = float(ConfigProvider.get_notification_config_option("feeder_efficiency_threshold"))
        last_sms_date = self._data_service.get_last_feeder_notification_sms_date()

        # skip further action if feeder efficiency is at acceptable level
        if feeder_efficiency <= feeder_threshold:
            if last_sms_date:
                self._data_service.set_last_feeder_notification_sms_date("")
                logger.info("Feeder efficiency has returned to normal level of %.1f kg/h.", feeder_efficiency)
                self._data_service.save_data_file()
            return

        current_datetime = date_utils.get_current_datetime()
        interval = ConfigProvider.get_notification_config_option("feeder_efficiency_notification_interval")

        if not self._has_notification_interval_elapsed(last_sms_date, current_datetime, interval):
            return

        # independent of the fuel alert interval, including across restarts
        messages = self._prepare_messages(FEEDER_EFFICIENCY_MESSAGE_TPL, feeder_threshold, feeder_efficiency, APP_VERSION)
        self._data_service.set_last_feeder_notification_sms_date(current_datetime)
        self._data_service.save_data_file()
        logger.info(
            "Feeder efficiency of %.1f kg/h exceeds the configured threshold of %.1f kg/h. Sending SMS notification.",
            feeder_efficiency, feeder_threshold
        )
        self._send_messages(messages)

    def _prepare_messages(self, template: str, *args) -> dict[str, str]:
        messages = {}
        for recipient in self.recipients_list:
            messages.setdefault(recipient["phone_number"], template.format(recipient["name"], *args))
        return messages

    def _send_messages(self, messages: dict[str, str]):
        for phone_number, message in messages.items():
            self._router_service.send_message(phone_number, message)

    def _should_send_sms(self, current_notification_type: FuelNotificationType) -> bool:
        last_sms_date = self._data_service.get_last_fuel_notification_sms_date()
        last_notification_type = self._data_service.get_last_notification_type()
        if not last_notification_type:
            return True

        current_datetime = date_utils.get_current_datetime()
        if current_notification_type != last_notification_type:
            # always send notification if fuel status has changed
            return True
        elif (
            (self._has_notification_interval_elapsed(last_sms_date, current_datetime, self.low_fuel_notification_interval)
             and current_notification_type == FuelNotificationType.LOW_FUEL) or
            (self._has_notification_interval_elapsed(last_sms_date, current_datetime, self.critical_fuel_notification_interval)
             and current_notification_type == FuelNotificationType.CRITICAL_FUEL)
        ):
            # also send notification if current fuel status is dangerous and enough time passed since last notification
            return True

        return False

    def _get_notification_type(self) -> FuelNotificationType:
        current_fuel_level = self._notification_data.fuel_level
        if self.low_fuel_level >= current_fuel_level > self.critical_fuel_level:
            return FuelNotificationType.LOW_FUEL
        elif current_fuel_level <= self.critical_fuel_level:
            return FuelNotificationType.CRITICAL_FUEL
        elif current_fuel_level == self.FULL_FUEL_LEVEL:
            return FuelNotificationType.REFILL_FUEL
        else:
            return FuelNotificationType.OK_FUEL

    @staticmethod
    def _has_notification_interval_elapsed(last_sms_date: str | None, current_datetime: str, interval_minutes: int) -> bool:
        if not last_sms_date:
            return True

        elapsed_seconds = date_utils.get_time_difference(last_sms_date, current_datetime)
        return elapsed_seconds >= interval_minutes * 60
