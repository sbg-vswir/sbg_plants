import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "support"))
from aws_fakes import use_lambda  # noqa: E402  (DB secret -> test Postgres as authenticator)

main = use_lambda("enums_api")
