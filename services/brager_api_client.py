import requests
from requests import Response, Session

from utils.config_provider import ConfigProvider
from utils.logger import logger


class BragerApiClient:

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

    def _get_url(self, endpoint: str) -> str:
        return self._base_url + self._endpoints[endpoint]

    def _request(self, method: str, endpoint: str, **kwargs) -> Response:
        url = self._get_url(endpoint)

        try:
            response = self._session.request(
                method=method,
                url=url,
                timeout=self._timeout,
                **kwargs
            )

            response.raise_for_status()
            return response

        except requests.exceptions.Timeout:
            logger.error(f"Request to {url} timed out.")
            raise

        except requests.exceptions.ConnectionError:
            logger.error(f"Could not connect to {url}.")
            raise

        except requests.exceptions.HTTPError as e:
            status_code = e.response.status_code if e.response is not None else "unknown"
            logger.error(f"Request to {url} failed with HTTP status {status_code}.")
            raise

        except requests.exceptions.RequestException:
            logger.error(f"Request to {url} failed.")
            raise
