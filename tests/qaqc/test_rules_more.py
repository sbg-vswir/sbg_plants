"""
More QAQC rules: missing columns per file, partial/minimal files, plot feature
problems, pixels already in production, and rows that disagree with each other.
"""
import pytest

import fresh_db
from bundle import CAMPAIGN, bundle
from conftest import messages, run_qaqc
from test_rules import add_row, both, doi_row, drop_col, omit, run, setv, staged_count


@pytest.mark.parametrize("slot,col", [("campaign_metadata", "elevation_source"), ("wavelengths", "fwhm"),
                                      ("traits", "taxa"), ("doi", "role"), ("spectra", "lon")])
def test_missing_required_column_fails_cleanly(slot, col):
    status, report = run(drop_col(slot, col))
    assert status == "QAQC_FAIL"
    assert any(f"missing required columns: {col}" in m for m in messages(report))


def test_new_calibration_with_no_wavelengths_file():
    status, report = run(omit("wavelengths"))
    assert status == "QAQC_FAIL"
    assert any("is new but has no bands in wavelengths.csv" in m for m in messages(report))


def test_optional_columns_may_be_left_out():
    """doi.csv without citation_text/scopes, traits.csv with sample columns only."""
    sample_cols = ("trait", "value", "method", "handling", "units", "error", "error_type")

    def change(t):
        for r in t["doi"]:
            for c in ("citation_text", "sensor_name", "plot_method", "trait", "trait_method", "site_ids"):
                r.pop(c, None)
        for r in t["traits"]:
            for c in sample_cols:
                r.pop(c, None)
        del t["traits"][1]                                   # s1 is now declared once
    status, report = run(change)
    assert status == "QAQC_PASS", messages(report)
    assert fresh_db.rows("SELECT count(*) FROM vswir_plants_staging.sample WHERE batch_id = 'b'") == [(2,)]
    assert fresh_db.rows("SELECT count(*) FROM vswir_plants_staging.leaf_traits WHERE batch_id = 'b'") == [(0,)]


@pytest.mark.parametrize("val,expected", [("TRUE", True), ("yes", True), ("1", True), ("No", False), ("0.0", False)])
def test_floristic_survey_spellings(val, expected):
    status, report = run(both(*[setv("traits", i, floristic_survey=val) for i in range(3)]))
    assert status == "QAQC_PASS", messages(report)
    assert fresh_db.rows("SELECT DISTINCT floristic_survey FROM vswir_plants_staging.insitu_plot_event "
                         "WHERE batch_id = 'b'") == [(expected,)]


def test_non_numeric_trait_value():
    status, report = run(setv("traits", 0, value="high"))
    assert status == "QAQC_FAIL"
    assert any("'high' in column 'value' cannot be cast" in m for m in messages(report))


# --- plots ------------------------------------------------------------------------------------------

def test_empty_plots_file():
    status, report = run(lambda t: t["plots"].update(features=[]))
    assert status == "QAQC_FAIL"
    assert "plots file has no features" in messages(report)


def test_feature_without_geometry():
    status, report = run(lambda t: t["plots"]["features"][0].update(geometry=None))
    assert status == "QAQC_FAIL"
    assert any("geometry is missing or empty" in m for m in messages(report))


@pytest.mark.parametrize("blank", ["", None, "drop"])
def test_feature_missing_plot_name(blank):
    def change(t):
        props = t["plots"]["features"][0]["properties"]
        if blank == "drop":
            props.pop("plot_name")
        else:
            props["plot_name"] = blank
    status, report = run(change)
    assert status == "QAQC_FAIL"
    assert any("missing required properties: plot_name" in m for m in messages(report))
    assert any("1/2 plot feature skipped from FK matching" in m for m in messages(report, "warnings"))


def test_optional_plot_method_missing_on_one_feature():
    status, report = run(lambda t: t["plots"]["features"][1]["properties"].pop("plot_method"))
    assert status == "QAQC_PASS", messages(report)
    assert fresh_db.rows("SELECT plot_name, plot_method::text FROM vswir_plants_staging.plot "
                         "WHERE batch_id = 'b' ORDER BY 1") == [("P1", "individual"), ("P2", None)]


# --- spectra ----------------------------------------------------------------------------------------

