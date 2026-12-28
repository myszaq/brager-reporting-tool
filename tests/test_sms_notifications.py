"""Offline SMS tests. Run with python -m pytest -q tests/test_sms_notifications.py."""
import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
import requests
from huawei_lte_api.enums.sms import BoxTypeEnum
from requests.adapters import HTTPAdapter

from model.notification_data import NotificationData
from services import router_service
from services.app_data_service import AppDataService
from services.notification_service import NotificationService
from services.router_service import RouterService, SmsStatus
from utils import date_utils
from utils.config_provider import APP_VERSION, ConfigProvider

NOW = datetime(2026, 12, 28, 12)
PHONE = "+48111111111"
OTHER = "+48222222222"
OK = "<response>OK</response>"
PENDING = f"<response><Phone>{PHONE}</Phone><CurIndex>3</CurIndex><TotalCount>3</TotalCount></response>"
SUCCESS = f"<response><SucPhone>{PHONE}</SucPhone></response>"
FAILED = f"<response><FailPhone>{PHONE}</FailPhone></response>"


class TestSmsNotifications:
    @pytest.fixture(autouse=True)
    def isolated_config(self, monkeypatch, tmp_path):
        def block_network(*_args, **_kwargs):
            pytest.fail("Unexpected HTTP request")

        monkeypatch.setattr(HTTPAdapter, "send", block_network)
        monkeypatch.setattr(AppDataService, "json_file_path", str(tmp_path / "persistence.json"))
        monkeypatch.setattr(AppDataService, "data_dict", {}, raising=False)
        recipients = [{"name": "A", "phone_number": PHONE}]
        monkeypatch.setitem(ConfigProvider.config, "Router", {
            "router_url": "http://router.test/",
            "recipients": recipients,
            "sms_cleanup": {"enabled": True, "outbox_threshold": 30, "retention_days": 7},
        })
        monkeypatch.setitem(ConfigProvider.config, "Notification", {
            "feeder_efficiency_threshold": 12.0, "feeder_efficiency_notification_interval": 15,
        })
        monkeypatch.setattr(NotificationService, "recipients_list", recipients)
        monkeypatch.setattr(NotificationService, "low_fuel_level", 25)
        monkeypatch.setattr(NotificationService, "critical_fuel_level", 15)
        monkeypatch.setattr(NotificationService, "low_fuel_notification_interval", 240)
        monkeypatch.setattr(NotificationService, "critical_fuel_notification_interval", 120)

    @pytest.fixture
    def router(self, monkeypatch):
        """Use the Huawei client with fake HTTP responses and a virtual clock."""
        state = SimpleNamespace(seconds=0, posts=[], statuses=[SUCCESS], response=OK, counts=0, timeouts=[])
        clock = Mock()
        clock.monotonic.side_effect = lambda: state.seconds
        clock.sleep.side_effect = lambda delay: setattr(state, "seconds", state.seconds + delay)
        monkeypatch.setattr(router_service, "time", clock)
        monkeypatch.setattr(router_service.credentials, "router_password", "dGVzdA==")
        monkeypatch.setattr("huawei_lte_api.Connection.UserSession", Mock())

        def fake_send(_adapter, request, **kwargs):
            if not request.url.startswith("http://router.test/"):
                pytest.fail("Unexpected HTTP destination")
            if request.path_url == "/":
                body = '<meta name="csrf_token" content="test">'
            elif request.path_url == "/api/sms/sms-count":
                state.counts += 1
                body = "<response><LocalOutbox>0</LocalOutbox><LocalDraft>0</LocalDraft></response>"
            elif request.path_url == "/api/sms/send-sms":
                state.posts.append(request.body.decode())
                body = state.response
            elif request.path_url == "/api/sms/send-status":
                state.timeouts.append(kwargs["timeout"])
                body = state.statuses.pop(0) if len(state.statuses) > 1 else state.statuses[0]
            else:
                pytest.fail(request.path_url)
            if isinstance(body, Exception):
                raise body
            response = requests.Response()
            response.status_code = 200
            response._content = body.encode()
            return response

        monkeypatch.setattr(HTTPAdapter, "send", fake_send)
        return state

    @pytest.fixture
    def notify(self, monkeypatch):
        def run(seconds, level=50, efficiency=9.8):
            timestamp = (NOW + timedelta(seconds=seconds)).strftime("%d-%m-%Y %H:%M:%S")
            monkeypatch.setattr(date_utils, "get_current_datetime", Mock(return_value=timestamp))
            data = NotificationData(fuel_level=level, feeder_efficiency=efficiency)
            NotificationService().set_notification_data(data).send_sms_notification()

        return run

    @pytest.mark.parametrize("final,expected", [(SUCCESS, SmsStatus.SUCCESS), (FAILED, SmsStatus.FAILED)])
    def test_multipart(self, router, final, expected):
        router.statuses = [PENDING, f"<response><SucPhone>{OTHER}</SucPhone></response>", final]
        message = "Kocioł 65°C\n" * 15
        assert RouterService().send_message(PHONE, message) == expected
        assert router.seconds == 2
        assert len(router.posts) == 1
        assert PHONE in router.posts[0] and message in router.posts[0]
        assert "<Reserved>0</Reserved>" in router.posts[0]

    def test_status_timeout(self, router):
        router.statuses = [PENDING]
        assert RouterService().send_message(PHONE, "test") == SmsStatus.TIMEOUT
        assert router.seconds == RouterService.STATUS_TIMEOUT
        assert router.timeouts[-1] == 1
        assert len(router.posts) == 1

    @pytest.mark.parametrize("response,expected", [
        (requests.Timeout(), SmsStatus.UNKNOWN),
        ("<response>ERROR</response>", SmsStatus.FAILED),
        ("<error><code>113004</code></error>", SmsStatus.UNKNOWN),
    ])
    def test_submission_error(self, router, response, expected):
        router.response = response
        assert RouterService().send_message(PHONE, "test") == expected
        assert len(router.posts) == 1
        assert not router.timeouts

    @pytest.mark.parametrize("status", [FAILED, PENDING, requests.Timeout()])
    def test_failed_attempt_is_not_replayed(self, notify, router, status):
        router.statuses = [status]
        notify(0, 20, 13)
        notify(60, 20, 13)
        assert len(router.posts) == 2
        assert router.counts == 1
        notify(900, 20, 13)
        assert len(router.posts) == 3
        assert router.counts == 2

    @pytest.mark.parametrize("level,minutes", [(25, 240), (15, 120)])
    def test_fuel_reminders(self, notify, router, level, minutes):
        notify(0, level)
        notify(minutes * 60 - 1, level)
        assert len(router.posts) == 1
        notify(minutes * 60, level)
        assert len(router.posts) == 2
        assert all(f"{level}%" in post and APP_VERSION in post for post in router.posts)

    def test_transitions_and_refill(self, notify, router):
        for minute, level in enumerate([26, 25, 16, 15, 10, 100, 100, 99]):
            notify(minute * 60, level)
        assert len(router.posts) == 3
        assert all(part in post for part, post in zip(["25%", "15%", "100%"], router.posts))
        assert AppDataService.data_dict["fuel_refill_dates"] == ["28-12-2026 12:05:00"]

    def test_feeder_boundary(self, notify, router):
        for seconds, value in [(0, None), (60, 12), (120, 12.1), (1019, 14), (1020, 14)]:
            notify(seconds, efficiency=value)
        assert len(router.posts) == 2
        assert "12.1 kg/h" in router.posts[0] and "14.0 kg/h" in router.posts[1]

    def test_interrupted_batch(self, monkeypatch, notify):
        NotificationService.recipients_list.extend([
            {"name": "duplicate", "phone_number": PHONE}, {"name": "B", "phone_number": OTHER},
        ])
        sender = Mock(side_effect=[SmsStatus.SUCCESS, KeyboardInterrupt()])
        monkeypatch.setattr(RouterService, "send_message", sender)
        with pytest.raises(KeyboardInterrupt):
            notify(0, 20)
        notify(60, 20)
        assert [item.args[0] for item in sender.call_args_list] == [PHONE, OTHER]

    def test_cleanup_error_does_not_cancel_alert(self, router, monkeypatch):
        monkeypatch.setattr("huawei_lte_api.api.Sms.Sms.sms_count", Mock(side_effect=requests.Timeout()))
        assert RouterService().send_message(PHONE, "test") == SmsStatus.SUCCESS
        assert len(router.posts) == 1

    @pytest.mark.parametrize("setting", [{"enabled": False}, {"retention_days": 0}, {"outbox_threshold": -1}])
    def test_disabled_or_invalid_cleanup(self, setting):
        ConfigProvider.config["Router"]["sms_cleanup"] = setting
        sms = Mock()
        RouterService()._cleanup_sms(sms)
        assert not sms.mock_calls

    @pytest.fixture
    def state(self):
        return Path(AppDataService.json_file_path)

    def test_reminders_after_restart_and_recovery(self, state, monkeypatch, notify):
        send = Mock()
        monkeypatch.setattr(RouterService, "send_message", send)
        for minute, value in [(0, 14), (3, None), (14, 14), (15, 14), (16, 12), (17, 14)]:
            notify(minute * 60, 20, value)
        first, fuel, reminder, new_alert = send.call_args_list
        assert first == reminder == new_alert == call(PHONE, first.args[1])
        assert "14.0 kg/h" in first.args[1]
        assert first.args[1].endswith(f"BragerReportingTool {APP_VERSION}")
        assert "20%" in fuel.args[1]
        assert json.loads(state.read_text())["last_sms_date"] == {
            "fuel_notification": "28-12-2026 12:00:00", "feeder_notification": "28-12-2026 12:17:00",
        }

    @staticmethod
    def message(index, age, phone=PHONE):
        return {"Index": str(index), "Date": str(NOW - age), "Phone": phone}

    @pytest.mark.parametrize("count,limit", [(0, 30), (29, 30), (30, 30), (31, 30), (38, 30), (42, 30), (3, 0)])
    def test_retention_across_pages(self, count, limit, monkeypatch):
        # Oldest first, deliberately unrelated to the numeric order of IDs.
        rows = [self.message(100 - i, timedelta(minutes=count - i)) for i in range(count)]
        sms = Mock()
        sms.sms_count.return_value = {"LocalOutbox": str(count), "LocalDraft": "1"}
        events = []

        def get_page(page, box_type, read_count):
            events.append("list")
            if box_type == BoxTypeEnum.LOCAL_DRAFT:
                return {"Messages": {"Message": {"Index": "200"}}}
            start = (page - 1) * read_count
            return {"Messages": {"Message": rows[start:start + read_count]}}

        sms.get_sms_list.side_effect = get_page
        sms.delete_sms.side_effect = lambda _: events.append("delete") or "OK"
        monkeypatch.setitem(ConfigProvider.config, "Router", {
            "sms_cleanup": {"outbox_threshold": limit, "retention_days": 7},
            "recipients": [{"phone_number": PHONE}],
        })
        monkeypatch.setattr(router_service, "datetime", Mock(now=lambda: NOW, strptime=datetime.strptime))
        RouterService()._cleanup_sms(sms)
        expected = [100 - i for i in range(max(0, count - limit))] + [200]
        assert sms.delete_sms.call_args_list == [call(i) for i in sorted(expected)]
        assert "list" not in events[events.index("delete"):]

    @pytest.fixture
    def deleted_ids(self, monkeypatch):
        monkeypatch.setattr(router_service, "datetime", Mock(now=lambda: NOW, strptime=datetime.strptime))

        def run(entries, limit):
            ConfigProvider.config["Router"]["sms_cleanup"]["outbox_threshold"] = limit
            sms = Mock()
            sms.sms_count.return_value = {"LocalOutbox": str(len(entries)), "LocalDraft": "0"}
            sms.get_sms_list.return_value = {"Messages": {"Message": entries}}
            sms.delete_sms.return_value = OK
            RouterService()._cleanup_sms(sms)
            return {item.args[0] for item in sms.delete_sms.call_args_list}

        return run

    @pytest.mark.parametrize("limit,expected", [(30, {1}), (2, {1, 2}), (0, {1, 2, 3})])
    def test_age_or_rank_and_protected_numbers(self, deleted_ids, limit, expected):
        week = timedelta(days=7)
        entries = [
            self.message(1, week + timedelta(seconds=1)),
            self.message(2, week),
            self.message(3, timedelta(hours=1)),
            self.message(4, timedelta(minutes=1), "+48222222222"),
            self.message(5, week * 2, "+48222222222"),
            {"Index": "6", "Phone": PHONE, "Date": "invalid"},
            {"Index": "-1", "Phone": PHONE, "Date": str(NOW)},
        ]
        assert deleted_ids(entries, limit) == expected

    def test_equal_dates(self, deleted_ids):
        rows = [self.message(i, timedelta(hours=1)) for i in (2, 1, 3)]
        assert deleted_ids(rows, 2) == {1}
