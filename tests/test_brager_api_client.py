import json
from unittest.mock import Mock, call

import pytest
from requests import Response, Session
from requests.exceptions import (ConnectTimeout, ConnectionError, HTTPError, InvalidURL, JSONDecodeError, ReadTimeout, SSLError, Timeout)

from services import brager_api_client
from services.brager_api_client import BragerApiClient

BASE_URL = "https://example.invalid/v1"
MODULE_ID = "TEST_MODULE"
GROUP_ID = 1234
PARAMETERS = {"P4": {"v0": {"value": 65}}}
AUTH_DATA = {
    "accessToken": "test-access-token",
    "expiresAt": "2030-01-01T00:00:00.000+00:00"
}
TRANSIENT_STATUSES = (408, 500, 502, 503, 504)
TRANSPORT_ERRORS = (ConnectTimeout, ReadTimeout, Timeout, ConnectionError)


def make_response(status_code: int, payload: dict | None = None) -> Response:
    """Create an HTTP response without making a network request."""
    response = Response()
    response.status_code = status_code
    response.url = BASE_URL + "/modules/parameters"
    response.encoding = "utf-8"
    response._content = json.dumps(payload if payload is not None else {}).encode("utf-8")
    return response


class TestBragerApiClient:

    @pytest.fixture
    def request_mock(self):
        """Replace the underlying network request."""
        return Mock()

    @pytest.fixture
    def sleep_mock(self, monkeypatch):
        """Disable real retry delays."""
        mock = Mock()
        monkeypatch.setattr("services.brager_api_client.sleep", mock)
        return mock

    @pytest.fixture
    def session(self, monkeypatch, request_mock):
        """Use an isolated session with mocked HTTP transport."""
        session = Session()
        monkeypatch.setattr(session, "request", request_mock)
        monkeypatch.setattr("services.brager_api_client.Session", lambda: session)
        return session

    @pytest.fixture
    def client(self, monkeypatch, session, sleep_mock):
        """Create a client using fake endpoint configuration."""
        config = {
            "base_url": BASE_URL,
            "endpoints": {"login": "/auth/user", "parameters": "/modules/parameters", "modules": "/modules"},
            "group_id": GROUP_ID,
            "module_id": MODULE_ID,
            "connect_timeout": 5,
            "read_timeout": 10
        }
        monkeypatch.setattr(
            brager_api_client.ConfigProvider, "get_brager_api_config_option",
            lambda name: config[name]
        )
        with BragerApiClient() as client:
            yield client

    def test_fetch_parameters_success(self, client, request_mock, sleep_mock):
        request_mock.return_value = make_response(200, {MODULE_ID: PARAMETERS})

        assert client.fetch_parameters() == PARAMETERS
        request_mock.assert_called_once_with(
            method="POST", url=BASE_URL + "/modules/parameters",
            timeout=(5, 10), json={"modules": [MODULE_ID]}
        )
        sleep_mock.assert_not_called()

    @pytest.mark.parametrize("error_type", TRANSPORT_ERRORS)
    def test_fetch_retries_transport_error(self, client, request_mock, sleep_mock, error_type):
        request_mock.side_effect = [error_type("temporary failure"), make_response(200, {MODULE_ID: PARAMETERS})]

        assert client.fetch_parameters() == PARAMETERS
        expected_call = call(
            method="POST", url=BASE_URL + "/modules/parameters",
            timeout=(5, 10), json={"modules": [MODULE_ID]}
        )
        assert request_mock.call_args_list == [expected_call, expected_call]
        sleep_mock.assert_called_once_with(1)

    @pytest.mark.parametrize("status_code", TRANSIENT_STATUSES)
    def test_fetch_retries_transient_http_error(self, client, request_mock, sleep_mock, status_code):
        request_mock.side_effect = [make_response(status_code), make_response(200, {MODULE_ID: PARAMETERS})]

        assert client.fetch_parameters() == PARAMETERS
        assert request_mock.call_count == 2
        sleep_mock.assert_called_once_with(1)

    @pytest.mark.parametrize("error_type", TRANSPORT_ERRORS)
    def test_fetch_propagates_final_transport_error(self, client, request_mock, sleep_mock, error_type):
        final_error = error_type("final failure")
        request_mock.side_effect = [error_type("first failure"), final_error]

        with pytest.raises(error_type) as exc_info:
            client.fetch_parameters()

        assert exc_info.value is final_error
        assert request_mock.call_count == 2
        sleep_mock.assert_called_once_with(1)

    @pytest.mark.parametrize("status_code", TRANSIENT_STATUSES)
    def test_fetch_propagates_final_http_error(self, client, request_mock, sleep_mock, status_code):
        final_response = make_response(status_code)
        request_mock.side_effect = [make_response(status_code), final_response]

        with pytest.raises(HTTPError) as exc_info:
            client.fetch_parameters()

        assert exc_info.value.response is final_response
        assert request_mock.call_count == 2
        sleep_mock.assert_called_once_with(1)

    @pytest.mark.parametrize("status_code", [400, 401, 403, 404, 405, 422, 429, 501, 505])
    def test_fetch_does_not_retry_other_http_errors(self, client, request_mock, sleep_mock, status_code):
        response = make_response(status_code)
        request_mock.return_value = response

        with pytest.raises(HTTPError) as exc_info:
            client.fetch_parameters()

        assert exc_info.value.response is response
        assert request_mock.call_count == 1
        sleep_mock.assert_not_called()

    @pytest.mark.parametrize("error_type", [SSLError, InvalidURL, HTTPError])
    def test_fetch_does_not_retry_other_request_errors(self, client, request_mock, sleep_mock, error_type):
        request_mock.side_effect = error_type("non-retryable failure")

        with pytest.raises(error_type):
            client.fetch_parameters()

        assert request_mock.call_count == 1
        sleep_mock.assert_not_called()

    @pytest.mark.parametrize("status_code", [401, 403, 429])
    def test_fetch_stops_retry_after_non_retryable_error(self, client, request_mock, sleep_mock, status_code):
        response = make_response(status_code)
        request_mock.side_effect = [make_response(503), response]

        with pytest.raises(HTTPError) as exc_info:
            client.fetch_parameters()

        assert exc_info.value.response is response
        assert request_mock.call_count == 2
        sleep_mock.assert_called_once_with(1)

    def test_fetch_does_not_retry_invalid_json(self, client, request_mock, sleep_mock):
        response = make_response(200)
        response._content = b"not JSON"
        request_mock.return_value = response

        with pytest.raises(JSONDecodeError):
            client.fetch_parameters()

        assert request_mock.call_count == 1
        sleep_mock.assert_not_called()

    def test_fetch_does_not_retry_missing_module(self, client, request_mock, sleep_mock):
        request_mock.return_value = make_response(200, {"OTHER_MODULE": PARAMETERS})

        with pytest.raises(KeyError):
            client.fetch_parameters()

        assert request_mock.call_count == 1
        sleep_mock.assert_not_called()

    def test_login_replaces_token_without_sending_old_token(self, client, session, request_mock, sleep_mock):
        client.set_access_token("old-token")

        def respond(**_kwargs):
            assert "Authorization" not in session.headers
            return make_response(200, AUTH_DATA)

        request_mock.side_effect = respond

        assert client.login("test@example.invalid", "test-password") == AUTH_DATA
        assert session.headers["Authorization"] == "Bearer test-access-token"
        request_mock.assert_called_once_with(
            method="POST", url=BASE_URL + "/auth/user", timeout=(5, 10),
            json={"email": "test@example.invalid", "password": "test-password"}
        )
        sleep_mock.assert_not_called()

    def test_login_retries_connect_timeout(self, client, session, request_mock, sleep_mock):
        request_mock.side_effect = [ConnectTimeout("temporary failure"), make_response(200, AUTH_DATA)]

        assert client.login("test@example.invalid", "test-password") == AUTH_DATA
        assert session.headers["Authorization"] == "Bearer test-access-token"
        assert request_mock.call_count == 2
        sleep_mock.assert_called_once_with(1)

    def test_login_propagates_final_connect_timeout(self, client, request_mock, sleep_mock):
        final_error = ConnectTimeout("final failure")
        request_mock.side_effect = [ConnectTimeout("first failure"), final_error]

        with pytest.raises(ConnectTimeout) as exc_info:
            client.login("test@example.invalid", "test-password")

        assert exc_info.value is final_error
        assert request_mock.call_count == 2
        sleep_mock.assert_called_once_with(1)

    @pytest.mark.parametrize("error_type", [ReadTimeout, Timeout, ConnectionError, SSLError, InvalidURL])
    def test_login_does_not_retry_other_transport_errors(self, client, request_mock, sleep_mock, error_type):
        request_mock.side_effect = error_type("authentication failure")

        with pytest.raises(error_type):
            client.login("test@example.invalid", "test-password")

        assert request_mock.call_count == 1
        sleep_mock.assert_not_called()

    @pytest.mark.parametrize("status_code", [401, 403, 408, 429, 500, 502, 503, 504])
    def test_login_does_not_retry_http_errors(self, client, request_mock, sleep_mock, status_code):
        response = make_response(status_code)
        request_mock.return_value = response

        with pytest.raises(HTTPError) as exc_info:
            client.login("test@example.invalid", "test-password")

        assert exc_info.value.response is response
        assert request_mock.call_count == 1
        sleep_mock.assert_not_called()

    def test_login_does_not_retry_missing_token(self, client, request_mock, sleep_mock):
        request_mock.return_value = make_response(200, {"expiresAt": AUTH_DATA["expiresAt"]})

        with pytest.raises(KeyError):
            client.login("test@example.invalid", "test-password")

        assert request_mock.call_count == 1
        sleep_mock.assert_not_called()

    @pytest.mark.parametrize("connected_at, expected", [(1796587127, True), (None, False)])
    def test_fetch_module_connection_status(self, client, request_mock, sleep_mock, connected_at, expected):
        request_mock.return_value = make_response(200, {
            "data": [
                {"devid": "OTHER_MODULE", "connectedAt": 1796587127},
                {"devid": MODULE_ID, "connectedAt": connected_at}
            ]
        })

        assert client.fetch_module_connection_status() is expected
        request_mock.assert_called_once_with(
            method="GET", url=BASE_URL + "/modules", timeout=(5, 10),
            params={"group_id": GROUP_ID}
        )
        sleep_mock.assert_not_called()

    @pytest.mark.parametrize("payload", [
        {},
        {"data": None},
        {"data": {}},
        {"data": []},
        {"data": [{"devid": "OTHER_MODULE", "connectedAt": None}]},
        {"data": [{"devid": MODULE_ID}]},
        {"data": [{"devid": MODULE_ID, "connectedAt": None},
                  {"devid": MODULE_ID, "connectedAt": 1796587127}]}
    ])
    def test_fetch_module_status_rejects_invalid_response(self, client, request_mock, sleep_mock, payload):
        request_mock.return_value = make_response(200, payload)

        with pytest.raises(ValueError):
            client.fetch_module_connection_status()

        request_mock.assert_called_once()
        sleep_mock.assert_not_called()

    @pytest.mark.parametrize("connected_at", [0, -1, True, False, "1796587127", 1796587127.0, {}])
    def test_fetch_module_status_rejects_invalid_timestamp(self, client, request_mock, sleep_mock, connected_at):
        request_mock.return_value = make_response(200, {
            "data": [{"devid": MODULE_ID, "connectedAt": connected_at}]
        })

        with pytest.raises(ValueError, match="connectedAt"):
            client.fetch_module_connection_status()

        request_mock.assert_called_once()
        sleep_mock.assert_not_called()

    @pytest.mark.parametrize("error_type", TRANSPORT_ERRORS + (SSLError,))
    def test_fetch_module_status_does_not_retry_transport_error(self, client, request_mock, sleep_mock, error_type):
        error = error_type("diagnostic request failed")
        request_mock.side_effect = error

        with pytest.raises(error_type) as exc_info:
            client.fetch_module_connection_status()

        assert exc_info.value is error
        request_mock.assert_called_once()
        sleep_mock.assert_not_called()

    @pytest.mark.parametrize("status_code", (401, 403, 429) + TRANSIENT_STATUSES)
    def test_fetch_module_status_does_not_retry_http_error(self, client, request_mock, sleep_mock, status_code):
        response = make_response(status_code)
        request_mock.return_value = response

        with pytest.raises(HTTPError) as exc_info:
            client.fetch_module_connection_status()

        assert exc_info.value.response is response
        request_mock.assert_called_once()
        sleep_mock.assert_not_called()

    def test_fetch_module_status_does_not_retry_invalid_json(self, client, request_mock, sleep_mock):
        response = make_response(200)
        response._content = b"not JSON"
        request_mock.return_value = response

        with pytest.raises(JSONDecodeError):
            client.fetch_module_connection_status()

        request_mock.assert_called_once()
        sleep_mock.assert_not_called()

    @pytest.mark.parametrize("group_id", [None, 0, -1, True, "1234"])
    def test_fetch_module_status_rejects_invalid_group_id(self, client, request_mock, monkeypatch, group_id):
        monkeypatch.setattr(
            brager_api_client.ConfigProvider, "get_brager_api_config_option",
            lambda _name: group_id
        )

        with pytest.raises(ValueError, match="group_id"):
            client.fetch_module_connection_status()

        request_mock.assert_not_called()
