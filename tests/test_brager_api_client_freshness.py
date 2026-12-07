from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, Mock, call, sentinel

import pytest
from requests import Response
from requests.exceptions import ConnectionError, HTTPError, ReadTimeout

from services.brager_api_client import BragerApiClient
from services.brager_api_service import BragerApiService, StaleDataError
from services.device_data_mapper import ParameterValidationError

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
NOW_TIMESTAMP = int(NOW.timestamp())
MAX_DATA_AGE = 180
AUTH_DATA = {
    "accessToken": "test-access-token",
    "expiresAt": "2030-01-01T00:00:00.000+00:00"
}


class FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz is not None else NOW.replace(tzinfo=None)


def make_parameters(age: int) -> dict:
    """Create a minimal snapshot with a configurable heartbeat age.

    Other parameters may be older than the heartbeat without invalidating the snapshot.
    """
    return {
        "P4": {
            "v0": {"value": 65.0, "updatedAt": NOW_TIMESTAMP - age},
            "v2": {"value": 42.5, "updatedAt": NOW_TIMESTAMP - 600}
        },
        "P6": {"v0": {"value": 70, "updatedAt": NOW_TIMESTAMP - 86400}}
    }


@dataclass
class ServiceContext:
    service: BragerApiService
    client: Mock
    mapper: Mock
    data_service: Mock
    logger: Mock
    session: MagicMock


