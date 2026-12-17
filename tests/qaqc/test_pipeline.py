"""
The whole ingestion path with a valid bundle (tests/qaqc/bundle.py):

  upload -> QAQC (passes) -> staging -> promotion -> production views

Every staged and promoted value is checked against the bundle, including which
pixels and spectra belong to which plot.
"""
import os

import boto3
import pytest

import fresh_db
from aws_fakes import db_secret, load_lambda_aside
from bundle import CAMPAIGN, PIXELS, band_values, bundle, pixel_lonlat
from conftest import TABLE, messages, run_qaqc

os.environ["PROMOTION_DB_SECRET_ARN"] = db_secret("promotion-secret", "ingestion_promotion")
promotion = load_lambda_aside("ingestion/promotion")
SUPERADMIN = {"requestContext": {"authorizer": {"jwt": {"claims": {"cognito:groups": "[superadmins]"}}}}}


def staged(sql):
    return fresh_db.rows(sql.replace("{s}", "vswir_plants_staging"))


def test_valid_bundle_passes_with_no_warnings():
    status, report, item = run_qaqc("chess-1", bundle())
    assert status == "QAQC_PASS", messages(report)
    assert messages(report, "warnings") == []
    assert report["files"]["_summary"] == {
        "campaigns": 1, "sensors": 1, "granules": 1, "plots": 2, "plot_granule_combos": 2, "samples": 2,
        "traits": 3, "pixels": 5, "dois": 1,
        "files_provided": ["campaign_metadata", "doi", "granule_metadata", "plots", "spectra", "traits", "wavelengths"]}
    # DynamoDB gets the per-file summary and the report's location
    assert item["qaqc_report_s3_key"]["S"] == "ingestion/chess-1/qaqc_report.json"
    assert item["qaqc_report"]["M"]["spectra"]["M"]["passed"]["BOOL"] is True
    assert item["qaqc_report"]["M"]["spectra"]["M"]["row_count"]["N"] == "5"
    assert item["run_count"]["N"] == "1"


def test_staged_rows_are_exactly_the_bundle():
    run_qaqc("chess-1", bundle())
    plot_id = dict(staged("SELECT plot_name, plot_id FROM {s}.plot WHERE batch_id = 'chess-1'"))
    assert set(plot_id) == {"P1", "P2"}
    assert all(i > 100 for i in plot_id.values())            # from the production sequence, after fixtures' 100

    assert staged("SELECT campaign_name, primary_funding_source, data_repository::text, taxa_system "
                  "FROM {s}.campaign WHERE batch_id = 'chess-1'") == [(CAMPAIGN, "NASA", "ORNL DAAC", "USDA PLANTS")]
    assert staged("SELECT sensor_name::text, sensor_date::text, wavelength_center, fwhm FROM {s}.sensor_campaign WHERE batch_id = 'chess-1'") \
        == [("AVIRIS-3", "2024-01-01", [500.0, 600.0, 700.0], [7.5, 7.5, 7.5])]
    assert staged("SELECT granule_id, acquisition_date::text, acquisition_start_time::text, gsd, raster_epsg, "
                  "cloud_type::text, flightline_id FROM {s}.granule WHERE batch_id = 'chess-1'") \
        == [("H1", "2024-06-01", "17:00:00", 1.0, 32613, "clear sky", "FL1")]
    assert sorted(staged("SELECT plot_name, site_id, plot_method::text FROM {s}.plot WHERE batch_id = 'chess-1'")) \
        == [("P1", "C1", "individual"), ("P2", "C2", "individual")]
    # each plot's shape is its own polygon, linked to H1
    assert sorted(staged("""SELECT p.plot_name, pri.granule_id, round(ST_XMin(ps.geom)::numeric, 4)::float8
                            FROM {s}.plot p JOIN {s}.plot_raster_intersect pri USING (plot_id)
                            JOIN {s}.plot_shape ps USING (plot_shape_id)
                            WHERE p.batch_id = 'chess-1'""")) \
        == [("P1", "H1", pytest.approx(-106.95)), ("P2", "H1", pytest.approx(-106.949))]
    assert sorted(staged("""SELECT p.plot_name, lt.sample_name, lt.trait::text, lt.value, lt.method::text,
                                   lt.collection_date::text
                            FROM {s}.leaf_traits lt JOIN {s}.plot p USING (plot_id)
                            WHERE lt.batch_id = 'chess-1'""")) == [
        ("P1", "s1", "lma", 95.0, "weight based", "2024-06-02"),
        ("P1", "s1", "nitrogen", 2.5, "chemical analysis", "2024-06-02"),
        ("P2", "s2", "carbon", 47.0, "chemical analysis", "2024-06-03")]


