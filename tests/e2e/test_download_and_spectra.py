"""
End to end: what a scientist downloads, and whether it joins correctly.

  1. search          — the real API handler (/query), fetched page by page
  2. linked_query.csv — the site's own download code (linkedQueryExport.js, run in Node)
  3. spectra job      — the site's requests: /query/metadata for the wavelengths, then
                        /query/extracted_spectra_view, which queues an SQS job
  4. spectra CSV      — the real worker Lambda runs that job into (fake) S3
  5. join             — trait rows to spectra on pixel_id, as a user would

The check that matters: every trait row joins to spectra from its own plot, on
its own granule, and to all of them. Fixture spectra encode their pixel (band 1 =
pixel_id + 0.5), so a spectrum joined to the wrong row shows up.
"""
import csv
import io
import json
import os
import subprocess
import tempfile

import pytest

from aws_fakes import REPO, load_lambda_aside
from db_api_env import ADMIN, call, sqs_messages  # noqa: F401  (fixture)
from worker_env import read_csv, s3_keys, sqs_event

worker = load_lambda_aside("worker_lambda")

PLOT_OF_PIXEL = {101: 1, 102: 1, 111: 1, 201: 2, 301: 3, 302: 3, 303: 3, 401: 4, 501: 5, 502: 5}
GRANULE_OF_PIXEL = {101: "G1", 102: "G1", 111: "G2", 201: "G1", 301: "G1", 302: "G1", 303: "G1",
                    401: "G2", 501: "G3", 502: "G3"}


def ok(path, body, claims=None):
    status, data, _ = call(path, body, claims=claims)
    assert status == 200, (path, data)
    return data


def search_all_pages(body, page_size, claims=None):
    """As fetchLinkedQueryAll does: page 1, then the rest, json format."""
    first = ok("/query", {**body, "format": "json", "limit": page_size, "offset": 0}, claims)
    pages = [first]
    for off in range(page_size, first["total_plots"], page_size):
        pages.append(ok("/query", {**body, "format": "json", "limit": page_size, "offset": off}, claims))
    return pages


def frontend_export(pages):
    """Run the site's download code on the pages; return (csv rows as dicts, pixel ranges)."""
    with tempfile.TemporaryDirectory() as d:
        src, out = os.path.join(d, "pages.json"), os.path.join(d, "out.json")
        with open(src, "w") as f:
            json.dump(pages, f)
        subprocess.run(["node", os.path.join(REPO, "tests", "e2e", "frontend_export.mjs"), src, out], check=True)
        with open(out) as f:
            result = json.load(f)
    rows = list(csv.DictReader(io.StringIO(result["csv"]))) if result["csv"] else []
    return rows, result["ranges"]


def spectra_files(ranges, sqs_messages, schema=None, claims=None):
    """As extractSpectra does, one job per sensor calibration; run each job in the worker."""
    files = []
    for key, pixel_ranges in ranges.items():
        campaign, sensor, sensor_date = key.split("|")
        meta_req = {"format": "json", "select": ["wavelength_center", "fwhm"],
                    "filters": {"campaign_name": campaign, "sensor_name": sensor, "sensor_date": sensor_date}}
        if schema:
            meta_req["schema"] = schema
        (meta,) = ok("/query/metadata", meta_req, claims)
        payload = {"format": "parquet", "filters": {"pixel_id": pixel_ranges},
                   "metadata": {"campaign_name": campaign, "sensor_name": sensor, "sensor_date": sensor_date,
                                "wavelength_center": meta["wavelength_center"], "fwhm": meta["fwhm"],
                                "spectral_column": "radiance"}}
        if schema:
            payload["schema"] = schema
        job_id = ok("/query/extracted_spectra_view", payload, claims)["job_id"]
        (msg,) = sqs_messages()
        worker.lambda_handler(sqs_event(msg), None)
        (key_,) = [k for k in s3_keys() if job_id in k]
        files.append(read_csv(key_))
    return files


def spectra_by_pixel(files):
    out = {}
    for rows in files:
        header = rows[0]
        for r in rows[1:]:
            rec = dict(zip(header, r))
            assert rec["pixel_id"] not in out, f"pixel {rec['pixel_id']} in two spectra files"
            out[int(rec["pixel_id"])] = rec
    return out