def test_pixel_already_in_production():
    """Production pixel 101 is plot A on G1 at glt (10, 20)."""
    px = {"campaign_name": "SHIFT", "plot_name": "A", "sensor_name": "AVIRIS-NG", "granule_id": "G1",
          "glt_row": 10, "glt_column": 20, "lon": -119.69995, "lat": 34.50005}
    status, report = run(add_row("spectra", 0, **px))
    assert status == "QAQC_FAIL"
    assert any("pixel already exists in database" in m for m in messages(report))


def test_far_pixel_reported_even_without_gsd():
    status, report = run(both(setv("granule_metadata", 0, gsd=""), setv("spectra", 0, lon=-106.96, lat=38.95005)))
    assert status == "QAQC_FAIL"                            # gsd is required
    assert any("footprint outside plot shape" in m or "outside plot shape" in m for m in messages(report, "warnings"))


# --- doi site coverage ---------------------------------------------------------------------------------

def test_site_coverage_not_needed_when_no_site_ids():
    status, report = run(doi_row(role="plot_shapes"))
    assert status == "QAQC_PASS" and not any("sites with no" in m for m in messages(report, "warnings"))


def test_blank_site_ids_row_covers_every_site():
    status, report = run(both(doi_row(role="plot_shapes", site_ids="C1"), doi_row(role="plot_shapes", doi="10.1000/all")))
    assert status == "QAQC_PASS" and not any("sites with no" in m for m in messages(report, "warnings"))


def test_trait_doi_without_method():
    status, report = run(doi_row(role="trait_data", trait="nitrogen", doi="10.1000/n"))
    assert status == "QAQC_PASS", messages(report)


# --- rows that disagree with each other ----------------------------------------------------------------
# traits.csv repeats the plot event and the sample on every trait row. Rows 2 and 3 are
# sample s1 (P1, 2024-06-02). If they disagree, which value is right is unknowable;
# staging must not keep one and silently drop the other.

DISAGREE = pytest.mark.xfail(strict=True, reason="known gap: traits rows for one sample/plot event can disagree; staging keeps the first silently")


@DISAGREE
@pytest.mark.parametrize("col,val", [("taxa", "Salix glauca"), ("sample_fc_percent", 10), ("phenophase", "most leaves senesced")])
def test_sample_rows_must_agree(col, val):
    status, report = run(setv("traits", 1, **{col: val}))
    assert status == "QAQC_FAIL", "staged: " + str(fresh_db.rows(
        f"SELECT {col}::text FROM vswir_plants_staging.sample WHERE batch_id = 'b' AND sample_name = 's1'"))


@DISAGREE
def test_plot_event_rows_must_agree():
    status, report = run(setv("traits", 1, plot_veg_type="tree"))
    assert status == "QAQC_FAIL"


def test_existing_calibration_with_unreadable_values():
    """Values that can't be read are reported once (type check), not compared or crashed on."""
    rows = [{"campaign_name": "SHIFT", "sensor_name": "AVIRIS-NG", "sensor_date": "2022-01-01",
             "band": b, "wavelength": w, "fwhm": 5} for b, w in enumerate((450, "x", 650))]
    status, report, _ = run_qaqc("w", {"wavelengths": bundle_files_wavelengths(rows)})
    assert status == "QAQC_FAIL"
    assert [m for m in messages(report) if "wavelength" in m] == ["'x' in column 'wavelength' cannot be cast to <class 'float'>"]


def bundle_files_wavelengths(rows):
    from bundle import to_files
    return to_files({"wavelengths": rows})["wavelengths"]


def test_trait_method_doi_matching_the_bundle():
    status, report = run(doi_row(role="trait_method", trait="nitrogen", trait_method="chemical analysis", doi="10.1000/m"))
    assert status == "QAQC_PASS", messages(report)


def test_two_new_traits_on_one_production_sample():
    from test_partial import SHIFT_TRAIT
    from bundle import to_files
    lma = {**SHIFT_TRAIT, "trait": "lma", "value": 80, "method": "weight based", "units": "grams dry mass per g m2"}
    # production has lma 80 handled 'fresh': the same handling is reused, a different handling is a new measurement
    rows = [SHIFT_TRAIT, {**lma, "handling": "fresh"}, {**lma, "handling": "oven dried", "value": 78}]
    status, report, _ = run_qaqc("t", to_files({"traits": rows}))
    assert status == "QAQC_PASS", messages(report)
    assert any("1 sample(s) already in production with identical values" in m for m in messages(report, "warnings"))
    assert sorted(fresh_db.rows("SELECT trait::text, handling::text, value FROM vswir_plants_staging.leaf_traits "
                                "WHERE batch_id = 't'")) == [("carbon", "oven dried", 48.0), ("lma", "oven dried", 78.0)]


