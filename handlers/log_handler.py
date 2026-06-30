import logging
log = logging.getLogger(__name__)


class LogHandler:
    def handle(self, payload: dict):
        log.info(f"ALARM EVENT: {payload}")
