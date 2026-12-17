"""
Partial bundles that build on production data (fixture campaign SHIFT, plot A
= plot_id 1, granules G1/G2, calibration AVIRIS-NG 2022-01-01 with 3 bands),
plus parse failures and crashes. The checks: existing rows are reused (not
staged twice), new rows point at the right production parents, and anything
inconsistent with production fails.
"""
import json

import fresh_db
from bundle import tables, to_files
from conftest import messages, run_qaqc

SHIFT_TRAIT = {
    "plot_name": "A", "campaign_name": "SHIFT", "collection_date": "2022-03-02", "plot_veg_type": "shrub",
    "subplot_cover_method": "N/A", "floristic_survey": "false", "sample_name": "a1", "taxa": "Alnus incana",
    "veg_or_cover_type": "broadleaf", "phenophase": "leaves fully expanded", "sample_fc_class": "pv",
    "sample_fc_percent": 80, "plant_status": "flowering", "canopy_position": "full sun",
    "trait": "carbon", "value": 48, "method": "chemical analysis", "handling": "oven dried",
    "units": "concentration in percent dry mass", "error": "", "error_type": "",
}


def staged(sql, params=None):
    return fresh_db.rows(sql.replace("{s}", "vswir_plants_staging"), params)


def only(**files):
    return to_files({k: v for k, v in files.items()})


def test_new_trait_on_an_existing_sample():
    status, report, _ = run_qaqc("t", only(traits=[SHIFT_TRAIT]))
    assert status == "QAQC_PASS", messages(report)
    # plot event and sample are production's (identical) -> reused, not staged
    assert any("plot event(s) already in production" in m for m in messages(report, "warnings"))
    assert staged("SELECT count(*) FROM {s}.sample WHERE batch_id = 't'") == [(0,)]
    assert staged("SELECT count(*) FROM {s}.insitu_plot_event WHERE batch_id = 't'") == [(0,)]
    # the new trait points at production plot A (plot_id 1) and sample a1
    assert staged("SELECT plot_id, sample_name, trait::text, value FROM {s}.leaf_traits WHERE batch_id = 't'") \
        == [(1, "a1", "carbon", 48.0)]
    # and the staging trait_view shows it with production's sample details
    assert staged("SELECT plot_name, taxa::text, trait::text FROM {s}.trait_view WHERE trait = 'carbon' AND plot_id = 1") \
        == [("A", "Alnus incana", "carbon")]


def test_identical_trait_is_reused_not_duplicated():
    t = {**SHIFT_TRAIT, "trait": "nitrogen", "value": 2.1}
    status, report, _ = run_qaqc("t", only(traits=[t]))
    assert status == "QAQC_PASS"
    assert any("leaf trait(s) already in production with identical values" in m for m in messages(report, "warnings"))
    assert staged("SELECT count(*) FROM {s}.leaf_traits WHERE batch_id = 't'") == [(0,)]


def test_changed_production_trait_value_fails():
    t = {**SHIFT_TRAIT, "trait": "nitrogen", "value": 2.5}
    status, report, _ = run_qaqc("t", only(traits=[t]))
    assert status == "QAQC_FAIL"
    assert any("leaf trait" in m and "already exists in production with different values" in m
               for m in messages(report))


def test_new_sample_and_date_on_an_existing_plot():
    t = {**SHIFT_TRAIT, "collection_date": "2023-05-05", "sample_name": "a9"}
    status, report, _ = run_qaqc("t", only(traits=[t]))
    assert status == "QAQC_PASS", messages(report)
    assert staged("SELECT plot_id, collection_date::text FROM {s}.insitu_plot_event WHERE batch_id = 't'") == [(1, "2023-05-05")]
    assert staged("SELECT plot_id, sample_name FROM {s}.sample WHERE batch_id = 't'") == [(1, "a9")]


def test_sample_only_row_stages_the_sample_without_traits():
    t = {**SHIFT_TRAIT, "collection_date": "2023-05-05", "sample_name": "a9",
         "trait": "", "value": "", "method": "", "handling": "", "units": ""}
    status, report, _ = run_qaqc("t", only(traits=[t]))
    assert status == "QAQC_PASS", messages(report)
    assert staged("SELECT sample_name FROM {s}.sample WHERE batch_id = 't'") == [("a9",)]
    assert staged("SELECT count(*) FROM {s}.leaf_traits WHERE batch_id = 't'") == [(0,)]
    assert any("has no trait measurements" in m for m in messages(report, "warnings"))


def test_traits_without_error_columns():
    t = {k: v for k, v in SHIFT_TRAIT.items() if k not in ("error", "error_type")}
    status, report, _ = run_qaqc("t", only(traits=[t]))
    assert status == "QAQC_PASS", messages(report)


