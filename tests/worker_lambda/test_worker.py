"""
The spectra worker: SQS job -> query -> CSV in S3 -> job marked complete.

Fixture spectra encode their pixel: band values are pixel_id + 0.5, + 1.5, + 2.5
(tests/db/fixtures.sql), with wavelengths 450/550/650 and fwhm 5.
"""
import pytest

from conftest import main
from worker_env import job, open_uploads, read_csv, s3_keys, sqs_event

SQL = ("SELECT pixel_id, plot_id, granule_id, radiance FROM vswir_plants.extracted_spectra_view "
       "WHERE pixel_id = ANY(%s) ORDER BY pixel_id")
META = {"campaign_name": "SHIFT", "sensor_name": "AVIRIS-NG", "sensor_date": "2022-01-01",
        "wavelength_center": [450, 550, 650], "fwhm": [5, 5, 5], "spectral_column": "radiance"}


def run(*bodies):
    main.lambda_handler(sqs_event(*bodies), None)


def spectra_job(job_id, pixels, meta=META, sql=SQL):
    return {"job_id": job_id, "sql_query": sql, "params": [pixels], "spectral_metadata": meta}


# --- the CSV --------------------------------------------------------------------

def test_spectral_csv_is_exact():
    run(spectra_job("j1", [201, 301, 111]))
    key = "exports/SHIFT_AVIRIS-NG_2022-01-01_radiance_j1.csv"
    assert s3_keys() == [key]
    assert read_csv(key) == [
        ["pixel_id", "plot_id", "granule_id", "450.0000|5.0000", "550.0000|5.0000", "650.0000|5.0000"],
        ["111", "1", "G2", "111.5", "112.5", "113.5"],
        ["201", "2", "G1", "201.5", "202.5", "203.5"],
        ["301", "3", "G1", "301.5", "302.5", "303.5"],
    ]


def test_every_band_lines_up_with_its_wavelength():
    run(spectra_job("j2", [101, 102, 111, 201, 301, 302, 303, 401]))
    rows = read_csv(s3_keys()[0])
    header = rows[0]
    for r in rows[1:]:
        pid = int(r[0])
        assert [float(r[header.index(f"{w}.0000|5.0000")]) for w in (450, 550, 650)] == [pid + .5, pid + 1.5, pid + 2.5]


def test_job_marked_complete_with_download_link():
    run(spectra_job("j3", [201]))
    j = job("j3")
    assert j["status"] == "complete"
    assert j["rows_processed"] == "1"
    assert "SHIFT_AVIRIS-NG_2022-01-01_radiance_j3.csv" in j["presigned_url"]
    assert int(j["expire_at"]) > 0


def test_small_chunks_are_combined_into_valid_parts(monkeypatch):
    """S3 refuses parts under 5 MiB (except the last). Many small chunks must
    still produce a valid upload: one header, every row once, in order."""
    from app import s3_upload
    monkeypatch.setattr(s3_upload, "CHUNK_SIZE", 3)
    run(spectra_job("j4", [101, 102, 111, 201, 301, 302, 303, 401]))
    rows = read_csv(s3_keys()[0])
    assert [int(r[0]) for r in rows[1:]] == [101, 102, 111, 201, 301, 302, 303, 401]
    assert job("j4")["status"] == "complete"


def test_streamed_in_several_parts_without_losing_or_repeating_rows(monkeypatch):
    """With parts forced small (and S3's minimum lowered to match), the file is
    sent in several parts: one header, every row once, in order."""
    import moto.s3.models
    from app import s3_upload
    monkeypatch.setattr(s3_upload, "CHUNK_SIZE", 3)
    monkeypatch.setattr(s3_upload, "MIN_PART_BYTES", 50)
    monkeypatch.setattr(moto.s3.models, "S3_UPLOAD_PART_MIN_SIZE", 50)
    sent = []
    real = s3_upload.s3.upload_part
    monkeypatch.setattr(s3_upload.s3, "upload_part", lambda **k: sent.append(k["PartNumber"]) or real(**k))
    run(spectra_job("j4", [101, 102, 111, 201, 301, 302, 303, 401]))
    assert len(sent) >= 2
    rows = read_csv(s3_keys()[0])
    assert rows[0][0] == "pixel_id" and sum(r[0] == "pixel_id" for r in rows) == 1
    assert [int(r[0]) for r in rows[1:]] == [101, 102, 111, 201, 301, 302, 303, 401]
    assert job("j4")["rows_processed"] == "8"


def test_reflectance_key_and_no_sensor_date():
    meta = {**META, "spectral_column": "radiance", "sensor_date": None}
    run(spectra_job("j5", [201], meta=meta))
    assert s3_keys() == ["exports/SHIFT_AVIRIS-NG_radiance_j5.csv"]


def test_plain_csv_without_metadata():
    run({"job_id": "j6", "sql_query": "SELECT pixel_id, plot_id FROM vswir_plants.pixel WHERE plot_id = %s ORDER BY 1",
         "params": [3]})
    assert read_csv("exports/j6.csv") == [["pixel_id", "plot_id"], ["301", "3"], ["302", "3"], ["303", "3"]]
    assert job("j6")["status"] == "complete"


def test_debug_flag():
    run({**spectra_job("j7", [201]), "debug": True})
    assert job("j7")["status"] == "complete"


# --- failures: the job is marked failed and no partial file is left ------------------

def test_band_count_mismatch_fails_instead_of_mislabelling():
    """Spectra from a different calibration than the wavelengths must not be labelled with them."""
    meta = {**META, "wavelength_center": [450, 550], "fwhm": [5, 5]}
    run(spectra_job("f1", [201], meta=meta))
    assert job("f1")["status"] == "failed"
    assert s3_keys() == [] and open_uploads() == []


def test_wavelength_fwhm_mismatch_fails():
    run(spectra_job("f2", [201], meta={**META, "fwhm": [5, 5]}))
    assert job("f2")["status"] == "failed" and s3_keys() == []


def test_no_rows_fails():
    run(spectra_job("f3", [999999]))
    assert job("f3")["status"] == "failed"
    assert s3_keys() == [] and open_uploads() == []


def test_sql_error_fails():
    run(spectra_job("f4", [201], sql="SELECT nope FROM vswir_plants.pixel WHERE pixel_id = ANY(%s)"))
    assert job("f4")["status"] == "failed" and open_uploads() == []


def test_api_login_cannot_read_base_tables():
    """The worker runs as the API login: base tables (not views) are refused."""
    run(spectra_job("f5", [201], sql="SELECT * FROM vswir_plants.plot_raster_intersect WHERE plot_id = ANY(%s)"))
    assert job("f5")["status"] == "failed"


def test_bad_message_is_skipped_and_the_next_job_still_runs():
    run("{not json", {"sql_query": "SELECT 1"}, spectra_job("ok1", [201]))
    assert job("ok1")["status"] == "complete"


def test_abort_failure_still_marks_job_failed(monkeypatch):
    from app import s3_upload

    def boom(**k):
        raise RuntimeError("abort failed")
    monkeypatch.setattr(s3_upload.s3, "abort_multipart_upload", boom)
    run(spectra_job("f6", [999999]))
    assert job("f6")["status"] == "failed"


def test_multiple_jobs_in_one_event_are_independent():
    run(spectra_job("m1", [201]), spectra_job("m2", [999999]), spectra_job("m3", [301]))
    assert [job(j)["status"] for j in ("m1", "m2", "m3")] == ["complete", "failed", "complete"]


def test_empty_event():
    main.lambda_handler({}, None)
