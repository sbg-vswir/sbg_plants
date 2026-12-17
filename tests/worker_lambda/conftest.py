import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "support"))
from aws_fakes import use_lambda  # noqa: E402
import worker_env  # noqa: E402,F401

main = use_lambda("worker_lambda")


@pytest.fixture(autouse=True)
def _empty_bucket():
    worker_env.clear_bucket()
    yield