def test_new_granule_for_an_existing_plot():
    """A new flight over plot A: granule, A's shape on it and its pixels; the plot itself is reused."""
    t = tables()
    g = {**t["granule_metadata"][0], "granule_id": "G9", "campaign_name": "SHIFT", "sensor_name": "AVIRIS-NG",
         "sensor_date": "2022-01-01", "acquisition_date": "2022-09-01", "raster_epsg": 32611}
    feat = t["plots"]["features"][0]
    ring = [[-119.7000, 34.5000], [-119.6998, 34.5000], [-119.6998, 34.5002], [-119.7000, 34.5002], [-119.7000, 34.5000]]
    feat["geometry"]["coordinates"] = [ring]
    feat["properties"].update(campaign_name="SHIFT", plot_name="A", site_id="S1", granule_id="G9", plot_method="individual")
    px = {**t["spectra"][0], "campaign_name": "SHIFT", "plot_name": "A", "sensor_name": "AVIRIS-NG", "granule_id": "G9",
          "lon": -119.69995, "lat": 34.50005, "glt_row": 7, "glt_column": 8}
    status, report, _ = run_qaqc("g", to_files({"granule_metadata": [g], "plots": {"type": "FeatureCollection",
                                                                                   "features": [feat]}, "spectra": [px]}))
    assert status == "QAQC_PASS", messages(report)
    assert staged("SELECT count(*) FROM {s}.plot WHERE batch_id = 'g'") == [(0,)]             # plot A reused
    assert staged("SELECT plot_id, granule_id FROM {s}.plot_raster_intersect WHERE batch_id = 'g'") == [(1, "G9")]
    assert staged("SELECT plot_id, granule_id, glt_row FROM {s}.pixel WHERE batch_id = 'g'") == [(1, "G9", 7)]


def test_spectra_band_count_checked_against_production_calibration():
    t = tables()
    g = {**t["granule_metadata"][0], "granule_id": "G9", "campaign_name": "SHIFT", "sensor_name": "AVIRIS-NG",
         "sensor_date": "2022-01-01"}
    feat = t["plots"]["features"][0]
    feat["properties"].update(campaign_name="SHIFT", plot_name="A", site_id="S1", granule_id="G9", plot_method="individual")
    px = {**t["spectra"][0], "campaign_name": "SHIFT", "plot_name": "A", "sensor_name": "AVIRIS-NG", "granule_id": "G9",
          "3": 1.0}                                                                        # 4 bands, production has 3
    status, report, _ = run_qaqc("g", to_files({"granule_metadata": [g], "plots": {"type": "FeatureCollection",
                                                                                   "features": [feat]}, "spectra": [px]}))
    assert status == "QAQC_FAIL"
    assert any("band column count (4) does not match wavelength count (3)" in m for m in messages(report))


def test_wavelengths_for_an_existing_calibration():
    same = [{"campaign_name": "SHIFT", "sensor_name": "AVIRIS-NG", "sensor_date": "2022-01-01",
             "band": b, "wavelength": w, "fwhm": 5} for b, w in enumerate((450, 550, 650))]
    status, report, _ = run_qaqc("w", only(wavelengths=same))
    assert status == "QAQC_PASS", messages(report)
    changed = [dict(r, wavelength=r["wavelength"] + 1) for r in same]
    status, report, _ = run_qaqc("w2", only(wavelengths=changed))
    assert status == "QAQC_FAIL"
    assert any("already exists in production with different wavelength values" in m for m in messages(report))


def test_doi_only_bundle_for_an_existing_campaign():
    d = {"campaign_name": "SHIFT", "doi": "10.1000/new", "role": "trait_data", "trait": "nitrogen",
         "trait_method": "chemical analysis", "citation_text": "", "sensor_name": "", "plot_method": "", "site_ids": ""}
    status, report, _ = run_qaqc("d", only(doi=[d, {**d, "doi": "10.1000/new2", "role": "plot_shapes", "trait": "",
                                                    "trait_method": "", "site_ids": "S2; S1"},
                                                {**d, "doi": "10.1000/new3", "role": "radiance_dataset", "trait": "",
                                                 "trait_method": "", "sensor_name": "AVIRIS-NG"},
                                                {**d, "doi": "10.1000/new4", "role": "plot_method", "trait": "",
                                                 "trait_method": "", "plot_method": "plot"}]))
    assert status == "QAQC_PASS", messages(report)
    assert sorted(staged("SELECT doi, site_ids FROM {s}.doi WHERE batch_id = 'd'")) == [
        ("10.1000/new", None), ("10.1000/new2", ["S1", "S2"]), ("10.1000/new3", None), ("10.1000/new4", None)]


# --- unreadable bundles and crashes -------------------------------------------------------------

def test_no_files_at_all():
    status, report, _ = run_qaqc("e", {})
    assert status == "QAQC_FAIL"
    assert messages(report) == ["No bundle files were provided"]


def test_unparseable_geojson():
    status, report, item = run_qaqc("e", {"plots": b"{not geojson"})
    assert status == "QAQC_FAIL"
    assert messages(report)[0].startswith("Failed to parse plots")
    assert item["qaqc_report"]["M"]["_parse_error"]["M"]["error_msg"]["S"].startswith("Failed to parse plots")


def test_unexpected_crash_is_reported_not_left_running(monkeypatch):
    from app import main

    def boom(*a):
        raise RuntimeError("database unreachable")
    monkeypatch.setattr(main, "get_connection", boom)
    status, report, _ = run_qaqc("e", only(doi=tables()["doi"]))
    assert status == "QAQC_FAIL"
    assert messages(report) == ["database unreachable"]


def test_staging_failure_rolls_back_everything(monkeypatch):
    """If loading fails part-way, no partial batch is left in staging."""
    from app import staging

    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(staging, "_load_spectra", boom)
    from bundle import bundle
    status, report, _ = run_qaqc("e", bundle())
    assert status == "QAQC_FAIL" and messages(report) == ["disk full"]
    for t in ("campaign", "granule", "plot", "pixel", "leaf_traits"):
        assert staged(f"SELECT count(*) FROM {{s}}.{t} WHERE batch_id = 'e'") == [(0,)], t
