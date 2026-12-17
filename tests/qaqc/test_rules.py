"""
Every QAQC rule, one mistake at a time: each case changes one thing in the
valid bundle (tests/qaqc/bundle.py) and checks that QAQC reports it with the
expected message, as an error (QAQC_FAIL, nothing staged) or a warning (still
QAQC_PASS).
"""
import pytest

import fresh_db
from bundle import CAMPAIGN, GRANULE, SENSOR, SENSOR_DATE, bundle
from conftest import messages, run_qaqc


# --- small helpers to edit the bundle tables ---------------------------------------------

def setv(slot, i, **kw):
    def f(t):
        rows = t[slot]["features"][i]["properties"] if slot == "plots" else t[slot][i]
        rows.update(kw)
    return f


def drop_col(slot, col):
    def f(t):
        for r in t[slot]:
            r.pop(col, None)
    return f


def add_row(slot, i, **kw):
    def f(t):
        t[slot].append({**t[slot][i], **kw})
    return f


def omit(*slots):
    def f(t):
        for s in slots:
            t[s] = None
    return f


def both(*fs):
    def f(t):
        for g in fs:
            g(t)
    return f


def geom(i, coords, gtype="Polygon"):
    def f(t):
        t["plots"]["features"][i]["geometry"] = {"type": gtype, "coordinates": coords}
    return f


def doi_row(**kw):
    base = {"campaign_name": CAMPAIGN, "doi": "10.1000/x", "role": "campaign_overview", "citation_text": "",
            "sensor_name": "", "plot_method": "", "trait": "", "trait_method": "", "site_ids": ""}

    def f(t):
        t["doi"].append({**base, **kw})
    return f


def run(change):
    status, report, _ = run_qaqc("b", bundle(change))
    return status, report


def staged_count():
    return fresh_db.rows("SELECT count(*) FROM vswir_plants_staging.pixel WHERE batch_id = 'b'")[0][0]


# --- errors: QAQC_FAIL, nothing staged ----------------------------------------------------------

