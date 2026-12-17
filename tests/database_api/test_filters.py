"""
Filter building: each filter shape must produce the SQL condition it claims to.
Checked by running the clause against the test database, not by string matching,
so a wrong operator or a dropped condition shows up as wrong rows.
"""
import pytest

from app.db import get_connection
from app.filter import build_where_clause
from app.filter_utils import _build_boolean_clause, _build_numeric_clause, _build_string_clause


def pixels_where(filters):
    where, params = build_where_clause("extracted_spectra_view", filters)
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(f'SELECT pixel_id FROM vswir_plants.extracted_spectra_view{where} ORDER BY 1', params)
        return [r[0] for r in cur.fetchall()]


@pytest.mark.parametrize("filters,expected", [
    ({}, [101, 102, 111, 201, 301, 302, 303, 401]),
    ({"pixel_id": 201}, [201]),
    ({"pixel_id": [101, 401, None]}, [101, 401]),
    ({"pixel_id": [None]}, [101, 102, 111, 201, 301, 302, 303, 401]),     # nothing to filter on
    ({"pixel_id": []}, [101, 102, 111, 201, 301, 302, 303, 401]),
    ({"pixel_id": {"min": 200, "max": 302}}, [201, 301, 302]),
    ({"pixel_id": {"min": 400}}, [401]),
    ({"pixel_id": {"min": None, "max": 102}}, [101, 102]),
    ({"pixel_id": [[101, 102], [303, 303]]}, [101, 102, 303]),           # ranges, incl. a single id
    ({"pixel_id": [(301, 302)]}, [301, 302]),
    ({"plot_name": "C"}, [301, 302, 303]),
    ({"plot_name": ["A", "B"]}, [101, 102, 111, 201]),
    ({"plot_name": []}, [101, 102, 111, 201, 301, 302, 303, 401]),
    ({"plot_name": [None]}, [101, 102, 111, 201, 301, 302, 303, 401]),
    ({"shade_mask": True}, [111]),
    ({"shade_mask": "false"}, [101, 102, 201, 301, 302, 303, 401]),
    ({"sensor_date": "2022-01-01", "granule_id": "G2"}, [111, 401]),
    ({"sensor_date": ["2022-01-01", None]}, [101, 102, 111, 201, 301, 302, 303, 401]),
    ({"sensor_date": []}, [101, 102, 111, 201, 301, 302, 303, 401]),
    ({"sensor_date": [None]}, [101, 102, 111, 201, 301, 302, 303, 401]),
    ({"plot_id": None}, [101, 102, 111, 201, 301, 302, 303, 401]),       # None values are skipped
])
def test_filter_selects_exactly(filters, expected):
    assert pixels_where(filters) == expected


def test_trait_date_range():
    where, params = build_where_clause("trait_view", {"start_date": "2022-03-03", "end_date": "2022-03-03"})
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(f"SELECT plot_name FROM vswir_plants.trait_view{where}", params)
        assert [r[0] for r in cur.fetchall()] == ["C"]


def test_unknown_view():
    with pytest.raises(ValueError):
        build_where_clause("nope", {})


def test_column_not_allowed():
    with pytest.raises(ValueError, match="not allowed"):
        build_where_clause("trait_view", {"password": "x"})


def test_unknown_field_type(monkeypatch):
    from app import filter as f
    monkeypatch.setattr(f, "_get_field_type", lambda v, c: "mystery")
    with pytest.raises(ValueError, match="Unknown field type"):
        build_where_clause("trait_view", {"trait": "x"})


def test_invalid_boolean():
    with pytest.raises(ValueError):
        _build_boolean_clause("shade_mask", 3, [], [])


def test_builders_skip_empty_lists():
    clauses, params = [], []
    _build_string_clause("c", [], clauses, params)
    _build_numeric_clause("c", [], clauses, params)
    assert clauses == [] and params == []
