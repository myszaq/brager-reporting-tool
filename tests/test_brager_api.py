import base64
from datetime import datetime
from pprint import pprint

import credentials
from model.device_data import DeviceData
from services.app_data_service import AppDataService
from services.brager_api_client import BragerApiClient
from services.brager_api_service import BragerApiService
from services.device_data_mapper import DeviceDataMapper


class TestBragerApi:

    def test_fetch_parameters(self):
        email = base64.b64decode(credentials.brager_email).decode("utf-8")
        password = base64.b64decode(credentials.brager_password).decode("utf-8")

        with BragerApiClient() as client:
            auth_data = client.login(email, password)
            assert auth_data.get("accessToken")

            parameters = client.fetch_parameters()

            assert "P4" in parameters
            assert "P5" in parameters
            assert "P6" in parameters

            print("Boiler temperature:", parameters["P4"]["v0"]["value"])
            print("DHW temperature:", parameters["P4"]["v2"]["value"])
            print("Fuel level:", parameters["P4"]["v8"]["value"])

            boiler_temperature = parameters["P4"]["v0"]
            updated_at = datetime.fromtimestamp(boiler_temperature["updatedAt"])

            print(f"Boiler temperature: {boiler_temperature['value']}°C")
            print(f"Last parameter update: {updated_at:%Y-%m-%d %H:%M:%S}")
            print(f"Current local time: {datetime.now():%Y-%m-%d %H:%M:%S}")

            data_age = (datetime.now() - updated_at).total_seconds()
            print(f"Parameter data age: {data_age:.1f} seconds")

            print("Valve operating mode:", parameters["P6"]["v52"]["value"])
            print("Valve manual setting:", parameters["P6"]["v53"]["value"])
            print("Valve calculated setting:", parameters["P6"]["v130"]["value"])

            device_data = DeviceDataMapper().map(parameters)
            pprint(device_data)

    def test_collect_device_data(self):
        email = base64.b64decode(credentials.brager_email).decode("utf-8")
        password = base64.b64decode(credentials.brager_password).decode("utf-8")

        app_data_service = AppDataService()
        service = BragerApiService(email, password)
        device_data = service.collect_device_data()

        assert isinstance(device_data, DeviceData)
        auth_data = app_data_service.get_brager_api()
        assert auth_data is not None
        assert auth_data["accessToken"]
        assert auth_data["expiresAt"]

        print(device_data)
