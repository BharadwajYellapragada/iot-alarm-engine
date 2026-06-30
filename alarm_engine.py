#!/usr/bin/env python3
"""Rule-based alarm engine for IoT systems. Define thresholds in config, plug in a data source."""

import json
import time
import logging
import argparse
import importlib
from datetime import datetime
from typing import Any

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

OPERATORS = {
    ">": lambda a, b: a > b,
    "<": lambda a, b: a < b,
    ">=": lambda a, b: a >= b,
    "<=": lambda a, b: a <= b,
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
}


def load_config(path: str) -> dict:
    with open(path) as f:
        return json.load(f)


def resolve(data: dict, field: str) -> Any:
    """Dot-notation field access: 'sensor.temperature'"""
    parts = field.split(".")
    val = data
    for p in parts:
        if not isinstance(val, dict):
            return None
        val = val.get(p)
    return val


def evaluate_rule(rule: dict, data: dict) -> bool:
    field = rule["field"]
    op = rule["operator"]
    threshold = rule["threshold"]
    value = resolve(data, field)
    if value is None:
        return False
    fn = OPERATORS.get(op)
    if fn is None:
        log.warning(f"Unknown operator: {op}")
        return False
    try:
        return fn(float(value), float(threshold))
    except (TypeError, ValueError):
        return str(value) == str(threshold)


class AlarmState:
    def __init__(self):
        self._active: dict[str, dict] = {}

    def fire(self, alarm_id: str, rule: dict, data: dict) -> bool:
        """Returns True if this is a new alarm (not already active)."""
        if alarm_id not in self._active:
            self._active[alarm_id] = {
                "fired_at": datetime.utcnow().isoformat(),
                "rule": rule["name"],
                "data": data,
            }
            return True
        return False

    def clear(self, alarm_id: str) -> bool:
        """Returns True if alarm was active and is now cleared."""
        if alarm_id in self._active:
            del self._active[alarm_id]
            return True
        return False

    def active(self):
        return dict(self._active)


class AlarmEngine:
    def __init__(self, config: dict):
        self.rules = config["rules"]
        self.interval = config.get("poll_interval_seconds", 30)
        self.state = AlarmState()
        self.handlers = self._load_handlers(config.get("handlers", []))

    def _load_handlers(self, handler_configs: list) -> list:
        handlers = []
        for hcfg in handler_configs:
            module_path, cls_name = hcfg["class"].rsplit(".", 1)
            module = importlib.import_module(module_path)
            cls = getattr(module, cls_name)
            handlers.append(cls(**hcfg.get("params", {})))
        return handlers

    def _notify(self, event: str, rule: dict, data: dict):
        payload = {
            "event": event,
            "rule": rule["name"],
            "severity": rule.get("severity", "warning"),
            "timestamp": datetime.utcnow().isoformat(),
            "data": data,
        }
        log.info(f"[{event.upper()}] {rule['name']} severity={rule.get('severity','warning')}")
        for h in self.handlers:
            try:
                h.handle(payload)
            except Exception as e:
                log.error(f"Handler error: {e}")

    def evaluate(self, data_records: list[dict]):
        for record in data_records:
            device_id = record.get("device_id", "unknown")
            for rule in self.rules:
                alarm_id = f"{device_id}::{rule['name']}"
                triggered = evaluate_rule(rule, record)
                if triggered:
                    if self.state.fire(alarm_id, rule, record):
                        self._notify("alarm", rule, record)
                else:
                    if self.state.clear(alarm_id):
                        self._notify("clear", rule, record)

    def run(self, source_fn):
        """Run continuously, calling source_fn() each interval to get fresh data."""
        log.info(f"Alarm engine started, polling every {self.interval}s")
        while True:
            try:
                records = source_fn()
                self.evaluate(records)
            except Exception as e:
                log.error(f"Source error: {e}")
            time.sleep(self.interval)


def main():
    parser = argparse.ArgumentParser(description="IoT rule-based alarm engine")
    parser.add_argument("--config", required=True, help="Path to alarm config JSON")
    parser.add_argument("--source", required=True, help="Python path to source function (module.function)")
    args = parser.parse_args()

    cfg = load_config(args.config)
    engine = AlarmEngine(cfg)

    module_path, fn_name = args.source.rsplit(".", 1)
    module = importlib.import_module(module_path)
    source_fn = getattr(module, fn_name)

    engine.run(source_fn)


if __name__ == "__main__":
    main()