ERRORS = [
    # mechanical, per file
    ("missing column", drop_col("granule_metadata", "gsd"), "missing required columns: gsd"),
    ("blank required", setv("granule_metadata", 0, cloud_type=""), "missing value in column 'cloud_type'"),
    ("bad enum", setv("granule_metadata", 0, cloud_type="sunny"), "'sunny' is not a valid value for 'cloud_type'"),
    ("bad date", setv("granule_metadata", 0, acquisition_date="June 1st-ish"), "cannot be cast to date"),
    ("bad time", setv("granule_metadata", 0, acquisition_start_time="5pm"), "cannot be cast to time"),
    ("bad float", setv("granule_metadata", 0, gsd="one"), "cannot be cast to <class 'float'>"),
    ("non-integer int", setv("granule_metadata", 0, raster_epsg="32613.5"), "cannot be cast to <class 'int'>"),
    ("bad bool", setv("traits", 0, floristic_survey="maybe"), "cannot be cast to <class 'bool'>"),
    ("duplicate pk", add_row("granule_metadata", 0), "duplicate row(s) found on columns: granule_id"),
    # campaign_metadata
    ("campaign cols disagree", add_row("campaign_metadata", 0, sensor_name="AVIRIS-NG", primary_funding_source="NSF"),
     "has different values across rows for: primary_funding_source"),
    ("new calibration without wavelengths", add_row("campaign_metadata", 0, sensor_date="2025-01-01"),
     "is new but has no bands in wavelengths.csv"),
    ("campaign differs from production", both(setv("campaign_metadata", 0, campaign_name="SHIFT"),
                                              setv("wavelengths", 0, campaign_name="SHIFT")),
     "campaign (campaign_name='SHIFT') already exists in production with different values"),
    # wavelengths
    ("wavelength sensor unknown", setv("wavelengths", 0, sensor_name="AVIRIS-5"), "not found in campaign_metadata or database"),
    ("bands not contiguous", setv("wavelengths", 2, band=5), "are not 0-based contiguous integers"),
    ("wavelengths not increasing", setv("wavelengths", 2, wavelength=550), "are not monotonically increasing"),
    ("wavelength in micrometres", setv("wavelengths", 0, wavelength=0.5), "outside the plausible VSWIR range"),
    ("fwhm in micrometres", setv("wavelengths", 0, fwhm=0.0075), "outside the plausible range"),
    # granule_metadata
    ("granule calibration unknown", setv("granule_metadata", 0, sensor_date="2023-01-01"),
     "not found in campaign_metadata or database"),
    ("granule already in production", both(setv("granule_metadata", 0, granule_id="G1"),
                                           *[setv("plots", i, granule_id="G1") for i in (0, 1)]),
     "'G1' already exists in database"),
    # plots
    ("plot geometry not polygon", geom(0, [-106.95, 38.95], "Point"), "geometry must be a Polygon"),
    ("plot outside WGS84", geom(0, [[[500000, 4300000], [500020, 4300000], [500020, 4300020], [500000, 4300000]]]),
     "coordinates outside WGS84 bounds"),
    ("plot zero area", geom(0, [[[-106.95, 38.95], [-106.95, 38.95], [-106.95, 38.95], [-106.95, 38.95]]]),
     "polygon has zero area"),
    ("plot crosses itself", geom(0, [[[-106.95, 38.95], [-106.9498, 38.9502], [-106.9498, 38.95], [-106.95, 38.9502],
                                       [-106.95, 38.95]]]), "polygon is not topologically valid (it crosses itself)"),
    ("plot missing property", setv("plots", 0, polygon_confidence=""), "missing required properties: polygon_confidence"),
    ("plot bad enum", setv("plots", 0, extraction_method="lasso"), "'lasso' is not a valid value for 'extraction_method'"),
    ("plot granule unknown", setv("plots", 0, granule_id="nope"), "granule_id 'nope' not found in bundle or database"),
    ("plot-granule duplicate", lambda t: t["plots"]["features"].append(t["plots"]["features"][0]),
     "duplicate (campaign_name, plot_name, granule_id)"),
    ("plot differs from production", both(setv("plots", 0, campaign_name="SHIFT", plot_name="A", granule_id=GRANULE, site_id="S9")),
     "plot (campaign_name='SHIFT', plot_name='A') already exists in production with different values"),
    ("plot-granule already in production", setv("plots", 0, campaign_name="SHIFT", plot_name="A", site_id="S1",
                                                 plot_method="individual", granule_id="G1"),
     "plot-granule intersection ('SHIFT', 'A', 'G1') already exists in database"),
    # traits
    ("trait plot unknown", setv("traits", 0, plot_name="nope"), "(campaign_name='" + CAMPAIGN + "', plot_name='nope') not found"),
    ("error without error_type", setv("traits", 0, error=0.1), "error_type is required when error is set"),
    ("trait fields partial", setv("traits", 0, method=""), "trait fields must either all be populated or all be blank"),
    ("trait value fill code", setv("traits", 0, value=-9999), "is a no-data fill code"),
    ("trait value negative", setv("traits", 0, value=-1), "value -1 for trait 'nitrogen' is negative"),
    ("trait value infinite", setv("traits", 0, value="inf"), "is not a finite number"),
    ("trait percent over 100", setv("traits", 0, value=120), "is above 100"),
    ("dry mass fraction over 1", setv("traits", 0, trait="dry mass fraction", value=1.5, units="ratio"), "is above 1"),
    ("trait error negative", setv("traits", 0, error=-0.1, error_type="standard error of measurement"), "error -0.1"),
    ("duplicate measurement", add_row("traits", 0), "duplicate trait measurement for sample 's1'"),
    ("sample declared twice", both(setv("traits", 2, trait="", value="", method="", handling="", units=""),
                                   add_row("traits", 2)), "is declared 2 times with no trait data"),
    ("sample differs from production", setv("traits", 0, campaign_name="SHIFT", plot_name="A", collection_date="2022-03-02",
                                            sample_name="a1", taxa="Acomastylis rossii"),
     "sample (campaign_name='SHIFT'"),
    # spectra
    ("spectra bands not contiguous", lambda t: [r.update({"7": r.pop("2")}) for r in t["spectra"]],
     "band column headers are not 0-based contiguous integers"),
    ("spectra band count wrong", lambda t: [r.pop("2") for r in t["spectra"]], "band column count (2) does not match"),
    ("spectra plot unknown", setv("spectra", 0, plot_name="nope"), "not found in plots.geojson or database"),
    ("spectra plot not on granule", setv("spectra", 0, granule_id="G1"), "not found in plot_raster_intersect"),
    ("spectra sensor mismatch", setv("spectra", 0, sensor_name="AVIRIS-NG"), "does not match granule 'H1'"),
    ("duplicate pixel", add_row("spectra", 0), "duplicate pixel within file"),
    ("lon/lat outside WGS84", setv("spectra", 0, lon=500000), "outside WGS84 bounds"),
    ("spectra lon not a number", setv("spectra", 0, lon="west"), "'west' in column 'lon' cannot be cast"),
    ("wavelength not a number", setv("wavelengths", 1, wavelength="green", band="one", fwhm="wide"),
     "'green' in column 'wavelength' cannot be cast"),
    ("spectra bad int", setv("spectra", 0, glt_row="1.5"), "cannot be cast to <class 'int'>"),
    ("spectra missing column", drop_col("spectra", "cosine_i"), "missing required columns: cosine_i"),
    # doi
    ("doi as URL", setv("doi", 0, doi="https://doi.org/10.1000/chess"), "is not a bare DOI"),
    ("doi role requires scope", doi_row(role="trait_method", trait="nitrogen"), "role 'trait_method' requires: trait_method"),
    ("doi role forbids scope", doi_row(role="campaign_overview", sensor_name=SENSOR), "does not allow: sensor_name"),
    ("doi duplicate", doi_row(doi="10.1000/CHESS"), "is listed more than once"),
    ("doi campaign unknown", lambda t: t["doi"].append({**t["doi"][0], "campaign_name": "NEON", "doi": "10.1000/n"}),
     "(campaign_name='NEON') not found in bundle or database"),
    ("doi sensor not in campaign", doi_row(role="radiance_dataset", sensor_name="AVIRIS-NG"), "sensor 'AVIRIS-NG' is not in"),
    ("doi plot_method unused", doi_row(role="plot_method", plot_method="transect"), "no plots in plots.geojson or the database use"),
    ("doi trait not measured", doi_row(role="trait_data", trait="lignin"), "trait 'lignin' is not in traits.csv"),
    ("doi trait method not used", doi_row(role="trait_method", trait="nitrogen", trait_method="field measured"),
     "measured with method 'field measured' is not in"),
    ("doi site unknown", doi_row(role="plot_shapes", site_ids="C9"), "site 'C9' is not in plots.geojson"),
    ("doi differs from production", lambda t: t["doi"].append({**t["doi"][0], "campaign_name": "SHIFT", "doi": "10.1000/overview",
                                                                "citation_text": "changed"}),
     "doi row (campaign_name='SHIFT'"),
]


