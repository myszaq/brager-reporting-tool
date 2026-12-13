from datetime import datetime, timedelta, timezone

from requests.exceptions import HTTPError

from model.device_data import DeviceData
from services.app_data_service import AppDataService
from services.brager_api_client import BragerApiClient
from services.device_data_mapper import DeviceDataMapper, ParameterValidationError
from utils.config_provider import ConfigProvider
from utils.date_utils import SQL_DATETIME_FORMAT
from utils.logger import logger


class BragerApiService:
    data_service = AppDataService()
    mapper = DeviceDataMapper()
    TOKEN_EXPIRATION_MARGIN = timedelta(seconds=60)
    FUTURE_TIMESTAMP_TOLERANCE_SECONDS = 5

    def __init__(self, email: str, password: str):
        self._email = email
        self._password = password
        self._max_data_age = ConfigProvider.get_brager_api_config_option("max_data_age")

        if type(self._max_data_age) is not int or self._max_data_age <= 0:
            raise ValueError("BragerOne API max_data_age must be a positive integer in seconds.")

    def collect_device_data(self) -> DeviceData:
        """Fetch, validate freshness and map device data using an authenticated API session.
        :return: Validated device data.
        """
        with BragerApiClient() as client:
            self._ensure_authenticated(client)
            parameters = self._fetch_parameters(client)
            self._validate_data_freshness(client, parameters)

        return self.mapper.map(parameters)

    def _ensure_authenticated(self, client: BragerApiClient):
        """Reuse a valid persisted token or authenticate to the API."""
        auth_data = self.data_service.get_brager_api()

        if auth_data is not None and self._is_token_valid(auth_data):
            client.set_access_token(auth_data["accessToken"])
            logger.info("Using persisted BragerOne API access token.")
        else:
            logger.info("BragerOne API access token is missing or expired.")
            self._authenticate(client)

    def _is_token_valid(self, auth_data: dict | None) -> bool:
        """Check token availability and expiration.

        :param auth_data: Persisted API authentication data.
        :return: True if the token is valid beyond the expiration margin.
        """
        if not isinstance(auth_data, dict):
            return False

        access_token = auth_data.get("accessToken")
        expires_at = auth_data.get("expiresAt")

        if not isinstance(access_token, str) or not access_token.strip():
            return False
        if not isinstance(expires_at, str):
            return False

        try:
            expiration = datetime.fromisoformat(expires_at)
            if expiration.tzinfo is None:
                return False

            return expiration > (
                datetime.now(timezone.utc) + self.TOKEN_EXPIRATION_MARGIN
            )
        except (ValueError, OverflowError):
            return False

    def _authenticate(self, client: BragerApiClient):
        """Authenticate and immediately persist the new access token."""
        auth_data = client.login(self._email, self._password)

        if not self._is_token_valid(auth_data):
            raise ValueError("Invalid BragerOne API authentication data.")

        self.data_service.set_brager_api({
            "accessToken": auth_data["accessToken"],
            "expiresAt": auth_data["expiresAt"]
        })
        self.data_service.save_data_file()

        logger.info("BragerOne API access token has been persisted.")

    def _invalidate_token(self):
        """Remove a rejected access token from persistent storage."""
        self.data_service.set_brager_api({
            "accessToken": "",
            "expiresAt": None
        })
        self.data_service.save_data_file()

    def _fetch_parameters(self, client: BragerApiClient) -> dict:
        """Fetch parameters and reauthenticate once after HTTP 401 or 403.

        :param client: Authenticated Brager API client.
        :return: Raw module parameters.
        """
        try:
            return client.fetch_parameters()
        except HTTPError as e:
            if e.response is None or e.response.status_code not in (401, 403):
                raise

            logger.warning("BragerOne API access token rejected. Reauthenticating...")
            self._invalidate_token()
            self._authenticate(client)

        try:
            return client.fetch_parameters()
        except HTTPError as e:
            if e.response is not None and e.response.status_code in (401, 403):
                self._invalidate_token()
            raise

    def _validate_data_freshness(self, client: BragerApiClient, parameters: dict):
        """Reject snapshots with missing, invalid or excessively old heartbeat timestamps.

        P4.v0.updatedAt is a proxy for communication freshness, not a guarantee
        that every parameter has been updated at the same time.

        :param client: Authenticated Brager API client.
        :param parameters: Raw module parameters.
        :raises ParameterValidationError: If the heartbeat timestamp is invalid.
        :raises StaleDataError: If the heartbeat age exceeds the configured limit.
        """
        try:
            timestamp = parameters["P4"]["v0"]["updatedAt"]
        except (KeyError, TypeError) as e:
            raise ParameterValidationError("Missing or invalid P4.v0.updatedAt field.") from e

        if type(timestamp) is not int or timestamp <= 0:
            raise ParameterValidationError("P4.v0.updatedAt must be a positive Unix timestamp in seconds.")

        try:
            updated_at = datetime.fromtimestamp(timestamp, tz=timezone.utc)
        except (ValueError, OverflowError, OSError) as e:
            raise ParameterValidationError("Invalid P4.v0.updatedAt timestamp.") from e

        data_age = (datetime.now(timezone.utc) - updated_at).total_seconds()
        if data_age < -self.FUTURE_TIMESTAMP_TOLERANCE_SECONDS:
            raise ParameterValidationError(
                f"P4.v0.updatedAt is {-data_age:.3f}s in the future. "
                "Check the system clock and BragerOne timestamps."
            )

        if data_age > self._max_data_age:
            module_status = self._get_module_status(client)
            message = (
                f"Stale BragerOne data: P4.v0.updatedAt={updated_at.astimezone().strftime(SQL_DATETIME_FORMAT)}, "
                f"age={data_age:.3f}s, limit={self._max_data_age}s. "
                f"Module status reported by BragerOne: {module_status}."
            )
            logger.error(message)
            raise StaleDataError(message)

    def _get_module_status(self, client: BragerApiClient) -> str:
        """Attempt to diagnose stale data without masking the original failure.

        :param client: Authenticated Brager API client.
        :return: Reported module status (connected, disconnected or unknown).
        """
        # Do not retry or reauthenticate for this optional diagnostic request.
        # Any diagnostic failure must still result in a StaleDataError.
        try:
            return "connected" if client.fetch_module_connection_status() else "disconnected"
        except Exception as e:
            logger.warning(f"Could not retrieve BragerOne module connection status: {type(e).__name__}.")
            return "unknown"


class StaleDataError(RuntimeError):
    """Indicate that the BragerOne snapshot exceeds its permitted age."""
