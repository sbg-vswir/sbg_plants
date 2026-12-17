import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "support"))
from db_api_env import *  # noqa: E402,F401,F403  (AWS fakes, DB secret, call(), fixtures)
