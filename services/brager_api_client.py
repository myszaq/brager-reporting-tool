from time import sleep

from requests import Response, Session
from requests.exceptions import ConnectTimeout, ConnectionError, HTTPError, RequestException, SSLError, Timeout

from utils.config_provider import ConfigProvider
from utils.logger import logger


class BragerApiClient:
    MAX_REQUEST_ATTEMPTS = 2
    RETRY_DELAY_SECONDS = 1
    RETRYABLE_HTTP_STATUSES = (408, 500, 502, 503, 504)

    def __init__(self):
        self._base_url = ConfigProvider.get_brager_api_config_option("base_url").rstrip("/")
        self._endpoints = ConfigProvider.get_brager_api_config_option("endpoints")
        self._module_id = ConfigProvider.get_brager_api_config_option("module_id")
        self._timeout = (
            ConfigProvider.get_brager_api_config_option("connect_timeout"),
            ConfigProvider.get_brager_api_config_option("read_timeout")
        )
        self._session = Session()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._session.close()

    def login(self, email: str, password: str) -> dict:
        logger.info("Authenticating to BragerOne API.")

        # Do not send a previously rejected access token during authentication.
        self._session.headers.pop("Authorization", None)

        response = self._request(
            "POST",
            "login",
            json={
                "email": email,
                "password": password
            }
        )

        auth_data = response.json()
        self.set_access_token(auth_data["accessToken"])
        logger.info("Successfully authenticated to BragerOne API.")

        return auth_data

    def set_access_token(self, access_token: str):
        self._session.headers["Authorization"] = f"Bearer {access_token}"

    def fetch_parameters(self) -> dict:
        logger.info("Fetching device parameters from BragerOne API.")

        response = self._request(
            "POST",
            "parameters",
            json={"modules": [self._module_id]}
        )

        parameters = response.json()[self._module_id]
        logger.info("Device parameters have been retrieved successfully.")

        return parameters

    def fetch_module_connection_status(self) -> bool:
        """Retrieve the connection status reported by the BragerOne server.
        This request is diagnostic only and is intentionally not retried.

        :return: True if the server reports the module as connected, False if disconnected.
        :raises ValueError: If the module or its connection status cannot be identified.
        """
        logger.info("Fetching BragerOne module connection status.")

        group_id = ConfigProvider.get_brager_api_config_option("group_id")
        if type(group_id) is not int or group_id <= 0:
            raise ValueError("Invalid BragerOne API group_id configuration.")

        response = self._request(
            "GET",
            "modules",
            params={"group_id": group_id}
        )

        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise ValueError("Invalid BragerOne modules response.")

        modules = [
            module for module in payload["data"]
            if isinstance(module, dict) and module.get("devid") == self._module_id
        ]
        if len(modules) != 1:
            raise ValueError("Expected exactly one matching BragerOne module.")

        module = modules[0]
        if "connectedAt" not in module:
            raise ValueError("Missing BragerOne module connectedAt field.")

        connected_at = module["connectedAt"]
        if connected_at is None:
            return False
        if type(connected_at) is not int or connected_at <= 0:
            raise ValueError("Invalid BragerOne module connectedAt timestamp.")

        return True

    def _get_url(self, endpoint: str) -> str:
        return self._base_url + self._endpoints[endpoint]

    def _is_retryable_error(self, endpoint: str, error: RequestException) -> bool:
        """Check whether a failed API request can be safely retried.

        Parameter retrieval is read-only despite using POST. Authentication
        may create a new session, so only a connect timeout is retried there.

        :param endpoint: Name of the configured API endpoint.
        :param error: Exception raised while executing the HTTP request.
        :return: True if the error is eligible for retry.
        """
        if isinstance(error, SSLError):
            return False
        if isinstance(error, ConnectTimeout):
            return endpoint in ("login", "parameters")
        if endpoint != "parameters":
            return False
        if isinstance(error, HTTPError):
            return error.response is not None and error.response.status_code in self.RETRYABLE_HTTP_STATUSES

        return isinstance(error, (Timeout, ConnectionError))

    def _request(self, method: str, endpoint: str, **kwargs) -> Response:
        """Execute an HTTP request with bounded retries for transient errors.

        :param method: HTTP method.
        :param endpoint: Name of the configured API endpoint.
        :param kwargs: Additional arguments forwarded to the HTTP session.
        :return: Successful HTTP response.
        """
        url = self._get_url(endpoint)
        attempt = 1

        while True:
            try:
                response = self._session.request(
                    method=method,
                    url=url,
                    timeout=self._timeout,
                    **kwargs
                )

                response.raise_for_status()
                return response

            except RequestException as e:
                if isinstance(e, HTTPError):
                    status_code = e.response.status_code if e.response is not None else "unknown"
                    reason = f"HTTP status {status_code}"
                else:
                    reason = type(e).__name__

                if attempt >= self.MAX_REQUEST_ATTEMPTS or not self._is_retryable_error(endpoint, e):
                    logger.error(f"Request to {url} failed on attempt #{attempt}: {reason}.")
                    raise

                logger.warning(
                    f"Request to {url} failed on attempt #{attempt}: {reason}. "
                    f"Retrying in {self.RETRY_DELAY_SECONDS}s."
                )
                sleep(self.RETRY_DELAY_SECONDS)
                attempt += 1