class TestBragerApiServiceFreshness:

    @pytest.fixture
    def context(self, monkeypatch) -> ServiceContext:
        """Use a fixed UTC clock and isolate API, mapper, persistence and logging."""
        client = Mock(spec=BragerApiClient)
        client.fetch_module_connection_status.return_value = True
        session = MagicMock()
        session.__enter__.return_value = client
        session.__exit__.return_value = False
        mapper = Mock()
        mapper.map.return_value = sentinel.device_data
        data_service = Mock()
        data_service.get_brager_api.return_value = AUTH_DATA.copy()
        logger = Mock()

        monkeypatch.setattr("services.brager_api_service.BragerApiClient", Mock(return_value=session))
        monkeypatch.setattr("services.brager_api_service.datetime", FixedDatetime)
        monkeypatch.setattr("services.brager_api_service.logger", logger)
        monkeypatch.setattr(
            "services.brager_api_service.ConfigProvider.get_brager_api_config_option",
            lambda _name: MAX_DATA_AGE
        )
        monkeypatch.setattr(BragerApiService, "data_service", data_service)
        monkeypatch.setattr(BragerApiService, "mapper", mapper)

        service = BragerApiService("test@example.invalid", "test-password")
        return ServiceContext(service, client, mapper, data_service, logger, session)

    @pytest.mark.parametrize("age", [-5, -1, 0, 60, 180])
    def test_fresh_snapshot_is_mapped(self, context, age):
        parameters = make_parameters(age)
        context.client.fetch_parameters.return_value = parameters

        assert context.service.collect_device_data() is sentinel.device_data

        context.client.fetch_parameters.assert_called_once_with()
        context.client.fetch_module_connection_status.assert_not_called()
        context.client.set_access_token.assert_called_once_with(AUTH_DATA["accessToken"])
        context.client.login.assert_not_called()
        context.mapper.map.assert_called_once_with(parameters)
        context.logger.error.assert_not_called()
        context.session.__exit__.assert_called_once_with(None, None, None)

    def test_identical_snapshots_are_both_accepted(self, context):
        parameters = make_parameters(60)
        context.client.fetch_parameters.return_value = parameters

        assert context.service.collect_device_data() is sentinel.device_data
        assert context.service.collect_device_data() is sentinel.device_data

        assert context.client.fetch_parameters.call_count == 2
        assert context.mapper.map.call_args_list == [call(parameters), call(parameters)]
        context.client.fetch_module_connection_status.assert_not_called()

    @pytest.mark.parametrize("connected, status", [(True, "connected"), (False, "disconnected")])
    @pytest.mark.parametrize("age", [181, 3600])
    def test_stale_snapshot_is_rejected(self, context, connected, status, age):
        context.client.fetch_parameters.return_value = make_parameters(age)
        context.client.fetch_module_connection_status.return_value = connected

        with pytest.raises(StaleDataError) as exc_info:
            context.service.collect_device_data()

        message = str(exc_info.value)
        assert "P4.v0.updatedAt=" in message
        assert f"age={age:.3f}s" in message
        assert f"limit={MAX_DATA_AGE}s" in message
        assert f"Module status reported by BragerOne: {status}." in message
        context.client.fetch_parameters.assert_called_once_with()
        context.client.fetch_module_connection_status.assert_called_once_with()
        context.mapper.map.assert_not_called()
        context.logger.error.assert_called_once_with(message)
        context.client.login.assert_not_called()
        context.data_service.set_brager_api.assert_not_called()
        context.session.__exit__.assert_called_once()
        assert context.session.__exit__.call_args.args[0] is StaleDataError

    @pytest.mark.parametrize("error_type", [ConnectionError, ReadTimeout, ValueError, KeyError, RuntimeError])
    def test_diagnostic_failure_does_not_mask_stale_data(self, context, error_type):
        context.client.fetch_parameters.return_value = make_parameters(181)
        context.client.fetch_module_connection_status.side_effect = error_type("diagnostic failure")

        with pytest.raises(StaleDataError, match="Module status reported by BragerOne: unknown") as exc_info:
            context.service.collect_device_data()

        context.client.fetch_parameters.assert_called_once_with()
        context.client.fetch_module_connection_status.assert_called_once_with()
        context.mapper.map.assert_not_called()
        context.logger.warning.assert_called_once()
        assert error_type.__name__ in context.logger.warning.call_args.args[0]
        context.logger.error.assert_called_once_with(str(exc_info.value))

    @pytest.mark.parametrize("status_code", [401, 403, 429, 503])
    def test_diagnostic_http_error_does_not_reauthenticate(self, context, status_code):
        response = Response()
        response.status_code = status_code
        context.client.fetch_parameters.return_value = make_parameters(181)
        context.client.fetch_module_connection_status.side_effect = HTTPError(response=response)

        with pytest.raises(StaleDataError, match="Module status reported by BragerOne: unknown"):
            context.service.collect_device_data()

        context.client.fetch_module_connection_status.assert_called_once_with()
        context.client.login.assert_not_called()
        context.data_service.set_brager_api.assert_not_called()
        context.data_service.save_data_file.assert_not_called()
        context.mapper.map.assert_not_called()

    @pytest.mark.parametrize("parameters", [
        None, [], {}, {"P4": None}, {"P4": {}},
        {"P4": {"v0": None}}, {"P4": {"v0": {}}}
    ])
    def test_missing_heartbeat_is_rejected(self, context, parameters):
        context.client.fetch_parameters.return_value = parameters

        with pytest.raises(ParameterValidationError, match="P4.v0.updatedAt"):
            context.service.collect_device_data()

        context.client.fetch_module_connection_status.assert_not_called()
        context.mapper.map.assert_not_called()

    @pytest.mark.parametrize("timestamp", [
        None, "", str(NOW_TIMESTAMP), True, False, 0, -1, float(NOW_TIMESTAMP),
        float("nan"), float("inf"), {}, [], NOW_TIMESTAMP * 1000, 10 ** 100
    ])
    def test_invalid_heartbeat_timestamp_is_rejected(self, context, timestamp):
        context.client.fetch_parameters.return_value = {"P4": {"v0": {"updatedAt": timestamp}}}

        with pytest.raises(ParameterValidationError, match="P4.v0.updatedAt"):
            context.service.collect_device_data()

        context.client.fetch_module_connection_status.assert_not_called()
        context.mapper.map.assert_not_called()

    def test_future_timestamp_outside_tolerance_is_rejected(self, context):
        context.client.fetch_parameters.return_value = make_parameters(-6)

        with pytest.raises(ParameterValidationError, match="in the future"):
            context.service.collect_device_data()

        context.client.fetch_module_connection_status.assert_not_called()
        context.mapper.map.assert_not_called()

    def test_fractionally_stale_snapshot_is_rejected(self, context, monkeypatch):
        class SlightlyLaterDatetime(FixedDatetime):
            @classmethod
            def now(cls, tz=None):
                return super().now(tz) + timedelta(milliseconds=1)

        monkeypatch.setattr("services.brager_api_service.datetime", SlightlyLaterDatetime)
        context.client.fetch_parameters.return_value = make_parameters(MAX_DATA_AGE)

        with pytest.raises(StaleDataError, match="age=180.001s"):
            context.service.collect_device_data()

        context.mapper.map.assert_not_called()
        context.client.fetch_module_connection_status.assert_called_once_with()

    def test_next_fresh_snapshot_recovers_without_reauthentication(self, context):
        fresh_parameters = make_parameters(20)
        context.client.fetch_parameters.side_effect = [make_parameters(181), fresh_parameters]
        context.client.fetch_module_connection_status.return_value = False

        with pytest.raises(StaleDataError):
            context.service.collect_device_data()

        assert context.service.collect_device_data() is sentinel.device_data

        assert context.client.fetch_parameters.call_count == 2
        context.client.fetch_module_connection_status.assert_called_once_with()
        context.mapper.map.assert_called_once_with(fresh_parameters)
        context.client.login.assert_not_called()
        context.data_service.set_brager_api.assert_not_called()

    def test_parameter_request_failure_propagates_without_diagnostics(self, context):
        error = ConnectionError("parameter request failed")
        context.client.fetch_parameters.side_effect = error

        with pytest.raises(ConnectionError) as exc_info:
            context.service.collect_device_data()

        assert exc_info.value is error
        context.client.fetch_module_connection_status.assert_not_called()
        context.mapper.map.assert_not_called()

    @pytest.mark.parametrize("max_age", [None, True, 0, -1, 180.0, "180"])
    def test_invalid_max_data_age_configuration(self, monkeypatch, max_age):
        monkeypatch.setattr(
            "services.brager_api_service.ConfigProvider.get_brager_api_config_option",
            lambda _name: max_age
        )

        with pytest.raises(ValueError, match="max_data_age"):
            BragerApiService("test@example.invalid", "test-password")

    def test_configured_max_data_age_is_used(self, context, monkeypatch):
        monkeypatch.setattr(
            "services.brager_api_service.ConfigProvider.get_brager_api_config_option",
            lambda _name: 10
        )
        service = BragerApiService("test@example.invalid", "test-password")
        context.client.fetch_parameters.return_value = make_parameters(11)

        with pytest.raises(StaleDataError, match="limit=10s"):
            service.collect_device_data()

        context.client.fetch_module_connection_status.assert_called_once_with()
        context.mapper.map.assert_not_called()
