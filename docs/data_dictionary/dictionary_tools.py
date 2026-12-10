#!/usr/bin/env python3
"""Tools for the SBG PLANTS data dictionary.

The YAML files next to this script are the hand-edited source of truth for column
and enum documentation. Three subcommands:

    bootstrap   ONE-TIME: build first-draft YAML from schema/plants_v5_*.sql.
                Refuses to overwrite existing files unless --force.
    check       Compare the YAML against the SQL (drift) and report how much of the
                dictionary is still TODO. Exit code 1 if the YAML and SQL disagree.
    export      Write validated Frictionless Table Schema JSON + datapackage.json.

Requires: pyyaml (all subcommands), frictionless (export only).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
# DD_SCHEMA_DIR lets you check against SQL from somewhere else (e.g. another branch's copy)
SCHEMA_DIR = Path(os.environ.get("DD_SCHEMA_DIR") or REPO / "schema")
TABLES_SQL = SCHEMA_DIR / "plants_v5_tables.sql"
TYPES_SQL = SCHEMA_DIR / "plants_v5_types.sql"
TABLES_DIR = HERE / "tables"
ENUMS_YAML = HERE / "enums.yaml"
INDEX_YAML = HERE / "index.yaml"
BUNDLE_YAML = HERE / "bundle.yaml"

PROD_SCHEMA = "vswir_plants"

# ═════════════════════════════════════════════════════════════════════════════
# SQL parsing
# ═════════════════════════════════════════════════════════════════════════════


def _strip_comments(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


def _balanced(sql: str, start: int) -> int:
    """Index of the ')' matching the '(' at sql[start]."""
    depth = 0
    in_str = False
    for i in range(start, len(sql)):
        c = sql[i]
        if c == "'":
            in_str = not in_str
        elif not in_str:
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    return i
    raise ValueError("unbalanced parentheses in SQL")


def _split_top_level(body: str) -> list[str]:
    parts, depth, in_str, cur = [], 0, False, []
    for c in body:
        if c == "'":
            in_str = not in_str
        if not in_str:
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            elif c == "," and depth == 0:
                parts.append("".join(cur).strip())
                cur = []
                continue
        cur.append(c)
    if "".join(cur).strip():
        parts.append("".join(cur).strip())
    return parts


def _cols(s: str) -> list[str]:
    return [c.strip().strip('"') for c in s.split(",") if c.strip()]


def parse_enums(sql_text: str) -> tuple[dict[str, list[str]], list[str]]:
    """{enum_name: [values]} using Postgres semantics (adjacent literals concatenate).

    Returns (enums, split_values). split_values lists "Enum: 'a' 'b'" strings for
    items where two literals appeared with no comma between them, which Postgres
    silently joins into one value.
    """
    sql = _strip_comments(sql_text)
    enums: dict[str, list[str]] = {}
    joined: list[str] = []
    for m in re.finditer(
        r'CREATE TYPE\s+%s\."(\w+)"\s+AS ENUM\s*\((.*?)\)\s*;' % PROD_SCHEMA, sql, re.S
    ):
        name, body = m.group(1), m.group(2)
        vals = []
        for item in _split_top_level(body):
            lits = re.findall(r"'((?:[^']|'')*)'", item)
            if len(lits) > 1:
                joined.append(f"{name}: " + " ".join(f"'{x}'" for x in lits))
            vals.append("".join(x.replace("''", "'") for x in lits))
        enums[name] = vals
    return enums, joined


def parse_tables(sql_text: str) -> dict[str, dict]:
    sql = _strip_comments(sql_text)
    tables: dict[str, dict] = {}
    for m in re.finditer(r"CREATE TABLE\s+%s\.(\w+)\s*\(" % PROD_SCHEMA, sql):
        name = m.group(1)
        end = _balanced(sql, m.end() - 1)
        t = {"columns": [], "primary_key": [], "foreign_keys": [], "unique": []}
        for part in _split_top_level(sql[m.end():end]):
            up = part.upper()
            head = re.sub(r"^CONSTRAINT\s+\w+\s+", "", part, flags=re.I)
            if "FOREIGN KEY" in up:
                fk = re.search(
                    r"FOREIGN KEY\s*\(([^)]*)\)\s*REFERENCES\s+\w+\.(\w+)\s*\(([^)]*)\)", part, re.I | re.S
                )
                t["foreign_keys"].append(
                    {"fields": _cols(fk.group(1)), "ref_table": fk.group(2), "ref_fields": _cols(fk.group(3))}
                )
            elif re.match(r"PRIMARY KEY", head, re.I):
                t["primary_key"] = _cols(re.search(r"\(([^)]*)\)", head).group(1))
            elif re.match(r"CHECK", head, re.I):
                continue
            elif re.match(r"UNIQUE", head, re.I):
                t["unique"].append(_cols(re.search(r"\(([^)]*)\)", head).group(1)))
            else:
                cm = re.match(
                    r'^(\w+)\s+(vswir_plants\.\s*"(\w+)"|geometry\([^)]*\)|\w+(?:\[\])?)(.*)$', part, re.S
                )
                rest = cm.group(4).upper()
                col = {
                    "name": cm.group(1),
                    "sql_type": cm.group(2) if not cm.group(3) else "enum",
                    "enum": cm.group(3),
                    "not_null": "NOT NULL" in rest or "PRIMARY KEY" in rest,
                }
                if "PRIMARY KEY" in rest:
                    t["primary_key"] = [col["name"]]
                t["columns"].append(col)
        tables[name] = t
    # ALTER TABLE ... ADD CONSTRAINT ... UNIQUE (...)  and  CREATE UNIQUE INDEX ... ON t (...)
    for m in re.finditer(
        r"ALTER TABLE\s+%s\.(\w+)\s+ADD CONSTRAINT\s+\w+\s+UNIQUE\s*\(([^)]*)\)" % PROD_SCHEMA, sql, re.I | re.S
    ):
        tables[m.group(1)]["unique"].append(_cols(m.group(2)))
    for m in re.finditer(r"CREATE UNIQUE INDEX\s+\w+\s+ON\s+%s\.(\w+)\s*\(" % PROD_SCHEMA, sql, re.I):
        body = sql[m.end():_balanced(sql, m.end() - 1)]
        # an indexed expression such as lower(doi) is reported as the column it is built on
        tables[m.group(1)]["unique"].append([re.sub(r"^\w+\((\w+)\)$", r"\1", c) for c in _cols(body)])
    return tables


def apply_not_documented(tables: dict[str, dict], skip: dict) -> None:
    """Remove tables/columns that exist in the SQL but are deliberately left out of the dictionary."""
    for t in skip.get("tables", []):
        tables.pop(t, None)
    for tc in skip.get("columns", []):
        t, c = tc.split(".")
        if t in tables:
            tables[t]["columns"] = [x for x in tables[t]["columns"] if x["name"] != c]
            tables[t]["foreign_keys"] = [fk for fk in tables[t]["foreign_keys"] if c not in fk["fields"]]


def frictionless_type(col: dict) -> dict:
    t = col["sql_type"].upper()
    if col["enum"]:
        return {"type": "string"}
    if t in ("VARCHAR", "TEXT"):
        return {"type": "string"}
    if t in ("INTEGER", "SERIAL", "BIGINT"):
        return {"type": "integer"}
    if t in ("FLOAT4", "FLOAT8", "NUMERIC", "REAL"):
        return {"type": "number"}
    if t == "FLOAT4[]":
        return {"type": "array", "arrayItem": {"type": "number"}}
    if t == "VARCHAR[]":
        return {"type": "array", "arrayItem": {"type": "string"}}
    if t == "DATE":
        return {"type": "date"}
    if t == "TIME":
        return {"type": "time"}
    if t == "TIMESTAMPTZ":
        return {"type": "datetime"}
    if t == "BOOLEAN":
        return {"type": "boolean"}
    if t == "JSONB":
        return {"type": "object"}
    if t.startswith("GEOMETRY"):
        return {"type": "geojson"}
    raise ValueError(f"unmapped SQL type {col['sql_type']!r} on {col['name']}")


# ═════════════════════════════════════════════════════════════════════════════
# First-draft content used by `bootstrap` (everything here is editable in YAML
# afterwards; nothing in this section is read by check/export)
# ═════════════════════════════════════════════════════════════════════════════

SECTIONS = [
    ("campaign", "Campaign",
     "Top-level campaign records. Citations (DOIs) are not documented yet: the DOI model is being redesigned.",
     ["campaign"]),
    ("raster", "Raster side (imagery and extracted pixels)",
     "Sensors, flightline images (granules), the pixels extracted from them, and the radiance / reflectance spectra and derived products stored per pixel.",
     ["sensor_campaign", "granule", "pixel", "extracted_spectra", "output_pixel_rfl", "output_pixel_data_products"]),
    ("plots", "Plots and geometry (links the two sides)",
     "A plot is the unit that ties field data to imagery. These tables hold the plot, its shape, and the plot-by-granule intersection used to extract pixels.",
     ["plot", "plot_shape", "plot_raster_intersect"]),
    ("traits", "Traits side (field sampling)",
     "In-situ plot visits, the samples collected during them, and the leaf trait measurements made on those samples.",
     ["insitu_plot_event", "sample", "leaf_traits"]),
]

# In the SQL but left out of the dictionary on purpose. Written into index.yaml by bootstrap;
# `check` reads it from there. Remove entries here and in index.yaml once the DOI model is settled.
NOT_DOCUMENTED = {
    "tables": ["doi"],
    "columns": ["leaf_traits.doi"],
    "reason": "The DOI model (doi registry + campaign_doi) is being redesigned; document it when it lands.",
}

# table -> (title, grain, description, bundle_file)
TABLE_META = {
    "campaign": ("Campaign", "One row per campaign.",
                 "A field and airborne data-collection effort (for example SHIFT). Almost every other table hangs off a campaign.",
                 "campaign_metadata.csv"),
    "sensor_campaign": ("Sensor by campaign", "One row per campaign and sensor.",
                        "Which sensor(s) flew in a campaign, the DEM used for that sensor's terrain products, and the sensor's band centres and band widths.",
                        "campaign_metadata.csv + wavelengths.csv"),
    "granule": ("Granule", "One row per flightline image (granule).",
                "A single airborne image acquisition (flightline) with its acquisition time, sky conditions, pixel size and map projection.",
                "granule_metadata.csv"),
    "pixel": ("Pixel", "One row per extracted pixel (per plot and granule).",
              "One image pixel that fell inside a plot shape, with its location, sun/sensor geometry and terrain values.",
              "spectra.csv"),
    "extracted_spectra": ("Extracted radiance spectra", "One row per pixel.",
                          "The at-sensor radiance spectrum of a pixel, stored as an array with one value per band.",
                          "spectra.csv"),
    "output_pixel_rfl": ("Pixel reflectance", "One row per pixel.",
                         "Surface reflectance spectrum and its uncertainty for a pixel, produced by the SBG processing pipeline (not submitted by data providers).",
                         None),
    "output_pixel_data_products": ("Pixel data products", "One row per pixel.",
                                   "Algorithm-derived products for a pixel (fractional cover, canopy water content), produced by the SBG processing pipeline (not submitted by data providers).",
                                   None),
    "plot": ("Plot", "One row per plot within a campaign.",
             "A field sampling unit: an individual plant, a transect, a plot or a clip strip (see PLOT_method). Providers refer to a plot by (campaign_name, plot_name); plot_id is generated by the database.",
             "plots.geojson"),
    "plot_shape": ("Plot shape", "One row per geometry.",
                   "A Point or Polygon geometry in WGS84 (EPSG:4326) describing where a plot was.",
                   "plots.geojson"),
    "plot_raster_intersect": ("Plot by granule intersection", "One row per plot and granule.",
                              "Records that a plot's shape overlaps a granule and how pixels were extracted for it. Each feature in plots.geojson is one plot-granule intersection.",
                              "plots.geojson"),
    "insitu_plot_event": ("In-situ plot visit", "One row per plot and collection date.",
                          "A field visit to a plot on a given date, with plot-level vegetation and survey information.",
                          "traits.csv"),
    "sample": ("Sample", "One row per sample (per plot and collection date).",
               "A physical sample or observation taken during a plot visit, with its taxon, cover type, phenology and fractional cover.",
               "traits.csv"),
    "leaf_traits": ("Leaf trait measurement", "One row per trait measurement (long format).",
                    "One measured trait value for a sample. A sample has many rows, one per trait. The same trait can appear more than once for a sample when method, handling or units differ.",
                    "traits.csv"),
}

TABLE_NOTES = {
    "plot_raster_intersect": "Primary key is (plot_id, granule_id), so a plot can have only one shape per granule.",
    "leaf_traits": "trait_id is generated by the database and must not be included in traits.csv. Logical uniqueness: (plot_id, collection_date, sample_name, trait, method, handling, units); value is not part of it. In the database these columns are required, but in traits.csv a sample may be submitted with no measurement: then trait, value, method, handling and units must ALL be blank (all or none, never some).",
    "pixel": "Logical uniqueness: (plot_id, granule_id, glt_row, glt_column). In spectra.csv the plot is given as (campaign_name, plot_name).",
}

# shorthand: (description, example, units, review)  review: "draft" = written by Claude, check it; "todo" = needs the author
D, T = "draft", "todo"

COMMON = {  # same meaning wherever the column name appears
    "campaign_name": ("Name of the campaign. Must be a value of the CAMPAIGN_name enum; a new campaign needs a new enum value before it can be ingested.", "SHIFT", None, D),
    "sensor_name": ("Airborne imaging spectrometer that acquired the data.", "AVIRIS-NG", None, D),
    "granule_id": ("Unique identifier of the flightline image. Referenced by plots.geojson and spectra.csv.", "ang20230601t180000", None, D),
    "plot_id": ("Database-generated plot identifier. Providers do not supply it; they give plot_name and campaign_name and the pipeline resolves plot_id.", 1, None, D),
    "collection_date": ("Date the field data were collected (YYYY-MM-DD).", "2023-06-01", None, D),
    "sample_name": ("Provider's identifier for the sample. Unique within a plot and collection date.", "PLOT_001_S01", None, D),
    "plot_method": ("How the field plot was laid out or sampled.", None, None, D),
    "trait_method": ("How the trait value was obtained.", None, None, D),
    "trait": ("Which leaf trait was measured.", None, None, D),
}

COLS = {
    # ── campaign ──
    "campaign.primary_funding_source": ("Agency or program that primarily funded the campaign.", "NASA", None, D),
    "campaign.data_repository": ("Public repository where the campaign's source data are archived.", None, None, D),
    "campaign.taxa_system": ("Taxonomic naming system or authority used for taxa names in this campaign. TODO: the schema comment suggests some campaigns may need several systems; decide whether this stays a single value.", "USDA PLANTS", None, T),
    # ── sensor_campaign ──
    "sensor_campaign.elevation_source": ("DEM used for pixel elevation, slope and aspect for this sensor in this campaign.", None, None, D),
    "sensor_campaign.wavelength_center": ("Centre wavelength of each band, ascending, band 0 first. Same length as fwhm and as the radiance array of every pixel for this sensor and campaign. Submitted in wavelengths.csv (one row per band).", None, "nm", D),
    "sensor_campaign.fwhm": ("Full width at half maximum of each band, in the same band order as wavelength_center. Submitted in wavelengths.csv.", None, "nm", D),
    # ── granule ──
    "granule.acquisition_start_time": ("Start time of the flightline acquisition (HH:MM:SS). TODO: state the time zone (UTC?).", "18:00:00", None, T),
    "granule.acquisition_date": ("Date of the acquisition (YYYY-MM-DD).", "2023-06-01", None, D),
    "granule.granule_rad_url": ("URL of the radiance product for this granule, if publicly available.", None, None, D),
    "granule.granule_refl_url": ("URL of the reflectance product for this granule, if publicly available.", None, None, D),
    "granule.flightline_id": ("Flightline or run identifier from the flight plan, if different from granule_id.", "L008-1", None, D),
    "granule.cloudy_conditions": ("Fraction of sky covered by cloud during the acquisition.", None, None, D),
    "granule.cloud_type": ("Type of cloud present during the acquisition and whether the sun was obscured.", None, None, D),
    "granule.gsd": ("Ground sampling distance: the pixel size of the granule.", 5.0, "m", D),
    "granule.raster_epsg": ("EPSG code of the map projection of the granule raster (for example a UTM zone). TODO: the schema comments ask whether this column should be removed in favour of everything being EPSG:4326.", 32617, None, T),
    # ── plot ──
    "plot.site_id": ("Identifier of the field site the plot belongs to.", "SCBI", None, D),
    "plot.plot_name": ("Provider's name for the plot. Together with campaign_name it identifies the plot in traits.csv and spectra.csv, so it must be unique within a campaign.", "PLOT_001", None, D),
    # ── plot_shape ──
    "plot_shape.plot_shape_id": ("Database-generated shape identifier.", 1, None, D),
    "plot_shape.geom": ("Point or Polygon geometry in WGS84 (EPSG:4326). In plots.geojson this is the feature geometry.", None, None, D),
    # ── plot_raster_intersect ──
    "plot_raster_intersect.plot_shape_id": ("Shape used to extract pixels for this plot from this granule. Generated by the database from the feature geometry.", 1, None, D),
    "plot_raster_intersect.extraction_method": ("How pixels were chosen from the granule for this shape.", None, None, D),
    "plot_raster_intersect.delineation_method": ("How the plot shape was drawn.", None, None, D),
    "plot_raster_intersect.shape_aligned_to_granule": ("TRUE if the shape was checked or adjusted to line up with this granule's imagery. TODO: confirm wording.", True, None, T),
    "plot_raster_intersect.polygon_confidence": ("Confidence in how well the shape represents the sampled plant or plot in this granule. Use 'not recorded' if the source gives none.", None, None, D),
    # ── pixel ──
    "pixel.pixel_id": ("Database-generated pixel identifier.", 1, None, D),
    "pixel.glt_row": ("Row of the pixel in the raw sensor image, as indexed by the geometric lookup table (GLT). TODO: some campaigns can only supply map-grid indices; schema decision pending.", 120, None, T),
    "pixel.glt_column": ("Column of the pixel in the raw sensor image, as indexed by the geometric lookup table (GLT). Same open question as glt_row.", 311, None, T),
    "pixel.shade_mask": ("TRUE if the pixel is flagged as shaded. NULL when no shade mask was delivered (cite it with the pixel_shade_mask DOI role).", False, None, D),
    "pixel.path_length": ("Distance from the sensor to the ground along the line of sight.", 8200.5, "m", D),
    "pixel.to_sensor_azimuth": ("Azimuth of the direction from the pixel to the sensor, clockwise from north.", 121.3, "degrees", D),
    "pixel.to_sensor_zenith": ("Zenith angle of the direction from the pixel to the sensor, from vertical.", 5.2, "degrees", D),
    "pixel.to_sun_azimuth": ("Azimuth of the direction from the pixel to the sun, clockwise from north.", 145.0, "degrees", D),
    "pixel.to_sun_zenith": ("Zenith angle of the direction from the pixel to the sun, from vertical.", 28.4, "degrees", D),
    "pixel.solar_phase": ("Phase angle between the sun and sensor directions as seen from the pixel.", 25.1, "degrees", D),
    "pixel.slope": ("Terrain slope at the pixel, derived from the DEM named in sensor_campaign.elevation_source.", 3.4, "degrees", D),
    "pixel.aspect": ("Terrain aspect (downslope direction) at the pixel, clockwise from north.", 270.0, "degrees", D),
    "pixel.utc_time": ("UTC time at which the pixel was acquired, as decimal hours (not HH:MM:SS).", 18.2345, "hours", D),
    "pixel.cosine_i": ("Cosine of the local solar illumination angle (angle between the sun direction and the terrain normal). Accounts for slope and aspect.", 0.87, None, D),
    "pixel.lon": ("Longitude of the pixel centre, WGS84.", -78.1523, "degrees", D),
    "pixel.lat": ("Latitude of the pixel centre, WGS84.", 38.8934, "degrees", D),
    "pixel.elevation": ("Ground elevation at the pixel. TODO: state the vertical datum.", 312.4, "m", T),
    # ── extracted_spectra / outputs ──
    "extracted_spectra.pixel_id": ("The pixel this spectrum belongs to.", 1, None, D),
    "extracted_spectra.radiance": ("At-sensor radiance, one value per band, in band order (length must equal the number of wavelengths in sensor_campaign). In spectra.csv these are the columns named 0, 1, 2, ... TODO: state the radiance units.", None, None, T),
    "output_pixel_rfl.pixel_id": ("The pixel this reflectance belongs to.", 1, None, D),
    "output_pixel_rfl.reflectance": ("Surface reflectance, one value per band. TODO: state the scale (0-1 or scaled integer).", None, None, T),
    "output_pixel_rfl.uncertainty_ref": ("Uncertainty of the reflectance, one value per band. TODO: state what the uncertainty is (1 sigma?).", None, None, T),
    "output_pixel_data_products.pixel_id": ("The pixel these products belong to.", 1, None, D),
    "output_pixel_data_products.fc_class": ("Fractional-cover class that fc_percentage refers to.", None, None, D),
    "output_pixel_data_products.fc_percentage": ("Percent of the pixel covered by fc_class.", 85.0, "percent", D),
    "output_pixel_data_products.canopy_water_content": ("Estimated canopy water content of the pixel. TODO: state units.", None, None, T),
    "output_pixel_data_products.uncertainty_cwc": ("Uncertainty of canopy_water_content, same units. TODO: confirm.", None, None, T),
    # ── insitu_plot_event ──
    "insitu_plot_event.plot_veg_type": ("Broad vegetation type of the plot at the time of the visit.", None, None, D),
    "insitu_plot_event.subplot_cover_method": ("Method used to estimate fractional cover within the plot. Use 'N/A' if no subplot cover was estimated.", None, None, D),
    "insitu_plot_event.floristic_survey": ("TRUE if a floristic (species list) survey was carried out during this visit.", True, None, D),
    # ── sample ──
    "sample.taxa": ("Taxon of the sampled plant (species name, or genus plus 'spp'). Not all sample types have a meaningful taxon; see veg_or_cover_type.", None, None, D),
    "sample.veg_or_cover_type": ("Growth form or cover class of the sample.", None, None, D),
    "sample.phenophase": ("Leaf phenological stage of the sampled plant at collection.", None, None, D),
    "sample.sample_fc_class": ("Fractional-cover class of the sample.", None, None, D),
    "sample.sample_fc_percent": ("Percent cover of sample_fc_class.", 60, "percent", D),
    "sample.plant_status": ("Condition or reproductive status of the plant at collection.", None, None, D),
    "sample.canopy_position": ("Light environment of the sampled foliage.", None, None, D),
    # ── leaf_traits ──
    "leaf_traits.trait_id": ("Database-generated identifier of the measurement. Must not appear in traits.csv.", 1, None, D),
    "leaf_traits.value": ("Measured value of the trait, in the unit given by the units column.", 2.31, None, D),
    "leaf_traits.method": ("How the trait value was obtained.", None, None, D),
    "leaf_traits.handling": ("State of the leaf material when measured.", None, None, D),
    "leaf_traits.units": ("Unit of value. Note this column holds a Trait_units enum value, not a free-text unit.", None, None, D),
    "leaf_traits.error": ("Uncertainty of value, in the same units. Optional; error_type is required whenever error is given.", 0.05, None, D),
    "leaf_traits.error_type": ("What kind of statistic error is.", None, None, D),
}

# system-generated / pipeline-derived columns
SYSTEM_COLS = {"plot_id", "plot_shape_id", "pixel_id", "trait_id", "campaign_doi_id"}
PIPELINE_TABLES = {"output_pixel_rfl", "output_pixel_data_products"}
# the column sits in a provider-facing file under another name / form
BUNDLE_COLUMN = {
    "sensor_campaign.wavelength_center": "wavelength (wavelengths.csv, one row per band)",
    "plot_shape.geom": "feature geometry (plots.geojson)",
    "extracted_spectra.radiance": "band columns 0..N (spectra.csv)",
}
# extra (non-table) columns providers must handle, from INGESTION.md
BUNDLE_FILES = {
    "campaign_metadata.csv": {
        "description": "One row per campaign and sensor. Campaign-level fields repeat across rows when a campaign has several sensors.",
        "tables": ["campaign", "sensor_campaign"],
        "primary_key": ["campaign_name", "sensor_name"],
        "extra_columns": [],
    },
    "wavelengths.csv": {
        "description": "One row per band per campaign and sensor, bands contiguous from 0 and ascending in wavelength. Assembled into the wavelength_center and fwhm arrays of sensor_campaign.",
        "tables": ["sensor_campaign"],
        "primary_key": ["campaign_name", "sensor_name", "band"],
        "extra_columns": [
            {"name": "band", "type": "integer", "required": True, "description": "0-based band index; must be contiguous (0, 1, 2, ... N) with no gaps or duplicates."},
            {"name": "wavelength", "type": "number", "required": True, "units": "nm", "description": "Band centre wavelength; becomes sensor_campaign.wavelength_center. Must be 350-2600 nm and strictly ascending."},
            {"name": "fwhm", "type": "number", "required": True, "units": "nm", "description": "Band width; becomes sensor_campaign.fwhm. Must be 0.1-100 nm."},
        ],
    },
    "granule_metadata.csv": {
        "description": "One row per granule (flightline image).",
        "tables": ["granule"],
        "primary_key": ["granule_id"],
        "extra_columns": [],
    },
    "plots.geojson": {
        "description": "GeoJSON FeatureCollection in EPSG:4326. One feature per plot-granule intersection; Point and Polygon geometries accepted. Feature properties carry the plot and intersection columns.",
        "tables": ["plot_shape", "plot", "plot_raster_intersect"],
        "primary_key": ["campaign_name", "plot_name", "granule_id"],
        "extra_columns": [],
    },
    "traits.csv": {
        "description": "One row per sample, repeated once per trait measurement. A sample with no measurements has trait, value, method, handling and units all blank. plot_id is not supplied; plot_name and campaign_name resolve it.",
        "tables": ["insitu_plot_event", "sample", "leaf_traits"],
        "primary_key": ["campaign_name", "plot_name", "collection_date", "sample_name", "trait", "method", "handling", "units"],
        "extra_columns": [
            {"name": "plot_name", "type": "string", "required": True, "description": "Name of the plot, as given in plots.geojson. With campaign_name it resolves plot_id."},
            {"name": "campaign_name", "type": "string", "required": True, "description": "Campaign the plot belongs to. With plot_name it resolves plot_id."},
        ],
    },
    "spectra.csv": {
        "description": "One row per pixel. Band columns are named 0, 1, 2, ... (0-based) and must match the number of wavelengths in sensor_campaign.",
        "tables": ["pixel", "extracted_spectra"],
        "primary_key": ["campaign_name", "plot_name", "granule_id", "glt_row", "glt_column"],
        "extra_columns": [
            {"name": "plot_name", "type": "string", "required": True, "description": "Name of the plot, as given in plots.geojson. With campaign_name it resolves plot_id."},
            {"name": "campaign_name", "type": "string", "required": True, "description": "Campaign the plot belongs to."},
            {"name": "sensor_name", "type": "string", "required": True, "description": "Used only to check the number of band columns against sensor_campaign."},
            {"name": "raw_cosine_i", "type": "number", "required": False, "description": "TODO: listed in INGESTION.md but there is no matching column in the pixel table."},
        ],
    },
}

ENUM_DESCRIPTIONS = {
    "CAMPAIGN_name": "Campaigns in the database. A new campaign needs a new value here before its bundle can be ingested.",
    "ELEVATION_source": "Digital elevation model used for pixel elevation, slope and aspect.",
    "EXTRACTION_method": "How pixels were chosen from a granule for a plot shape.",
    "VEG_or_cover_type": "Growth form or ground-cover class of a sample.",
    "PLANT_status": "Condition or reproductive status of the plant when sampled.",
    "PHENOPHASE": "Leaf phenological stage of the plant when sampled.",
    "VEGETATION_type": "Broad vegetation type of a plot.",
    "DELINEATION_method": "How a plot shape was drawn.",
    "CLOUD_conditions": "Cloud cover during a flightline acquisition.",
    "CLOUD_type": "Cloud type during a flightline acquisition, and whether the sun was obscured.",
    "Error_type": "What kind of statistic a trait error value is.",
    "FRACTIONAL_class": "Cover class used for sample-level and pixel-level fractional cover.",
    "SUBPLOT_cover_method": "Method used to estimate fractional cover within a plot.",
    "PLOT_method": "How a field plot was laid out or sampled.",
    "Repository": "Public data repositories that archive campaign data.",
    "Sample_handling": "State of the leaf material when a trait was measured.",
    "Sensor_name": "Airborne imaging spectrometers.",
    "Trait": "Leaf traits that can be reported.",
    "Trait_method": "How a trait value was obtained.",
    "Trait_units": "Units a trait value can be reported in.",
    "CANOPY_position": "Light environment of the sampled foliage.",
    "POLYGON_confidence": "Confidence that a plot shape represents the sampled plant or plot in a given granule.",
    "TAXA": "Taxa (species, or genus + 'spp') recorded for samples. Add new names with schema/add_enum_values.py.",
}

ENUM_EXAMPLE_OVERRIDE = {"TAXA": "Quercus douglasii", "Trait": "nitrogen", "CAMPAIGN_name": "SHIFT"}

ACRONYMS = {"glt": "GLT", "utc": "UTC", "epsg": "EPSG", "gsd": "GSD", "doi": "DOI", "id": "ID",
            "fwhm": "FWHM", "csl": "CSL", "json": "JSON", "url": "URL", "rfl": "reflectance", "geom": "geometry",
            "fc": "fractional cover", "cwc": "canopy water content", "rad": "radiance", "refl": "reflectance",
            "pv": "PV", "npv": "NPV", "lma": "LMA"}


def _title(name: str) -> str:
    words = [ACRONYMS.get(w, w) for w in name.split("_")]
    s = " ".join(words)
    return s[0].upper() + s[1:]


# ═════════════════════════════════════════════════════════════════════════════
# helpers
# ═════════════════════════════════════════════════════════════════════════════


def _dump(path: Path, data, header: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100, default_flow_style=False)
    path.write_text(header + text, encoding="utf-8", newline="\n")


def _load(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


# ═════════════════════════════════════════════════════════════════════════════
# bootstrap
# ═════════════════════════════════════════════════════════════════════════════


def cmd_bootstrap(args) -> int:
    targets = [INDEX_YAML, ENUMS_YAML, BUNDLE_YAML] + [TABLES_DIR / f"{t}.yaml" for t in TABLE_META]
    existing = [p for p in targets if p.exists()]
    if existing and not args.force:
        print("Refusing to overwrite existing files (your edits would be lost):")
        for p in existing:
            print("  ", p.relative_to(REPO))
        print("Re-run with --force only if you really want to regenerate from scratch.")
        return 1

    enums, joined = parse_enums(TYPES_SQL.read_text(encoding="utf-8"))
    tables = parse_tables(TABLES_SQL.read_text(encoding="utf-8"))
    apply_not_documented(tables, NOT_DOCUMENTED)

    missing_meta = set(tables) - set(TABLE_META)
    if missing_meta:
        print(f"WARNING: tables in SQL with no TABLE_META entry: {sorted(missing_meta)}")

    # enums: which columns use each
    used_by: dict[str, list[str]] = {e: [] for e in enums}
    for tname, t in tables.items():
        for c in t["columns"]:
            if c["enum"]:
                used_by.setdefault(c["enum"], []).append(f"{tname}.{c['name']}")

    enum_doc: dict = {}
    for ename, vals in enums.items():
        # split any accidentally-joined literals into the values the author meant
        fixed = []
        for v in vals:
            fixed.append(v)
        entry = {
            "title": _title(ename.lower()),
            "description": ENUM_DESCRIPTIONS.get(ename, ""),
            "review": D if ename in ENUM_DESCRIPTIONS else T,
            "used_by": used_by.get(ename, []),
            "values": [],
        }
        for v in fixed:
            if ename == "TAXA":
                entry["values"].append(v)
            elif v == "not recorded":
                entry["values"].append({"value": v, "description": "The provider did not record this. Use it instead of leaving the cell blank.", "review": D})
            else:
                entry["values"].append({"value": v, "description": "", "review": T})
        enum_doc[ename] = entry

    # the one place the SQL and the author's intent differ: record intended values
    for j in joined:
        name = j.split(":")[0]
        lits = re.findall(r"'([^']*)'", j)
        print(f"WARNING: {name} has adjacent literals with no comma: {lits}. Postgres joins them into one value "
              f"({''.join(lits)!r}). The YAML records them as separate values; `check` will flag the SQL mismatch.")
        entry = enum_doc[name]
        newvals = []
        for item in entry["values"]:
            if isinstance(item, dict) and item["value"] == "".join(lits):
                for l in lits:
                    newvals.append({"value": l, "description": "" if l != "not recorded" else "The provider did not record this. Use it instead of leaving the cell blank.",
                                    "review": T if l != "not recorded" else D})
            else:
                newvals.append(item)
        entry["values"] = newvals

    _dump(ENUMS_YAML, enum_doc, header=(
        "# Controlled vocabularies (Postgres ENUM types in schema/plants_v5_types.sql).\n"
        "# Each value needs a description of what it means and when to use it.\n"
        "# review: todo = needs your attention, draft = written by Claude, check it, reviewed = you are happy.\n"
        "# TAXA values are bare strings (no per-value description).\n"
        "# The database is the source of truth for which values exist: run `check` after any ALTER TYPE.\n\n"))

    # tables
    for tname, t in tables.items():
        title, grain, desc, bundle = TABLE_META[tname]
        section = next(s[0] for s in SECTIONS if tname in s[3])
        fields = []
        for c in t["columns"]:
            key = f"{tname}.{c['name']}"
            d, ex, units, review = COMMON.get(c["name"], ("", None, None, T))
            if key in COLS:
                d, ex, units, review = COLS[key]
            elif c["name"] in COMMON:
                pass
            if c["enum"] and ex is None:
                vals = enums[c["enum"]]
                ex = ENUM_EXAMPLE_OVERRIDE.get(c["enum"]) or next((v for v in vals if v != "not recorded"), vals[0])
                if c["enum"] == "SUBPLOT_cover_method":
                    ex = "quadrat"
            if not d:
                d, review = "", T
            field = {"name": c["name"], "type": frictionless_type(c)["type"], "title": _title(c["name"]),
                     "description": d}
            if "arrayItem" in frictionless_type(c):
                field["arrayItem"] = frictionless_type(c)["arrayItem"]
            if ex is not None:
                field["example"] = ex
            if c["enum"]:
                field["enum"] = c["enum"]
            field["constraints"] = {"required": bool(c["not_null"])}
            if units:
                field["units"] = units
            if c["name"] in SYSTEM_COLS:
                field["provided_by"] = "system"
            elif tname in PIPELINE_TABLES:
                field["provided_by"] = "pipeline"
            else:
                field["provided_by"] = "provider"
            if key in BUNDLE_COLUMN:
                field["bundle_column"] = BUNDLE_COLUMN[key]
            if c["name"] == "plot_id" and field["provided_by"] == "system" and tname != "plot":
                field["bundle_column"] = "plot_name + campaign_name"
            field["review"] = review
            fields.append(field)

        doc = {
            "name": tname,
            "title": title,
            "section": section,
            "description": desc,
            "grain": grain,
            "bundle_file": bundle,
            "review": D,
            "fields": fields,
            "primaryKey": t["primary_key"],
        }
        if t["foreign_keys"]:
            doc["foreignKeys"] = [
                {"fields": fk["fields"], "reference": {"resource": fk["ref_table"], "fields": fk["ref_fields"]}}
                for fk in t["foreign_keys"]
            ]
        if t["unique"]:
            doc["uniqueKeys"] = t["unique"]
        if tname in TABLE_NOTES:
            doc["notes"] = TABLE_NOTES[tname]
        _dump(TABLES_DIR / f"{tname}.yaml", doc)

    # index + bundle
    _dump(INDEX_YAML, {
        "name": "sbg-plants",
        "title": "SBG PLANTS data dictionary",
        "description": "Columns, keys and controlled vocabularies of the vswir_plants database and of the six-file ingestion bundle.",
        "schema_version": "plants_v5",
        "not_documented": NOT_DOCUMENTED,
        "sections": [{"id": sid, "title": st, "description": sd, "tables": stabs} for sid, st, sd, stabs in SECTIONS],
    })
    _dump(BUNDLE_YAML, {"files": [{"file": f, **v} for f, v in BUNDLE_FILES.items()]},
          header="# The six files a provider submits (see api/backend/ingestion/INGESTION.md).\n"
                 "# Table columns carry their own bundle_file; extra_columns are columns that exist in the file but not in a table.\n\n")
    print(f"Wrote {len(tables)} table files, enums.yaml, index.yaml, bundle.yaml under {HERE.relative_to(REPO)}")
    return 0


# ═════════════════════════════════════════════════════════════════════════════
# check
# ═════════════════════════════════════════════════════════════════════════════


def cmd_check(args) -> int:
    errors: list[str] = []
    sql_enums, _ = parse_enums(TYPES_SQL.read_text(encoding="utf-8"))
    sql_tables = parse_tables(TABLES_SQL.read_text(encoding="utf-8"))
    enum_doc = _load(ENUMS_YAML)
    index = _load(INDEX_YAML)

    # --- things in the SQL that are deliberately not documented (see index.yaml) ---
    skip = index.get("not_documented") or {}
    apply_not_documented(sql_tables, skip)
    if skip:
        print(f"Skipped on purpose (index.yaml not_documented): tables {skip.get('tables', [])}, columns {skip.get('columns', [])}")
        if skip.get("reason"):
            print(f"  reason: {skip['reason']}")

    # --- enums: YAML vs SQL ---
    for e in sorted(set(sql_enums) | set(enum_doc)):
        if e not in enum_doc:
            errors.append(f"enum {e}: in SQL but not in enums.yaml")
            continue
        if e not in sql_enums:
            errors.append(f"enum {e}: in enums.yaml but not in SQL")
            continue
        yv = [v if isinstance(v, str) else v["value"] for v in enum_doc[e]["values"]]
        if yv != sql_enums[e]:
            only_sql = [v for v in sql_enums[e] if v not in yv]
            only_yaml = [v for v in yv if v not in sql_enums[e]]
            errors.append(f"enum {e}: values differ. In SQL only: {only_sql}. In YAML only: {only_yaml}")

    # --- tables: YAML vs SQL ---
    yaml_tables = {p.stem: _load(p) for p in sorted(TABLES_DIR.glob("*.yaml"))}
    for t in sorted(set(sql_tables) | set(yaml_tables)):
        if t not in yaml_tables:
            errors.append(f"table {t}: in SQL but no tables/{t}.yaml")
            continue
        if t not in sql_tables:
            errors.append(f"table {t}: tables/{t}.yaml has no matching table in SQL")
            continue
        s, y = sql_tables[t], yaml_tables[t]
        s_cols = {c["name"]: c for c in s["columns"]}
        y_cols = {f["name"]: f for f in y["fields"]}
        for c in s_cols.keys() - y_cols.keys():
            errors.append(f"{t}.{c}: in SQL but not in YAML")
        for c in y_cols.keys() - s_cols.keys():
            errors.append(f"{t}.{c}: in YAML but not in SQL")
        for cname in s_cols.keys() & y_cols.keys():
            sc, yc = s_cols[cname], y_cols[cname]
            want = frictionless_type(sc)["type"]
            if yc["type"] != want:
                errors.append(f"{t}.{cname}: type {yc['type']} in YAML, {want} implied by SQL")
            if (yc.get("enum") or None) != (sc["enum"] or None):
                errors.append(f"{t}.{cname}: enum {yc.get('enum')} in YAML, {sc['enum']} in SQL")
            if yc.get("enum") and yc["enum"] not in enum_doc:
                errors.append(f"{t}.{cname}: enum {yc['enum']} not defined in enums.yaml")
            if bool(yc.get("constraints", {}).get("required")) != bool(sc["not_null"]):
                errors.append(f"{t}.{cname}: required={yc.get('constraints', {}).get('required')} in YAML, NOT NULL={sc['not_null']} in SQL")
        if [f["name"] for f in y["fields"]] != [c["name"] for c in s["columns"]]:
            errors.append(f"{t}: column order differs from SQL (cosmetic)")
        if y.get("primaryKey") != s["primary_key"]:
            errors.append(f"{t}: primaryKey {y.get('primaryKey')} in YAML, {s['primary_key']} in SQL")
        yfk = sorted(json.dumps([fk["fields"], fk["reference"]["resource"], fk["reference"]["fields"]]) for fk in y.get("foreignKeys", []))
        sfk = sorted(json.dumps([fk["fields"], fk["ref_table"], fk["ref_fields"]]) for fk in s["foreign_keys"])
        if yfk != sfk:
            errors.append(f"{t}: foreign keys differ between YAML and SQL")
        if sorted(map(tuple, y.get("uniqueKeys", []))) != sorted(map(tuple, s["unique"])):
            errors.append(f"{t}: unique keys differ between YAML and SQL")

    # --- index covers every table exactly once ---
    listed = [t for sec in index["sections"] for t in sec["tables"]]
    for t in set(yaml_tables) - set(listed):
        errors.append(f"index.yaml: table {t} is not listed in any section")
    for t in {x for x in listed if listed.count(x) > 1}:
        errors.append(f"index.yaml: table {t} is listed in more than one section")

    # --- completeness ---
    from collections import Counter
    fc, ec = Counter(), Counter()
    todo_fields = []
    for t, y in yaml_tables.items():
        for f in y["fields"]:
            r = f.get("review", "todo") if f.get("description") else "todo"
            fc[r] += 1
            if r == "todo":
                todo_fields.append(f"{t}.{f['name']}")
    todo_enum_vals = 0
    for e, d in enum_doc.items():
        for v in d["values"]:
            if isinstance(v, dict):
                r = v.get("review", "todo") if v.get("description") else "todo"
                ec[r] += 1
                todo_enum_vals += r == "todo"
    print("Completeness")
    print(f"  columns:     {dict(fc)}  (of {sum(fc.values())})")
    print(f"  enum values: {dict(ec)}  (of {sum(ec.values())}, TAXA excluded)")
    print(f"  enums with no description: {[e for e, d in enum_doc.items() if not d.get('description')]}")
    if args.todo:
        print("\nColumns still marked todo:")
        for x in todo_fields:
            print("  ", x)
        print("\nEnum values still marked todo:")
        for e, d in enum_doc.items():
            for v in d["values"]:
                if isinstance(v, dict) and (not v.get("description") or v.get("review", "todo") == "todo"):
                    print(f"   {e}: {v['value']}")

    if errors:
        print(f"\nDRIFT: {len(errors)} problem(s) between the YAML and the SQL")
        for e in errors:
            print("  -", e)
        return 1
    print("\nYAML matches the SQL: tables, columns, types, required flags, keys and enum values.")
    return 0


# ═════════════════════════════════════════════════════════════════════════════
# export
# ═════════════════════════════════════════════════════════════════════════════

EXPORT_DROP = {"review", "enum"}


def _export_field(f: dict, enum_doc: dict) -> dict:
    out = {k: v for k, v in f.items() if k not in EXPORT_DROP}
    if f.get("enum"):
        vals = [v if isinstance(v, str) else v["value"] for v in enum_doc[f["enum"]]["values"]]
        out.setdefault("constraints", {})["enum"] = vals
    if "provided_by" in out:
        out["providedBy"] = out.pop("provided_by")
    if "bundle_column" in out:
        out["bundleColumn"] = out.pop("bundle_column")
    if not out.get("description"):
        out.pop("description", None)
    if out.get("type") == "array":
        out.pop("example", None)  # examples show the CSV form (e.g. W01;W02), not a JSON list
    return out


def cmd_export(args) -> int:
    try:
        from frictionless import Package, Schema
    except ImportError:
        print("export needs the frictionless package:  pip install frictionless")
        return 2
    enum_doc = _load(ENUMS_YAML)
    index = _load(INDEX_YAML)
    out_dir = Path(args.out).resolve()
    (out_dir / "schemas").mkdir(parents=True, exist_ok=True)

    resources = []
    for sec in index["sections"]:
        for tname in sec["tables"]:
            y = _load(TABLES_DIR / f"{tname}.yaml")
            schema = {"fields": [_export_field(f, enum_doc) for f in y["fields"]], "primaryKey": y["primaryKey"]}
            if y.get("foreignKeys"):
                schema["foreignKeys"] = y["foreignKeys"]
            if y.get("uniqueKeys"):
                schema["uniqueKeys"] = y["uniqueKeys"]
            sch = Schema.from_descriptor(schema)  # raises if not a valid Table Schema
            desc = sch.to_descriptor()
            (out_dir / "schemas" / f"{tname}.schema.json").write_text(
                json.dumps(desc, indent=2, ensure_ascii=False), encoding="utf-8")
            resources.append({
                "name": tname, "title": y["title"], "description": y["description"],
                "path": f"data/{tname}.csv", "format": "csv", "mediatype": "text/csv",
                "schema": f"schemas/{tname}.schema.json",
                "section": sec["id"], "grain": y["grain"],
            })
    pkg = {"name": index["name"], "title": index["title"], "description": index["description"], "resources": resources}
    (out_dir / "datapackage.json").write_text(json.dumps(pkg, indent=2, ensure_ascii=False), encoding="utf-8")
    Package.from_descriptor(str(out_dir / "datapackage.json"))  # loads and resolves schema paths
    print(f"Wrote {len(resources)} schemas + datapackage.json to {out_dir}; all are valid Frictionless Table Schemas.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bootstrap", help="one-time first draft from the SQL")
    b.add_argument("--force", action="store_true")
    c = sub.add_parser("check", help="drift + completeness report")
    c.add_argument("--todo", action="store_true", help="list every column / enum value still marked todo")
    e = sub.add_parser("export", help="write Frictionless JSON")
    e.add_argument("--out", default=str(HERE / "build"))
    args = ap.parse_args()
    return {"bootstrap": cmd_bootstrap, "check": cmd_check, "export": cmd_export}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
