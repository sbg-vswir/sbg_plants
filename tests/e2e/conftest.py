import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "support"))
import db_api_env  # noqa: E402,F401  (fake AWS, the API as `app`)
import worker_env  # noqa: E402


@pytest.fixture(autouse=True)
def _empty_bucket():
    worker_env.clear_bucket()
    yield
