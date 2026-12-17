"""
GET /enums — the filter dropdown values, straight from the database's enum types.

What must hold: every enum the frontend filters on is served, with every value
the database allows, in the schema's order — so a value added with
add_enum_values.py shows up in the filters, and a renamed type is caught here
rather than silently emptying a dropdown.
"""
import json
import os
import re

import pytest

from aws_fakes import REPO
from conftest import main
import app.main as m
from app.enum_config import ENUM_KEY_MAP

TYPES_SQL = open(os.path.join(REPO, "schema", "plants_v5_types.sql")).read()
VIEWCONFIG = open(os.path.join(REPO, "api", "frontend", "react-app", "src", "viewConfig.js")).read()


def schema_values(typname):
    """Values of one enum type as schema/plants_v5_types.sql declares them, in order."""
    match = re.search(r'"%s"\s+AS\s+ENUM\s*\((.*?)\);' % re.escape(typname), TYPES_SQL, re.S)
    assert match, f"enum type {typname} is not in plants_v5_types.sql"
    return [v.replace("''", "'") for v in re.findall(r"'((?:[^']|'')*)'", match.group(1))]


def get_enums():
    m._ENUMS_CACHE = None
    resp = main.lambda_handler({"rawPath": "/enums", "httpMethod": "GET"}, None)
    assert resp["statusCode"] == 200, resp["body"]
    return json.loads(resp["body"])


@pytest.mark.parametrize("typname,key", sorted(ENUM_KEY_MAP.items()))
def test_each_enum_is_served_complete_and_in_schema_order(typname, key):
    assert get_enums()[key] == schema_values(typname)


def test_only_whitelisted_enums_are_served():
    assert set(get_enums()) == set(ENUM_KEY_MAP.values())


def test_every_enum_the_frontend_declares_is_served():
    block = VIEWCONFIG[VIEWCONFIG.index("export const ENUMS = {"):]
    block = block[:block.index("\n};")]
    frontend_keys = set(re.findall(r"^\s{2}(\w+):\s*\[", block, re.M))
    assert frontend_keys and frontend_keys <= set(get_enums()), frontend_keys - set(get_enums())


def test_cached_between_requests(monkeypatch):
    first = get_enums()
    monkeypatch.setattr(m, "execute_query", lambda *a: [("TAXA", "only this")])
    resp = main.lambda_handler({"rawPath": "/enums", "httpMethod": "GET"}, None)
    assert json.loads(resp["body"]) == first


def test_cache_expires(monkeypatch):
    get_enums()
    monkeypatch.setattr(m, "_ENUMS_CACHED_AT", -10_000.0)
    monkeypatch.setattr(m, "execute_query", lambda *a: [("TAXA", "fresh"), ("pg_secret_type", "x")])
    resp = main.lambda_handler({"path": "/enums/", "httpMethod": "get"}, None)
    assert json.loads(resp["body"]) == {"taxa": ["fresh"]}        # unlisted types dropped


def test_database_error_is_500(monkeypatch):
    m._ENUMS_CACHE = None

    def boom(*a):
        raise RuntimeError("db down")
    monkeypatch.setattr(m, "execute_query", boom)
    resp = main.lambda_handler({"rawPath": "/enums", "httpMethod": "GET"}, None)
    assert resp["statusCode"] == 500 and "db down" in resp["body"]


def test_connection_failure_raises(monkeypatch):
    from app import db
    monkeypatch.setattr(db, "DB_HOST", "no-such-host.invalid")
    with pytest.raises(Exception):
        db.get_connection()


def test_warmer_and_unknown_route():
    assert main.lambda_handler({"warmer": True}, None) == {"statusCode": 200, "body": "warm"}
    assert main.lambda_handler({"rawPath": "/other"}, None)["statusCode"] == 404
