import base64
import time
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Generator

from huawei_lte_api.Client import Client
from huawei_lte_api.Connection import Connection
from huawei_lte_api.api.Sms import Sms
from huawei_lte_api.enums.client import ResponseEnum
from huawei_lte_api.enums.sms import BoxTypeEnum, TextModeEnum
from huawei_lte_api.exceptions import ResponseErrorException

import credentials
from utils.config_provider import ConfigProvider
from utils.logger import logger
from utils.utils import normalize_phone


class SmsStatus(StrEnum):
    SUCCESS = "success"
    FAILED = "router reported failure"
    TIMEOUT = "status timeout"
    UNKNOWN = "unknown"


class RouterService:
    STATUS_TIMEOUT = 30
    HTTP_TIMEOUT = 10
    POLL_INTERVAL = 1

    def __init__(self):
        self._cleanup_checked = False

    def send_message(self, phone_number: str,  message: str) -> SmsStatus:
        """Submit once. A router failure does not rule out actual delivery."""
        phone = normalize_phone(phone_number)
        url = ConfigProvider.get_router_config_option("router_url")
        result = SmsStatus.UNKNOWN
        stage = "login"

        try:
            with Connection(
                url, username="admin", password=base64.b64decode(credentials.router_password).decode(),
                timeout=self.HTTP_TIMEOUT
            ) as connection:
                sms = Client(connection).sms
                if not self._cleanup_checked:
                    self._cleanup_sms(sms)
                    self._cleanup_checked = True
                stage = "submission"

                response = sms.send_sms([phone], message, text_mode=TextModeEnum.UCS2)
                if response == ResponseEnum.OK.value:
                    stage = "status"
                    result = self._wait_for_status(sms, connection, phone)
                else:
                    result = SmsStatus.FAILED
                stage = "logout"
        except ResponseErrorException as exc:
            logger.warning("An error message occurred while trying to send the sms: %s error for ***%s (code %s): %s", stage, phone[-3:],
                           exc.code, exc)
        except Exception as exc:
            # do not log request data, credentials or message contents
            logger.warning("An error message occurred while trying to send the sms: %s error for ***%s (%s)", stage, phone[-3:],
                           type(exc).__name__)

        if result == SmsStatus.SUCCESS:
            logger.info("SMS was sent successfully to phone number: ***%s. Status: %s", phone[-3:], result.value)
        else:
            logger.warning("Could not confirm SMS submission to phone number: ***%s. Status: %s", phone[-3:], result.value)
        return result

    def _wait_for_status(self, sms: Sms, connection: Connection, phone: str) -> SmsStatus:
        deadline = time.monotonic() + self.STATUS_TIMEOUT
        try:
            while (remaining := deadline - time.monotonic()) > 0:
                connection.timeout = min(self.HTTP_TIMEOUT, remaining)
                status = sms.send_status()
                if time.monotonic() >= deadline:
                    break
                # CurIndex can reach TotalCount while the SMS is still pending
                if normalize_phone(status.get("FailPhone") or "") == phone:
                    return SmsStatus.FAILED
                if normalize_phone(status.get("SucPhone") or "") == phone:
                    return SmsStatus.SUCCESS
                time.sleep(max(0, min(self.POLL_INTERVAL, deadline - time.monotonic())))

            return SmsStatus.TIMEOUT
        finally:
            connection.timeout = self.HTTP_TIMEOUT

    def _cleanup_sms(self, sms: Sms):
        """Check once before the first send. Never let a cleanup error cancel an alert."""
        deleted_count = 0

        try:
            config = ConfigProvider.get_router_config_option("sms_cleanup")
            if config.get("enabled", True) is not True:
                return

            outbox_threshold = config.get("outbox_threshold", 50)
            days = config.get("retention_days", 7)
            if type(outbox_threshold) is not int or outbox_threshold < 0 or type(days) is not int or days < 1:
                logger.warning("Skipping SMS cleanup: invalid outbox_threshold or retention_days value!")
                return

            counts = sms.sms_count()
            outbox_count = int(counts["LocalOutbox"])
            drafts_count = int(counts["LocalDraft"])
            boxes = [(BoxTypeEnum.LOCAL_DRAFT, drafts_count)]

            if outbox_count > outbox_threshold:
                boxes.append((BoxTypeEnum.LOCAL_SENT, outbox_count))
            elif not drafts_count:
                return

            recipients = {
                normalize_phone(r["phone_number"]) for r in ConfigProvider.get_router_config_option("recipients")
            }
            cutoff = datetime.now() - timedelta(days=days)
            # collect IDs first - deleting while paging would shift later pages
            delete_candidates = set()

            for box, size in boxes:
                for entry in self._list_sms(sms, box, size):
                    if box == BoxTypeEnum.LOCAL_SENT:
                        phone = normalize_phone(entry.get("Phone") or "")
                        if not phone or phone not in recipients:
                            continue

                        try:
                            sent = datetime.strptime(entry["Date"], "%Y-%m-%d %H:%M:%S")
                        except (KeyError, TypeError, ValueError):
                            logger.warning("Skipping sent SMS with missing or invalid date")
                            continue

                        if sent >= cutoff:
                            continue
                    index = str(entry.get("Index", ""))
                    if index.isdecimal() and int(index) > 0:
                        delete_candidates.add(int(index))

            started = time.monotonic()
            for index in sorted(delete_candidates):
                if sms.delete_sms(index) != ResponseEnum.OK.value:
                    logger.warning("SMS deletion rejected for index %s", index)
                    continue
                deleted_count += 1

            logger.info("SMS cleanup: deleted %d of %d selected messages in %.2f s",
                        deleted_count, len(delete_candidates), time.monotonic() - started)
        except Exception as exc:
            logger.warning("SMS cleanup stopped after %d deletions (%s, code %s)",
                           deleted_count, type(exc).__name__, getattr(exc, "code", None))

    @staticmethod
    def _list_sms(sms: Sms, box: BoxTypeEnum, size: int) -> Generator[dict, None, None]:
        seen = set()
        page = 1

        while len(seen) < size:
            result = sms.get_sms_list(page=page, box_type=box, read_count=20)
            entries = (result.get("Messages") or {}).get("Message") or []
            if isinstance(entries, dict):
                entries = [entries]

            previous = len(seen)
            for entry in entries:
                index = entry.get("Index")
                if index is not None and index not in seen:
                    seen.add(index)
                    yield entry

            if len(seen) == previous:
                break
            page += 1