def test_blank_shade_mask_is_stored_as_unknown():
    status, report = run(setv("spectra", 0, shade_mask=""))
    assert status == "QAQC_PASS", messages(report)
    assert fresh_db.rows("SELECT shade_mask FROM vswir_plants_staging.pixel WHERE batch_id = 'b' AND glt_row = 100 "
                         "AND glt_column = 200") == [(None,)]


def test_self_touching_plot_is_stored_valid():
    """An invalid ring that repairs to one polygon passes QAQC; production needs the valid shape."""
    x0, y0, u = -106.95, 38.95, 0.00005
    ring = [(0, 0), (4, 0), (4, 4), (2, 4), (2, 2), (3, 2), (2, 4), (0, 4), (0, 0)]
    coords = [[[x0 + a * u, y0 + b * u] for a, b in ring]]
    status, report = run(lambda t: t["plots"]["features"][0].update(geometry={"type": "Polygon", "coordinates": coords}))
    assert status == "QAQC_PASS", messages(report)
    assert fresh_db.rows("SELECT bool_and(ST_IsValid(geom)) FROM vswir_plants_staging.plot_shape WHERE batch_id = 'b'") \
        == [(True,)]


def test_band_column_rule_matches_staging():
    """A stray '-1' column is not a band: warned about, never stored as part of the spectrum."""
    def change(t):
        for r in t["spectra"]:
            r["-1"] = 999
    status, report = run(change)
    assert status == "QAQC_PASS", messages(report)
    assert any("will not be ingested: -1" in m for m in messages(report, "warnings"))
    rad = fresh_db.rows("SELECT p.glt_row, p.glt_column, s.radiance FROM vswir_plants_staging.extracted_spectra s "
                        "JOIN vswir_plants_staging.pixel p USING (pixel_id) WHERE s.batch_id = 'b' ORDER BY 1, 2")
    for r, c, values in rad:
        assert values == pytest.approx([r * 1000 + c + b / 10 for b in range(3)])


@pytest.mark.xfail(strict=True, reason="known gap: a file with a header and no rows passes QAQC silently")
def test_empty_traits_file():
    status, report, _ = run_qaqc("t", {"traits": b"plot_name,campaign_name,collection_date,plot_veg_type,"
                                                 b"subplot_cover_method,floristic_survey,sample_name,taxa,"
                                                 b"veg_or_cover_type,phenophase,sample_fc_class,sample_fc_percent,"
                                                 b"plant_status,canopy_position\n"})
    assert any("no rows" in m for m in messages(report) + messages(report, "warnings"))


def test_each_run_is_counted():
    from conftest import main
    run_qaqc("r", bundle())
    main.lambda_handler({"batch_id": "r"}, None)                 # rerun without resetting the record
    import boto3, os
    item = boto3.client("dynamodb", region_name="us-west-2").get_item(
        TableName=os.environ["JOB_TABLE"], Key={"job_id": {"S": "r"}})["Item"]
    assert item["run_count"]["N"] == "2" and item["status"]["S"] == "QAQC_PASS"
    assert item["qaqc_report_s3_key"]["S"] == "ingestion/r/qaqc_report.json"


def test_enums_load_with_their_own_connection():
    from app import db
    enums = db.load_enums()
    assert "Salix glauca" in enums["TAXA"]


# --- staging's own guards: loading must stop rather than attach rows to the wrong plot/pixel ----------

def test_staging_refuses_rows_for_unknown_plots():
    import pandas as pd
    from app import staging
    df = pd.DataFrame([{"campaign_name": "X", "plot_name": "nope"}])
    with pytest.raises(RuntimeError, match=r"1 plot\(s\) not found in this batch or production: \(X, nope\)"):
        staging._plot_ids(df, {}, "traits.csv")


def test_staging_refuses_spectra_without_a_staged_pixel():
    import pandas as pd
    from app import staging
    df = pd.DataFrame([{"campaign_name": "X", "plot_name": "P", "granule_id": "G", "glt_row": "1", "glt_column": "2", "0": "1.5"}])
    with pytest.raises(RuntimeError, match="no staged pixel"):
        staging._load_spectra(None, df, {("X", "P"): 7}, {}, "b")
