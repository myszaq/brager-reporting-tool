import base64

from huawei_lte_api.Client import Client
from huawei_lte_api.Connection import Connection
from huawei_lte_api.enums.client import ResponseEnum
from huawei_lte_api.enums.sms import TextModeEnum

import credentials
from utils.config_provider import ConfigProvider


class TestRouter:

    def test_sms_send(self):
        with Connection(
            url=ConfigProvider.get_router_config_option("router_url"),
            username="admin",
            password=base64.b64decode(credentials.router_password).decode("utf-8"),
            timeout=10
        ) as connection:
            client = Client(connection)
            recipient = ConfigProvider.get_router_config_option("recipients")[0]

            message = "Hi {0}! This is test message from BragerReportingTool.".format(recipient["name"])
            response = client.sms.send_sms([recipient["phone_number"]], message, text_mode=TextModeEnum.UCS2)

            print(response)
            print(response == ResponseEnum.OK.value)
            send_status = client.sms.send_status()
            print(send_status)
            assert recipient["phone_number"] in [send_status.get("Phone"), send_status.get("SucPhone")]
