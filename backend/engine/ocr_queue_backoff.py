"""Retry only explicit PaddleOCR queue-full rejections."""

import logging
import random
import threading
import time

from .paddle_client import PaddleOCRAPIError


logger = logging.getLogger("quizpdf")

_lock = threading.Lock()
_not_before = 0.0

MAX_RETRIES = 3

QUEUE_MESSAGE = "\u4efb\u52a1\u63d0\u4ea4\u961f\u5217\u5df2\u6ee1\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5"


class QueueFullError(PaddleOCRAPIError):

    provider_code = 10010

    def __init__(self):
        super().__init__("submit", 400)


def is_queue_full(response):

    if response.status_code != 400:
        return False

    try:
        body = response.json()
    except ValueError:
        return False

    return (
        isinstance(body, dict)
        and type(body.get("code")) is int
        and body["code"] == 10010
        and body.get("msg") == QUEUE_MESSAGE
        and body.get("data") in (None, {})
        and not body.get("jobId")
        and not body.get("job_id")
    )


def defer_submissions(rejections):

    global _not_before

    delay = min(
        60.0,
        10.0 * 2 ** (rejections - 1),
    )

    with _lock:
        _not_before = max(
            _not_before,
            time.monotonic() + delay,
        )

    return delay


def cooling_down():

    with _lock:
        return time.monotonic() < _not_before


def wait_for_queue():

    deadline = time.monotonic() + 120.0

    while True:

        with _lock:
            remaining = (
                _not_before - time.monotonic()
            )

        if remaining <= 0:
            return

        delay = remaining + random.uniform(
            0.25,
            1.5,
        )

        if time.monotonic() + delay > deadline:
            raise QueueFullError()

        logger.info(
            "paddleocr:queue status=cooldown seconds=%.2f",
            delay,
        )

        time.sleep(delay)