def test_each_pixel_and_spectrum_is_staged_on_its_own_plot():
    run_qaqc("chess-1", bundle())
    got = staged("""SELECT p.plot_name, px.glt_row, px.glt_column, px.lon, px.lat, px.granule_id, es.radiance
                    FROM {s}.pixel px JOIN {s}.plot p USING (plot_id)
                    JOIN {s}.extracted_spectra es USING (pixel_id)
                    WHERE px.batch_id = 'chess-1'""")
    expected = []
    for plot, pix in PIXELS.items():
        for i, (r, c) in enumerate(pix):
            expected.append((plot, r, c, *pixel_lonlat(plot, i), "H1", band_values(r, c)))
    assert len(got) == len(expected) == 5
    for g, e in zip(sorted(got), sorted(expected)):
        assert g[:3] == e[:3] and g[5] == "H1"
        assert g[3] == pytest.approx(e[3], abs=1e-5) and g[4] == pytest.approx(e[4], abs=1e-5)   # float4 columns
        assert g[6] == pytest.approx(e[6], rel=1e-6)


def test_promoted_data_reaches_the_production_views():
    status, report, _ = run_qaqc("chess-1", bundle())
    assert status == "QAQC_PASS"
    resp = promotion.lambda_handler({**SUPERADMIN, "pathParameters": {"batch_id": "chess-1"}}, None)
    assert resp["statusCode"] == 200, resp["body"]

    v = "vswir_plants"
    assert sorted(fresh_db.rows(f"SELECT plot_name, granule_ids FROM {v}.plot_shape_view WHERE campaign_name = %s",
                                (CAMPAIGN,))) == [("P1", ["H1"]), ("P2", ["H1"])]
    assert sorted(fresh_db.rows(f"SELECT plot_name, trait::text, value FROM {v}.trait_view WHERE campaign_name = %s",
                                (CAMPAIGN,))) == [("P1", "lma", 95.0), ("P1", "nitrogen", 2.5), ("P2", "carbon", 47.0)]
    rows = fresh_db.rows(f"""SELECT plot_name, pixel_id, radiance FROM {v}.extracted_spectra_view
                             WHERE campaign_name = %s ORDER BY 1, 2""", (CAMPAIGN,))
    assert [r[0] for r in rows] == ["P1", "P1", "P1", "P2", "P2"]
    for plot, pix in PIXELS.items():
        got = sorted(r[2] for r in rows if r[0] == plot)
        want = sorted(band_values(r, c) for r, c in pix)
        assert len(got) == len(want)
        for g, w in zip(got, want):
            assert g == pytest.approx(w, rel=1e-6)
    assert fresh_db.rows(f"SELECT wavelength_center FROM {v}.extracted_metadata_view WHERE campaign_name = %s",
                         (CAMPAIGN,)) == [([500.0, 600.0, 700.0],)]
    # staging emptied, job promoted
    assert staged("SELECT count(*) FROM {s}.pixel WHERE batch_id = 'chess-1'") == [(0,)]
    item = boto3.client("dynamodb", region_name="us-west-2").get_item(
        TableName=TABLE, Key={"job_id": {"S": "chess-1"}})["Item"]
    assert item["status"]["S"] == "PROMOTED"


def test_rerunning_qaqc_restages_without_duplicates():
    run_qaqc("chess-1", bundle())
    run_qaqc("chess-1", bundle())
    assert staged("SELECT count(*) FROM {s}.pixel WHERE batch_id = 'chess-1'") == [(5,)]
    assert staged("SELECT count(*) FROM {s}.leaf_traits WHERE batch_id = 'chess-1'") == [(3,)]
    assert staged("SELECT count(*) FROM {s}.plot WHERE batch_id = 'chess-1'") == [(2,)]
