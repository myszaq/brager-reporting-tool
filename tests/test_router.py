from services.router_service import RouterService, SmsStatus
from utils.config_provider import ConfigProvider


class TestRouter:

    def test_sms_send(self, monkeypatch):
        recipient = ConfigProvider.get_router_config_option("recipients")[0]
        message = "Hi {0}! This is a test message from BragerReportingTool.".format(recipient["name"])

        # a manual send test must not delete any messages
        service = RouterService()
        monkeypatch.setitem(ConfigProvider.config["Router"], "sms_cleanup", {"enabled": False})
        assert service.send_message(recipient["phone_number"], message) == SmsStatus.SUCCESS