@pytest.mark.parametrize("name,change,needle", ERRORS, ids=[e[0] for e in ERRORS])
def test_error_fails_the_batch(name, change, needle):
    status, report = run(change)
    assert status == "QAQC_FAIL", f"{name}: expected a failure"
    errs = messages(report)
    assert any(needle in m for m in errs), f"{name}: {needle!r} not in {errs}"
    assert staged_count() == 0


# --- warnings: still QAQC_PASS -----------------------------------------------------------------

WARNINGS = [
    ("extra csv column", setv("granule_metadata", 0, notes="hi"), "unexpected column(s) not in schema"),
    ("extra plot property", setv("plots", 0, notes="hi"), "unexpected property not in schema: notes"),
    ("sensor_date after flight", both(*[setv("campaign_metadata", 0, sensor_date="2024-07-01")],
                                      *[setv("wavelengths", i, sensor_date="2024-07-01") for i in range(3)],
                                      setv("granule_metadata", 0, sensor_date="2024-07-01")),
     "sensor_date 2024-07-01 is after acquisition_date 2024-06-01"),
    ("plot without traits", lambda t: t["traits"].pop(), "plot 'P2' (campaign '" + CAMPAIGN + "') has no trait measurements"),
    ("sample below trait mode", lambda t: t["traits"].extend([
        {**t["traits"][0], "sample_name": "s3"}, {**t["traits"][1], "sample_name": "s3"}]),   # s1, s3: 2 traits; s2: 1
     "sample 's2' in plot 'P2' (campaign '" + CAMPAIGN + "', date '2024-06-03') has 1 trait measurement(s); bundle mode is 2"),
    ("pixel 5 m outside its plot", setv("spectra", 0, lon=-106.95006, lat=38.95005),
     "1–10m: 1 pixel(s) at rows: 2"),
    ("negative band header", setv("spectra", 0, **{"-1": 0}), "unexpected column(s) not in schema and will not be ingested: -1"),
    ("sample with no traits", setv("traits", 2, trait="", value="", method="", handling="", units=""),
     "sample 's2' in plot 'P2'"),
    ("pixel footprint misses plot", setv("spectra", 0, lon=-106.9490, lat=38.9530),
     "1 pixel(s) have footprint outside plot shape boundary"),
    ("doi sites not all covered", doi_row(role="plot_shapes", site_ids="C1"), "sites with no 'plot_shapes' DOI: C2"),
    ("campaign reused from production", both(setv("campaign_metadata", 0, campaign_name="SHIFT", primary_funding_source="NASA",
                                                  data_repository="ORNL DAAC", taxa_system=""),
                                             *[setv("wavelengths", i, campaign_name="SHIFT") for i in range(3)],
                                             setv("granule_metadata", 0, campaign_name="SHIFT"),
                                             *[setv("plots", i, campaign_name="SHIFT") for i in (0, 1)],
                                             *[setv("traits", i, campaign_name="SHIFT") for i in range(3)],
                                             *[setv("spectra", i, campaign_name="SHIFT") for i in range(5)],
                                             setv("doi", 0, campaign_name="SHIFT")),
     "1 campaign(s) already in production with identical values"),
]


@pytest.mark.parametrize("name,change,needle", WARNINGS, ids=[w[0] for w in WARNINGS])
def test_warning_does_not_block(name, change, needle):
    status, report = run(change)
    assert status == "QAQC_PASS", f"{name}: {messages(report)}"
    warns = messages(report, "warnings")
    assert any(needle in m for m in warns), f"{name}: {needle!r} not in {warns}"


def test_pixel_that_overlaps_its_plot_is_not_flagged():
    """Decided 2026-12-17: centre outside but footprint overlapping is fine — no warning."""
    # P1 spans lon -106.9500..-106.9498; 0.3 m west of its edge, a 1 m pixel still overlaps
    status, report = run(setv("spectra", 0, lon=-106.950003, lat=38.95005))
    assert status == "QAQC_PASS"
    assert not any("pixel(s)" in m for m in messages(report, "warnings"))


def test_far_pixel_is_flagged_with_distance():
    status, report = run(setv("spectra", 0, lon=-106.9600, lat=38.95005))
    warn = [m for m in messages(report, "warnings") if "footprint outside plot shape" in m]
    assert warn and "> 100m: 1 pixel(s) at rows: 2" in warn[0]
