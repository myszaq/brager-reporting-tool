from datetime import datetime, timedelta, timezone

from requests.exceptions import HTTPError

from model.device_data import DeviceData
from services.app_data_service import AppDataService
from services.brager_api_client import BragerApiClient
from services.device_data_mapper import DeviceDataMapper
from utils.logger import logger


class BragerApiService:
    data_service = AppDataService()
    mapper = DeviceDataMapper()
    TOKEN_EXPIRATION_MARGIN = timedelta(seconds=60)

    def __init__(self, email: str, password: str):
        # self._app_data_service = app_data_service
        self._email = email
        self._password = password
        # self._mapper = DeviceDataMapper()

    def collect_device_data(self) -> DeviceData:
        """Fetch and map device data using an authenticated API session.
        :return: Validated device data.
        """
        with BragerApiClient() as client:
            self._ensure_authenticated(client)
            parameters = self._fetch_parameters(client)

        return self.mapper.map(parameters)

    def _ensure_authenticated(self, client: BragerApiClient):
        """Reuse a valid persisted token or authenticate to the API."""
        auth_data = self.data_service.get_brager_api()

        if auth_data is not None and self._is_token_valid(auth_data):
            client.set_access_token(auth_data["accessToken"])
            logger.info("Using persisted BragerOne API access token.")
        else:
            logger.warning("BragerOne API access token is missing or expired.")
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
        """Fetch parameters and reauthenticate once after HTTP 401.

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
