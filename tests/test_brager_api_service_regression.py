from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, Mock, call, sentinel

import pytest
from requests import Response
from requests.exceptions import ConnectionError, HTTPError

from services.brager_api_client import BragerApiClient
from services.brager_api_service import BragerApiService
from services.device_data_mapper import ParameterValidationError

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
EMAIL = "test@example.invalid"
PASSWORD = "test-password"
EMPTY_AUTH = {"accessToken": "", "expiresAt": None}
PARAMETERS = {"P4": {"v0": {"value": 65.0, "updatedAt": int(NOW.timestamp()) - 20}}}


def make_auth(token: str = "persisted-token", remaining_seconds: int = 3600) -> dict:
    return {
        "accessToken": token,
        "expiresAt": (NOW + timedelta(seconds=remaining_seconds)).isoformat()
    }


def make_http_error(status_code: int) -> HTTPError:
    response = Response()
    response.status_code = status_code
    return HTTPError(f"HTTP {status_code}", response=response)


class FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz is not None else NOW.replace(tzinfo=None)


@dataclass
class ServiceContext:
    service: BragerApiService
    client: Mock
    data_service: Mock
    mapper: Mock
    session: MagicMock
    operations: Mock


class TestBragerApiServiceRegression:

    @pytest.fixture
    def context(self, monkeypatch) -> ServiceContext:
        """Isolate external dependencies while exercising the real service flow."""
        client = Mock(spec=BragerApiClient)
        client.login.return_value = make_auth("new-token")
        client.fetch_parameters.return_value = PARAMETERS
        session = MagicMock()
        session.__enter__.return_value = client
        session.__exit__.return_value = False
        data_service = Mock()
        data_service.get_brager_api.return_value = make_auth()
        mapper = Mock()
        mapper.map.return_value = sentinel.device_data
        operations = Mock()
        operations.attach_mock(client, "client")
        operations.attach_mock(data_service, "data")
        operations.attach_mock(mapper, "mapper")
        monkeypatch.setattr("services.brager_api_service.BragerApiClient", Mock(return_value=session))
        monkeypatch.setattr("services.brager_api_service.datetime", FixedDatetime)
        monkeypatch.setattr("services.brager_api_service.logger", Mock())
        monkeypatch.setattr("services.brager_api_service.ConfigProvider.get_brager_api_config_option", lambda _name: 180)
        monkeypatch.setattr(BragerApiService, "data_service", data_service)
        monkeypatch.setattr(BragerApiService, "mapper", mapper)
        return ServiceContext(BragerApiService(EMAIL, PASSWORD), client, data_service, mapper, session, operations)

    @pytest.mark.parametrize("remaining_seconds", [61, 3600])
    def test_valid_token_is_reused_without_persistence_write(self, context, remaining_seconds):
        context.data_service.get_brager_api.return_value = make_auth(remaining_seconds=remaining_seconds)
        assert context.service.collect_device_data() is sentinel.device_data
        assert context.operations.mock_calls == [
            call.data.get_brager_api(), call.client.set_access_token("persisted-token"),
            call.client.fetch_parameters(), call.mapper.map(PARAMETERS)
        ]
        context.session.__exit__.assert_called_once_with(None, None, None)

    @pytest.mark.parametrize("auth_data", [
        None, {}, [], "invalid", EMPTY_AUTH,
        {"expiresAt": make_auth()["expiresAt"]},
        {"accessToken": "persisted-token"},
        {**make_auth(), "accessToken": "  "},
        {**make_auth(), "accessToken": 123},
        {**make_auth(), "expiresAt": 123},
        {**make_auth(), "expiresAt": "invalid"},
        {**make_auth(), "expiresAt": "2030-01-01T00:00:00"},
        make_auth(remaining_seconds=-1), make_auth(remaining_seconds=0),
        make_auth(remaining_seconds=59), make_auth(remaining_seconds=60)
    ])
    def test_missing_or_invalid_token_triggers_login(self, context, auth_data):
        context.data_service.get_brager_api.return_value = auth_data
        # Extra response fields must not be persisted.
        context.client.login.return_value = {**make_auth("new-token"), "refreshToken": "unused"}
        assert context.service.collect_device_data() is sentinel.device_data
        assert context.operations.mock_calls == [
            call.data.get_brager_api(), call.client.login(EMAIL, PASSWORD),
            call.data.set_brager_api(make_auth("new-token")), call.data.save_data_file(),
            call.client.fetch_parameters(), call.mapper.map(PARAMETERS)
        ]

    @pytest.mark.parametrize("expires_at", ["2026-12-07T13:01:01+01:00", "2026-12-07T12:01:01Z"])
    def test_timezone_aware_expiration_is_accepted(self, context, expires_at):
        context.data_service.get_brager_api.return_value = {**make_auth(), "expiresAt": expires_at}
        assert context.service.collect_device_data() is sentinel.device_data
        context.client.set_access_token.assert_called_once_with("persisted-token")
        context.client.login.assert_not_called()

    @pytest.mark.parametrize("status_code", [401, 403])
    def test_rejected_token_is_invalidated_then_replaced(self, context, status_code):
        context.client.fetch_parameters.side_effect = [make_http_error(status_code), PARAMETERS]
        assert context.service.collect_device_data() is sentinel.device_data
        assert context.operations.mock_calls == [
            call.data.get_brager_api(), call.client.set_access_token("persisted-token"),
            call.client.fetch_parameters(), call.data.set_brager_api(EMPTY_AUTH),
            call.data.save_data_file(), call.client.login(EMAIL, PASSWORD),
            call.data.set_brager_api(make_auth("new-token")), call.data.save_data_file(),
            call.client.fetch_parameters(), call.mapper.map(PARAMETERS)
        ]

    @pytest.mark.parametrize("first_status", [401, 403])
    @pytest.mark.parametrize("second_status", [401, 403])
    def test_second_rejection_invalidates_token_without_loop(self, context, first_status, second_status):
        final_error = make_http_error(second_status)
        context.client.fetch_parameters.side_effect = [make_http_error(first_status), final_error]
        with pytest.raises(HTTPError) as exc_info:
            context.service.collect_device_data()
        assert exc_info.value is final_error
        context.client.login.assert_called_once_with(EMAIL, PASSWORD)
        assert context.client.fetch_parameters.call_count == 2
        assert context.data_service.set_brager_api.call_args_list == [
            call(EMPTY_AUTH), call(make_auth("new-token")), call(EMPTY_AUTH)
        ]
        assert context.data_service.save_data_file.call_count == 3
        context.mapper.map.assert_not_called()
        context.client.fetch_module_connection_status.assert_not_called()
        context.session.__exit__.assert_called_once()

    @pytest.mark.parametrize("error", [make_http_error(400), make_http_error(429), make_http_error(503), HTTPError("no response")])
    def test_other_http_errors_do_not_invalidate_token(self, context, error):
        context.client.fetch_parameters.side_effect = error
        with pytest.raises(HTTPError) as exc_info:
            context.service.collect_device_data()
        assert exc_info.value is error
        context.client.fetch_parameters.assert_called_once_with()
        context.client.login.assert_not_called()
        context.data_service.set_brager_api.assert_not_called()
        context.data_service.save_data_file.assert_not_called()
        context.mapper.map.assert_not_called()

    @pytest.mark.parametrize("error", [make_http_error(503), ConnectionError("network failure")])
    def test_failure_after_reauthentication_keeps_new_token(self, context, error):
        context.client.fetch_parameters.side_effect = [make_http_error(403), error]
        with pytest.raises(type(error)) as exc_info:
            context.service.collect_device_data()
        assert exc_info.value is error
        assert context.data_service.set_brager_api.call_args_list == [call(EMPTY_AUTH), call(make_auth("new-token"))]
        assert context.data_service.save_data_file.call_count == 2
        context.client.login.assert_called_once_with(EMAIL, PASSWORD)
        context.mapper.map.assert_not_called()

    @pytest.mark.parametrize("auth_data", [None, {}, EMPTY_AUTH, make_auth(remaining_seconds=60)])
    def test_invalid_login_response_is_not_persisted(self, context, auth_data):
        context.data_service.get_brager_api.return_value = None
        context.client.login.return_value = auth_data
        with pytest.raises(ValueError, match="Invalid BragerOne API authentication data"):
            context.service.collect_device_data()
        context.data_service.set_brager_api.assert_not_called()
        context.data_service.save_data_file.assert_not_called()
        context.client.fetch_parameters.assert_not_called()
        context.mapper.map.assert_not_called()
        context.session.__exit__.assert_called_once()

    @pytest.mark.parametrize("reject_existing", [False, True])
    def test_login_failure_aborts_collection(self, context, reject_existing):
        error = make_http_error(403)
        context.client.login.side_effect = error
        if reject_existing:
            context.client.fetch_parameters.side_effect = make_http_error(401)
        else:
            context.data_service.get_brager_api.return_value = None
        with pytest.raises(HTTPError) as exc_info:
            context.service.collect_device_data()
        assert exc_info.value is error
        context.client.login.assert_called_once_with(EMAIL, PASSWORD)
        assert context.client.fetch_parameters.call_count == int(reject_existing)
        if reject_existing:
            context.data_service.set_brager_api.assert_called_once_with(EMPTY_AUTH)
            context.data_service.save_data_file.assert_called_once_with()
        else:
            context.data_service.set_brager_api.assert_not_called()
            context.data_service.save_data_file.assert_not_called()
        context.mapper.map.assert_not_called()
        context.session.__exit__.assert_called_once()

    def test_persistence_failure_prevents_parameter_fetch(self, context):
        context.data_service.get_brager_api.return_value = None
        error = OSError("cannot write persistence file")
        context.data_service.save_data_file.side_effect = error
        with pytest.raises(OSError) as exc_info:
            context.service.collect_device_data()
        assert exc_info.value is error
        context.client.fetch_parameters.assert_not_called()
        context.mapper.map.assert_not_called()
        context.session.__exit__.assert_called_once()

    def test_mapper_failure_does_not_invalidate_token(self, context):
        error = ParameterValidationError("invalid mapped parameter")
        context.mapper.map.side_effect = error
        with pytest.raises(ParameterValidationError) as exc_info:
            context.service.collect_device_data()
        assert exc_info.value is error
        context.client.login.assert_not_called()
        context.client.fetch_module_connection_status.assert_not_called()
        context.data_service.set_brager_api.assert_not_called()
        context.session.__exit__.assert_called_once_with(None, None, None)

    def test_next_collection_reuses_newly_persisted_token(self, context):
        # Simulate persisted state across two service instances without touching disk.
        stored = {"auth": None}
        context.data_service.get_brager_api.side_effect = lambda: stored["auth"]
        context.data_service.set_brager_api.side_effect = lambda auth: stored.update(auth=auth.copy())
        assert context.service.collect_device_data() is sentinel.device_data
        next_service = BragerApiService(EMAIL, PASSWORD)
        assert next_service.collect_device_data() is sentinel.device_data
        context.client.login.assert_called_once_with(EMAIL, PASSWORD)
        context.data_service.save_data_file.assert_called_once_with()
        context.client.set_access_token.assert_called_once_with("new-token")
        assert context.client.fetch_parameters.call_count == 2
