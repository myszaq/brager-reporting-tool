from services.controller import Controller
from utils.config_provider import APP_VERSION
from utils.logger import logger

if __name__ == "__main__":
    logger.info(f"BragerReportingTool {APP_VERSION} app started.")
    Controller().execute()
    logger.info("BragerReportingTool app finished.")