def check_join(trait_rows, spectra):
    """Every trait row's pixel_ids join to spectra of its own plot and granule; returns the join."""
    joined = {}
    for t in trait_rows:
        ids = [int(p) for p in t["pixel_ids"].split(";")] if t.get("pixel_ids") else []
        assert len(ids) == int(t["pixel_count"] or 0)
        for pid in ids:
            s = spectra[pid]                                   # every listed pixel has a spectrum
            assert int(s["plot_id"]) == int(t["plot_id"]), f"{t['plot_name']} row joined plot {s['plot_id']}'s pixel {pid}"
            assert s["granule_id"] == t["granule_id"], f"{t['plot_name']} row on {t['granule_id']} joined {s['granule_id']}"
            assert float(s["450.0000|5.0000"]) == pid + 0.5     # and the spectrum is that pixel's
        joined.setdefault((t["plot_name"], t["trait"], t.get("granule_id")), []).extend(ids)
    return {k: sorted(v) for k, v in joined.items()}


# ---------------------------------------------------------------------------

@pytest.mark.parametrize("page_size", [100, 1])     # 1: every granule split across pages
def test_full_search_download_and_join(page_size, sqs_messages):
    trait_rows, ranges = frontend_export(search_all_pages({}, page_size))
    assert ranges == {"SHIFT|AVIRIS-NG|2022-01-01": [[101, 102], [111, 111], [201, 201], [301, 303], [401, 401]]}
    spectra = spectra_by_pixel(spectra_files(ranges, sqs_messages))
    assert sorted(spectra) == [101, 102, 111, 201, 301, 302, 303, 401]      # every result pixel, once

    assert check_join(trait_rows, spectra) == {
        ("A", "nitrogen", "G1"): [101, 102], ("A", "nitrogen", "G2"): [111],
        ("A", "lma", "G1"): [101, 102],      ("A", "lma", "G2"): [111],
        ("B", "nitrogen", "G1"): [201],
        ("C", "carbon", "G1"): [301, 302, 303],
    }


def test_trait_values_survive_the_round_trip(sqs_messages):
    trait_rows, _ = frontend_export(search_all_pages({}, 100))
    got = sorted((r["plot_name"], r["trait"], r["granule_id"], float(r["value"])) for r in trait_rows)
    assert got == [("A", "lma", "G1", 80.0), ("A", "lma", "G2", 80.0),
                   ("A", "nitrogen", "G1", pytest.approx(2.1)), ("A", "nitrogen", "G2", pytest.approx(2.1)),
                   ("B", "nitrogen", "G1", 1.5), ("C", "carbon", "G1", 45.0)]
    by = {(r["plot_name"], r["granule_id"]): r for r in trait_rows}
    assert by[("A", "G2")]["acquisition_date"].startswith("2022-04-01")
    assert by[("B", "G1")]["sensor_name"] == "AVIRIS-NG"


def test_one_plot_downloads_only_its_own_pixels(sqs_messages):
    """The bug found on 2026-12-16: plot B's row listed every plot's pixels on G1."""
    trait_rows, ranges = frontend_export(search_all_pages({"trait_filters": {"plot_name": "B"}}, 100))
    assert [(r["plot_name"], r["pixel_ids"], r["pixel_count"]) for r in trait_rows] == [("B", "201", "1")]
    assert ranges == {"SHIFT|AVIRIS-NG|2022-01-01": [[201, 201]]}
    spectra = spectra_by_pixel(spectra_files(ranges, sqs_messages))
    assert sorted(spectra) == [201]
    assert check_join(trait_rows, spectra) == {("B", "nitrogen", "G1"): [201]}


def test_granule_filter_downloads_only_that_granule(sqs_messages):
    body = {"granule_filters": {"acquisition_date_start": "2022-03-15"}}
    trait_rows, ranges = frontend_export(search_all_pages(body, 100))
    assert {r["granule_id"] for r in trait_rows} == {"G2"}
    spectra = spectra_by_pixel(spectra_files(ranges, sqs_messages))
    assert sorted(spectra) == [111, 401]
    assert check_join(trait_rows, spectra) == {("A", "nitrogen", "G2"): [111], ("A", "lma", "G2"): [111]}


def test_staging_download_and_join(sqs_messages):
    trait_rows, ranges = frontend_export(search_all_pages({"schema": "staging"}, 100, ADMIN))
    spectra = spectra_by_pixel(spectra_files(ranges, sqs_messages, schema="staging", claims=ADMIN))
    assert sorted(spectra) == [501, 502]
    assert check_join(trait_rows, spectra) == {("E", "nitrogen", "G3"): [501, 502]}
