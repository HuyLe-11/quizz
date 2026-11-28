"""Opt-in bounded OCR scheduling and multipart transport."""

from concurrent.futures import (
    FIRST_COMPLETED,
    ThreadPoolExecutor,
    wait,
)

import logging
import os

import requests

from urllib3.filepost import encode_multipart_formdata

from .ocr_queue_backoff import cooling_down


logger = logging.getLogger("quizpdf")


class MultipartBody:

    def __init__(self, data, filename, pdf):

        self.body, self.content_type = (
            encode_multipart_formdata([
                *data.items(),
                (
                    "file",
                    (
                        filename,
                        pdf.read(),
                        "application/pdf",
                    ),
                ),
            ])
        )

    def __len__(self):
        return len(self.body)

    def __iter__(self):

        chunk_size = 16 * 1024

        for start in range(
            0,
            len(self.body),
            chunk_size,
        ):
            yield self.body[
                start:start + chunk_size
            ]


def post_multipart(
    url,
    *,
    headers,
    data,
    files,
    timeout,
    allow_redirects,
):

    if os.getenv(
        "PADDLEOCR_STREAM_MULTIPART",
        "0",
    ) != "1":

        return requests.post(
            url,
            headers=headers,
            data=data,
            files=files,
            timeout=timeout,
            allow_redirects=allow_redirects,
        )

    filename, pdf, _ = files["file"]

    body = MultipartBody(
        data,
        filename,
        pdf,
    )

    outgoing = {
        **headers,
        "Content-Type": body.content_type,
        "Content-Length": str(len(body)),
        "Connection": "close",
    }

    logger.info(
        "paddleocr:transport "
        "mode=multipart_stream bytes=%d",
        len(body),
    )

    return requests.post(
        url,
        headers=outgoing,
        data=body,
        timeout=timeout,
        allow_redirects=allow_redirects,
    )


def worker_count(journal, count):

    raw = os.getenv(
        "PADDLEOCR_BATCH_WORKERS",
        "1",
    )

    if raw not in {"1", "2", "3"}:
        raise ValueError(
            "PADDLEOCR_BATCH_WORKERS "
            "must be 1, 2 or 3"
        )

    # Parallel OCR requires a durable journal.
    # Registered-mark context remains sequential.

    if (
        journal is None
        or os.getenv(
            "QUIZPDF_REGISTERED_MARKS_ENABLED",
            "0",
        ) == "1"
        or os.getenv(
            "QUIZPDF_REGISTERED_MARKS_SUPPLEMENTAL_OCR",
            "0",
        ) == "1"
    ):
        return 1

    return 1 if cooling_down() else min(int(raw), count)


def run_batches(batches, process, workers):

    if workers <= 1:

        for index, batch in enumerate(
            batches,
            1,
        ):
            yield process(index, batch)

        return

    logger.info(
        "paddleocr:scheduler "
        "workers=%d batches=%d",
        workers,
        len(batches),
    )

    results = {}
    items = iter(enumerate(batches, 1))

    with ThreadPoolExecutor(
        max_workers=workers,
        thread_name_prefix="ocr-batch",
    ) as pool:

        pending = {}

        def enqueue():

            item = next(items, None)

            if item is not None:

                index, batch = item

                future = pool.submit(
                    process,
                    index,
                    batch,
                )

                pending[future] = index

        for _ in range(workers):
            enqueue()

        try:

            while pending:

                done, _ = wait(
                    pending,
                    return_when=FIRST_COMPLETED,
                )

                for future in sorted(
                    done,
                    key=lambda f: pending[f],
                ):

                    index = pending.pop(future)

                    results[index] = (
                        future.result()
                    )

                for _ in done:
                    enqueue()

        except BaseException:

            for future in pending:
                future.cancel()

            logger.warning(
                "paddleocr:scheduler status=stopped; "
                "waiting for in-flight batches"
            )

            raise

    # Completion order can differ from PDF order.

    for index in range(
        1,
        len(batches) + 1,
    ):
        yield results[index]
