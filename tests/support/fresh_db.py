"""
Fresh copy of the test database for each test, for Lambdas that commit
(promotion, rejection, staging). The first call snapshots the loaded fixture
database as a template; each later call drops the working database and
recreates it from that template.
"""
import os

import psycopg2

HOST = os.environ.get("TEST_DB_HOST", "localhost")
DB, TEMPLATE = "vswirplants", "vswirplants_template"


def _admin():
    conn = psycopg2.connect(host=HOST, dbname="postgres", user="postgres", password="test")
    conn.autocommit = True
    return conn


def reset():
    # no `with conn:` here: in psycopg2 that opens a transaction, and CREATE DATABASE can't run in one
    conn = _admin()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (TEMPLATE,))
            if not cur.fetchone():
                cur.execute(f"CREATE DATABASE {TEMPLATE} TEMPLATE {DB}")
            cur.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
            cur.execute(f"CREATE DATABASE {DB} TEMPLATE {TEMPLATE}")
    finally:
        conn.close()


def superuser():
    """A connection as postgres, for setting up and inspecting test state."""
    conn = psycopg2.connect(host=HOST, dbname=DB, user="postgres", password="test")
    conn.autocommit = True
    return conn


def rows(sql, params=None):
    conn = superuser()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()
    finally:
        conn.close()


def execute(sql, params=None):
    conn = superuser()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
    finally:
        conn.close()
