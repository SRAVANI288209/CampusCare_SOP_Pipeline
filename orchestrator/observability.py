"""Structured JSON-lines logging per run."""
import json
import logging
from datetime import datetime, timezone


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {"ts": datetime.now(timezone.utc).isoformat(), "level": record.levelname, "msg": record.getMessage()}
        payload.update(getattr(record, "fields", {}))
        return json.dumps(payload)


def get_run_logger(run_id, log_path):
    logger = logging.getLogger(f"crisis_sop.{run_id}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()
    h = logging.FileHandler(log_path, encoding="utf-8")
    h.setFormatter(JsonFormatter())
    logger.addHandler(h)
    return logger


def close_logger(logger):
    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()
