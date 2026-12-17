"""
A complete, valid ingestion bundle (all 7 files) that should pass QAQC, and
helpers to change one thing in it. Every value here is chosen so the expected
staged and promoted rows can be written down exactly.

Campaign "Colorado Headwaters Ecological Spectroscopy Study" (CHESS), sensor
AVIRIS-3 (calibration 2024-01-01, 3 bands), granule H1. Not in the fixture
database, so everything here is new.

  plot P1 (site C1)  pixels at glt (100,200) (100,201) (101,200)
  plot P2 (site C2)  pixels at glt (100,300) (100,301)
  traits: P1 sample s1 nitrogen 2.5 + lma 95, P2 sample s2 carbon 47
  band values encode the pixel: glt_row*1000 + glt_column + band/10
"""
import copy
import csv
import io
import json

CAMPAIGN = "Colorado Headwaters Ecological Spectroscopy Study"
SENSOR, SENSOR_DATE, GRANULE = "AVIRIS-3", "2024-01-01", "H1"
LON0, LAT0 = -106.9500, 38.9500          # UTM 13N
SIZE = 0.0002                            # ~20 m square plots, 0.001 deg apart

PLOTS = {"P1": ("C1", 0), "P2": ("C2", 1)}           # plot -> (site, index along lon)
PIXELS = {"P1": [(100, 200), (100, 201), (101, 200)], "P2": [(100, 300), (100, 301)]}


def plot_corner(plot):
    return LON0 + PLOTS[plot][1] * 0.001, LAT0


def pixel_lonlat(plot, i):
    lon, lat = plot_corner(plot)
    return round(lon + 0.00005 + 0.00003 * i, 6), round(lat + 0.00005 + 0.00003 * (i % 2), 6)


def band_values(row, col):
    return [row * 1000 + col + b / 10 for b in range(3)]


def _csv(rows):
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=list(rows[0]))
    w.writeheader()
    w.writerows(rows)
    return out.getvalue()


def tables():
    """The bundle as python rows (lists of dicts), and the plots as a FeatureCollection."""
    campaign = [{"campaign_name": CAMPAIGN, "primary_funding_source": "NASA", "sensor_name": SENSOR,
                 "sensor_date": SENSOR_DATE, "elevation_source": "Copernicus 30m DEM",
                 "data_repository": "ORNL DAAC", "taxa_system": "USDA PLANTS"}]
    wavelengths = [{"campaign_name": CAMPAIGN, "sensor_name": SENSOR, "sensor_date": SENSOR_DATE,
                    "band": b, "wavelength": 500 + 100 * b, "fwhm": 7.5} for b in range(3)]
    granules = [{"granule_id": GRANULE, "campaign_name": CAMPAIGN, "sensor_name": SENSOR,
                 "sensor_date": SENSOR_DATE, "acquisition_date": "2024-06-01", "acquisition_start_time": "17:00:00",
                 "cloudy_conditions": "less than 10%", "cloud_type": "clear sky", "gsd": 1.0, "raster_epsg": 32613,
                 "flightline_id": "FL1", "granule_rad_url": "", "granule_refl_url": ""}]
    features = []
    for plot, (site, _) in PLOTS.items():
        x, y = plot_corner(plot)
        ring = [[x, y], [x + SIZE, y], [x + SIZE, y + SIZE], [x, y + SIZE], [x, y]]
        features.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
                         "properties": {"plot_name": plot, "campaign_name": CAMPAIGN, "site_id": site,
                                        "granule_id": GRANULE, "extraction_method": "internal centroids",
                                        "delineation_method": "in field", "shape_aligned_to_granule": "true",
                                        "polygon_confidence": "high", "plot_method": "individual"}})
    plots = {"type": "FeatureCollection", "features": features}
    base = {"campaign_name": CAMPAIGN, "plot_veg_type": "meadow", "subplot_cover_method": "N/A",
            "floristic_survey": "false", "taxa": "Acomastylis rossii", "veg_or_cover_type": "forb",
            "phenophase": "leaves fully expanded", "sample_fc_class": "pv", "sample_fc_percent": 70,
            "plant_status": "flowering", "canopy_position": "full sun", "handling": "oven dried",
            "error": "", "error_type": ""}
    traits = [
        {**base, "plot_name": "P1", "collection_date": "2024-06-02", "sample_name": "s1", "trait": "nitrogen",
         "value": 2.5, "method": "chemical analysis", "units": "concentration in percent dry mass"},
        {**base, "plot_name": "P1", "collection_date": "2024-06-02", "sample_name": "s1", "trait": "lma",
         "value": 95, "method": "weight based", "units": "grams dry mass per g m2"},
        {**base, "plot_name": "P2", "collection_date": "2024-06-03", "sample_name": "s2", "trait": "carbon",
         "value": 47, "method": "chemical analysis", "units": "concentration in percent dry mass"},
    ]
    spectra = []
    for plot, pix in PIXELS.items():
        for i, (r, c) in enumerate(pix):
            lon, lat = pixel_lonlat(plot, i)
            row = {"plot_name": plot, "campaign_name": CAMPAIGN, "sensor_name": SENSOR, "granule_id": GRANULE,
                   "glt_row": r, "glt_column": c, "lon": lon, "lat": lat, "elevation": 3300.0,
                   "path_length": 5000.0, "to_sensor_azimuth": 90.0, "to_sensor_zenith": 5.0,
                   "to_sun_azimuth": 180.0, "to_sun_zenith": 30.0, "solar_phase": 35.0, "slope": 10.0,
                   "aspect": 180.0, "utc_time": 17.5, "cosine_i": 0.8, "shade_mask": "false"}
            row.update({str(b): v for b, v in enumerate(band_values(r, c))})
            spectra.append(row)
    doi = [{"campaign_name": CAMPAIGN, "doi": "10.1000/chess", "role": "campaign_overview",
            "citation_text": "CHESS overview", "sensor_name": "", "plot_method": "", "trait": "",
            "trait_method": "", "site_ids": ""}]
    return {"campaign_metadata": campaign, "wavelengths": wavelengths, "granule_metadata": granules,
            "plots": plots, "traits": traits, "spectra": spectra, "doi": doi}


def to_files(t):
    """{slot: bytes} as uploaded to S3."""
    out = {}
    for slot, rows in t.items():
        if rows is None:
            continue
        out[slot] = json.dumps(rows).encode() if slot == "plots" else _csv(rows).encode()
    return out


def bundle(change=None):
    """The valid bundle's files; change(tables) may edit the tables first."""
    t = copy.deepcopy(tables())
    if change:
        change(t)
    return to_files(t)
