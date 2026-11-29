"""Keep pytest upload jobs separate from the running application."""

import pytest


@pytest.fixture(autouse=True)
def isolated_upload_registry(tmp_path, monkeypatch):

    monkeypatch.setenv(
        "QUIZPDF_UPLOAD_JOB_DB",
        str(
            tmp_path
            / "upload-jobs"
            / "jobs.sqlite3"
        ),
    )
