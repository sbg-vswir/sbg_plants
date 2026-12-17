# Ingestion Pipeline

## Overview

Data is submitted as a bundle of up to 7 files. Files are validated asynchronously against the
production database, loaded into a staging schema on success, and promoted to production
after admin review and approval. If validation fails, individual files can be replaced and
re-checked without starting over.

**Every file is optional — include only what's new** (at least one file). Anything a file
references (campaign, sensor calibration, granule, plot, plot event, sample) must be in this
bundle **or already in production**; otherwise QAQC fails. So year 2 of a campaign can be a
bundle with just the new granules, plots and spectra, a traits-only bundle can add samples to
existing plots, and a `doi.csv`-only bundle can add DOIs to an existing campaign.

**Rows that already exist in production** (same natural key) are handled by the
*reuse-if-identical* rule:

| situation | result |
|---|---|
| key not in production | new row, staged and promoted |
| key in production, every column identical | warning "already in production — reused", not staged or inserted again |
| key in production, any column differs | error naming the differing columns |

This applies to campaign, sensor calibration (`sensor_campaign`), plot, plot event, sample,
leaf trait and DOI rows. Granules, plot-granule intersections and pixels must always be new —
resubmitting one is an error.

| File | Tables |
|------|--------|
| `campaign_metadata.csv` | `campaign`, `sensor_campaign` |
| `wavelengths.csv` | `sensor_campaign` (`wavelength_center`, `fwhm`) |
| `granule_metadata.csv` | `granule` |
| `plots.geojson` | `plot_shape`, `plot`, `plot_raster_intersect` |
| `traits.csv` | `insitu_plot_event`, `sample`, `leaf_traits` |
| `spectra.csv` | `pixel`, `extracted_spectra` |
| `doi.csv` | `doi` |

---

## File Specifications

### `campaign_metadata.csv`

One row per sensor calibration: campaign + sensor + `sensor_date`. The same campaign can fly the
same sensor with different calibrations — each gets its own `sensor_date` (the date the
calibration took effect) and its own bands in `wavelengths.csv`. Campaign-level fields
(`primary_funding_source`, `data_repository`, `taxa_system`) repeat across rows and must be
identical on every row of a campaign. DOIs are submitted separately in [`doi.csv`](#doicsv).

| Column | Table | Nullable | Enum |
|--------|-------|----------|------|
| `campaign_name` | `campaign` | No | |
| `primary_funding_source` | `campaign` | No | |
| `data_repository` | `campaign` | Yes | `Repository` |
| `taxa_system` | `campaign` | Yes | |
| `sensor_name` | `sensor_campaign` | No | `Sensor_name` |
| `sensor_date` | `sensor_campaign` | No | |
| `elevation_source` | `sensor_campaign` | No | `ELEVATION_source` |

**Primary key:** `(campaign_name, sensor_name, sensor_date)`

---

### `wavelengths.csv`

One row per band per sensor calibration. Bands must be in ascending order — the pipeline
assembles them positionally into `wavelength_center[]` and `fwhm[]` on `sensor_campaign`.

`(campaign_name, sensor_name, sensor_date)` must exist in `campaign_metadata.csv` in this bundle
or in `sensor_campaign` in the database. A calibration that is new (not yet in production) must
have its bands here; bands for a calibration already in production must match it exactly.

| Column | Table | Nullable |
|--------|-------|----------|
| `campaign_name` | `sensor_campaign` | No |
| `sensor_name` | `sensor_campaign` | No |
| `sensor_date` | `sensor_campaign` | No |
| `band` | `sensor_campaign` | No |
| `wavelength` | `sensor_campaign.wavelength_center` | No |
| `fwhm` | `sensor_campaign.fwhm` | No |

`band` is a 0-based integer. All bands for a given `(campaign_name, sensor_name, sensor_date)`
must be contiguous (`0, 1, 2, ..., N`) with no gaps or duplicates.

**Primary key:** `(campaign_name, sensor_name, sensor_date, band)`

---

### `granule_metadata.csv`

One row per granule. `sensor_date` says which sensor calibration the granule was processed
with; `(campaign_name, sensor_name, sensor_date)` must exist in `sensor_campaign` (from this
bundle or the database).

| Column | Nullable | Enum |
|--------|----------|------|
| `granule_id` | No | |
| `campaign_name` | No | |
| `sensor_name` | No | `Sensor_name` |
| `sensor_date` | No | |
| `acquisition_date` | No | |
| `acquisition_start_time` | No | |
| `cloudy_conditions` | No | `CLOUD_conditions` |
| `cloud_type` | No | `CLOUD_type` |
| `gsd` | No | |
| `raster_epsg` | No | |
| `flightline_id` | Yes | |
| `granule_rad_url` | Yes | |
| `granule_refl_url` | Yes | |

**Primary key:** `granule_id`

---

### `plots.geojson`

A GeoJSON FeatureCollection in EPSG:4326. Each feature represents one plot-granule
intersection. Accepted geometry types are **Point** and **Polygon**.

**Processing steps per feature:**
1. Geometry → `plot_shape`, returns `plot_shape_id`
2. `(plot_name, campaign_name, site_id, plot_method)` → `plot`, returns `plot_id`
3. `(plot_id, granule_id, plot_shape_id, intersection fields)` → `plot_raster_intersect`

**Required feature properties:**

| Property | Table | Nullable | Enum |
|----------|-------|----------|------|
| `plot_name` | `plot` | No | |
| `campaign_name` | `plot` | No | |
| `site_id` | `plot` | No | |
| `plot_method` | `plot` | Yes | `PLOT_method` |
| `granule_id` | `plot_raster_intersect` | No | |
| `extraction_method` | `plot_raster_intersect` | No | `EXTRACTION_method` |
| `delineation_method` | `plot_raster_intersect` | No | `DELINEATION_method` |
| `shape_aligned_to_granule` | `plot_raster_intersect` | No | |
| `polygon_confidence` | `plot_raster_intersect` | No | `POLYGON_confidence` |

`granule_id` must exist in `granule_metadata.csv` in this bundle or in `granule` in the database.

**Example feature:**
```json
{
  "type": "Feature",
  "geometry": {
    "type": "Polygon",
    "coordinates": [[[-119.1, 37.5], [-119.1, 37.51], [-119.09, 37.51], [-119.09, 37.5], [-119.1, 37.5]]]
  },
  "properties": {
    "plot_name": "PLOT_001",
    "campaign_name": "SHIFT",
    "site_id": "ID",
    "plot_method": "plot",
    "granule_id": "ang20230601t180000",
    "extraction_method": "internal centroids",
    "delineation_method": "in field",
    "shape_aligned_to_granule": true,
    "polygon_confidence": "high"
  }
}
```

---

### `traits.csv`

Each row represents a sample and, optionally, a trait measurement. Multiple rows
may represent the same sample when the sample has multiple trait measurements.

A sample may also be included without any trait measurements. In this case,
`trait`, `value`, `method`, `handling`, and `units` must all be blank.

`(plot_name, campaign_name)` resolves `plot_id` — the plot must exist in
`plots.geojson` in this bundle or in `plot` in the database.

**Processing steps:**

1. Resolve `plot_id` from `(plot_name, campaign_name)`
2. `(plot_id, collection_date, plot event fields)` → `insitu_plot_event`
3. `(plot_id, collection_date, sample fields)` → `sample`
4. `(plot_id, collection_date, sample_name, trait fields)` → `leaf_traits`
   when trait fields are provided

| Column | Table | Nullable | Enum |
|---|---|---|---|
| `plot_name` | *(resolve `plot_id`)* | No | |
| `campaign_name` | *(resolve `plot_id`)* | No | |
| `collection_date` | `insitu_plot_event`, `sample`, `leaf_traits` | No | |
| `plot_veg_type` | `insitu_plot_event` | No | `VEGETATION_type` |
| `subplot_cover_method` | `insitu_plot_event` | No | `SUBPLOT_cover_method` |
| `floristic_survey` | `insitu_plot_event` | No | |
| `sample_name` | `sample`, `leaf_traits` | No | |
| `taxa` | `sample` | No | `TAXA` |
| `veg_or_cover_type` | `sample` | No | `VEG_or_cover_type` |
| `phenophase` | `sample` | No | `PHENOPHASE` |
| `sample_fc_class` | `sample` | No | `FRACTIONAL_class` |
| `sample_fc_percent` | `sample` | No | |
| `plant_status` | `sample` | No | `PLANT_status` |
| `canopy_position` | `sample` | No | `CANOPY_position` |
| `trait` | `leaf_traits` | Yes* | `Trait` |
| `value` | `leaf_traits` | Yes* | |
| `method` | `leaf_traits` | Yes* | `Trait_method` |
| `handling` | `leaf_traits` | Yes* | `Sample_handling` |
| `units` | `leaf_traits` | Yes* | `Trait_units` |
| `error` | `leaf_traits` | Yes | |
| `error_type` | `leaf_traits` | Yes | `Error_type` |

\* `trait`, `value`, `method`, `handling`, and `units` must either **all be
populated or all be blank**. This allows a sample to be included without any
trait measurements, but does not allow partially populated trait records.

**Uniqueness:**

The logical uniqueness of a trait record is:

`(sample_name, plot_name, collection_date, trait, method, handling, units)`

`value` is not part of the uniqueness check. The same trait may occur more than
once for a sample when `method`, `handling`, or `units` differ.

**Database primary key:**

`trait_id` is the database primary key and is auto-generated during ingestion.
It must **not** be included in `traits.csv`.

**Validation requirements:**

- `error_type` is required whenever `error` is provided.
- `plot_name` and `campaign_name` are used to resolve the database `plot_id`;
  `plot_id` does not need to be included in the CSV.

---

### `spectra.csv`

One row per pixel. Band columns are positional integers using 0-based indexing (`0, 1, 2, ...`).
The number of band columns must match `wavelength_center` length of the pixel's **granule's**
sensor calibration `(campaign_name, sensor_name, sensor_date)`. The row's `campaign_name` /
`sensor_name` must match its granule's.

`(plot_name, campaign_name)` resolves `plot_id`. The `(plot_id, granule_id)` combination must
exist in `plot_raster_intersect` (from this bundle or the database).

**Processing steps:**
1. Resolve `plot_id` from `(plot_name, campaign_name)`
2. Verify `(plot_id, granule_id)` exists in `plot_raster_intersect`
3. Geometry and angle fields → `pixel`, returns `pixel_id`
4. Band columns assembled as `FLOAT4[]` → `extracted_spectra.radiance`

| Column | Table | Nullable |
|--------|-------|----------|
| `plot_name` | *(resolve plot_id)* | No |
| `campaign_name` | *(resolve plot_id)* | No |
| `sensor_name` | *(must match the granule)* | No |
| `granule_id` | `pixel` | No |
| `glt_row` | `pixel` | No |
| `glt_column` | `pixel` | No |
| `lon` | `pixel` | No |
| `lat` | `pixel` | No |
| `elevation` | `pixel` | No |
| `shade_mask` | `pixel` | Yes |
| `path_length` | `pixel` | No |
| `to_sensor_azimuth` | `pixel` | No |
| `to_sensor_zenith` | `pixel` | No |
| `to_sun_azimuth` | `pixel` | No |
| `to_sun_zenith` | `pixel` | No |
| `solar_phase` | `pixel` | No |
| `slope` | `pixel` | No |
| `aspect` | `pixel` | No |
| `utc_time` | `pixel` | No |
| `cosine_i` | `pixel` | No |
| `raw_cosine_i` | `pixel` | Yes |
| `0, 1, ... N` | `extracted_spectra.radiance` | No |

**Primary key:** `(campaign_name, plot_name, granule_id, glt_row, glt_column)`

---

### `doi.csv`

One row per DOI per thing it covers. Each row is a rule: "cite this DOI when the query results
contain X". `role` says what part of the data the DOI covers, and the scope columns narrow it to
part of the campaign. **A blank scope column means the whole campaign** (all sensors, all plot
methods, all sites). The same DOI can appear on several rows. If a campaign has no DOIs, submit
the file with only the header row.

| Column | Nullable | Enum | Notes |
|--------|----------|------|-------|
| `campaign_name` | No | `CAMPAIGN_name` | Must be in this bundle's `campaign_metadata.csv` or already in production |
| `doi` | No | | Bare DOI, e.g. `10.3334/ORNLDAAC/1234` — no `https://doi.org/` or `doi:` prefix |
| `citation_text` | Yes | | Full citation, only for a DOI that can't be looked up online |
| `role` | No | `DOI_role` | See the table below |
| `sensor_name` | Yes | `Sensor_name` | Covers every `sensor_date` of that sensor |
| `plot_method` | Yes | `PLOT_method` | |
| `trait` | Yes | `Trait` | |
| `trait_method` | Yes | `Trait_method` | Matches the `method` column in `traits.csv` |
| `site_ids` | Yes | | `;`-separated list of `site_id` values from `plots.geojson`, e.g. `W01;W02;W03` |

**Which scope columns each role allows** ("—" = must be blank):

| role | sensor_name | plot_method | trait | trait_method | site_ids |
|------|-------------|-------------|-------|--------------|----------|
| `campaign_overview` | — | — | — | — | — |
| `plot_information` | — | — | — | — | optional |
| `plot_shapes` | — | — | — | — | optional |
| `radiance_dataset` | optional | — | — | — | — |
| `pixel_shade_mask` | optional | — | — | — | — |
| `plot_method` | — | optional | — | — | — |
| `trait_method` | — | — | **required** | **required** | — |
| `trait_data` | — | — | **required** | optional | — |

`trait_data` cites who produced the measurements; `trait_method` cites how they were made. A
trait can have either, both or neither. Use `site_ids` when different sites' plots are published
under different DOIs (e.g. a wetland team and a terrestrial team).

**Example:**
```csv
campaign_name,doi,citation_text,role,sensor_name,plot_method,trait,trait_method,site_ids
SHIFT,10.1234/shift,,campaign_overview,,,,,
SHIFT,10.1234/aviris,,radiance_dataset,AVIRIS-NG,,,,
SHIFT,10.1234/n-method,,trait_method,,,nitrogen,chemical analysis,
SHIFT,10.1234/wetland-plots,,plot_information,,,,,W01;W02;W03
SHIFT,10.1234/terrestrial-plots,,plot_information,,,,,T01;T02;T03
```

**Primary key:** `(campaign_name, lower(doi), role, sensor_name, plot_method, trait, trait_method, site_ids)`

---

## Processing Order

Files are validated and staged in strict dependency order. Rows found already in production
(reused) are skipped at every step.

```
1. campaign_metadata.csv
       campaign
       sensor_campaign  (elevation_source; wavelength_center/fwhm from step 2)

2. wavelengths.csv
       sensor_campaign  (populates wavelength_center[] and fwhm[])

3. granule_metadata.csv
       granule

4. plots.geojson  (one feature per plot-granule intersection)
       plot_shape             → plot_shape_id per feature
       plot                   → new plots only; existing plots keep their production plot_id
       plot_raster_intersect  ← plot_id + plot_shape_id

       plot lookup: (campaign_name, plot_name) → plot_id, from this batch's new plots
                    + production plots
                    |                          |
                    v                          v
5. traits.csv                       6. spectra.csv
       insitu_plot_event                    pixel  → pixel_id per row
       sample                               extracted_spectra  ← pixel_id
       leaf_traits
```

`doi.csv` is loaded right after `campaign` (step 1).

**IDs.** Staged `plot_id`, `plot_shape_id` and `pixel_id` come from the **production**
sequences, so a staged row already has the id it keeps in production, and a staged child row
(trait, intersect, pixel) can point at a plot that is new in this batch or already in
production. Promotion is a straight `INSERT … SELECT` per table — nothing is remapped. A child
row whose plot can't be resolved stops the staging load with an error (it is never silently
dropped).

**Two batches staged at the same time** can't see each other in QAQC. If both add the same new
row (e.g. the same new plot), the second promotion fails with "added to production by another
batch since this one passed QAQC — recheck the batch"; a recheck then reuses that row.

---

## QAQC Checks

All checks run for every file before any data is written. All errors are collected into a
single report — the pipeline does not stop at the first failing file.

### Universal checks (every CSV file)

| Check | Detail |
|-------|--------|
| Required columns present | All non-nullable columns must exist as headers. If any are missing, remaining checks for that file are skipped |
| No missing values | No blank or null cells in required columns |
| Values castable to correct type | float, int, bool, date (`YYYY-MM-DD`), time (`HH:MM:SS`) |
| Enum values valid | Values in enum columns must be in the set loaded from the database at runtime |
| No duplicate rows | Rows that would violate the file's primary key |
| No unexpected columns | Columns not declared in the file spec produce a warning and will not be ingested |

### `campaign_metadata.csv`

| Check | Detail |
|-------|--------|
| Campaign columns consistent | Every row of a campaign must carry the same `primary_funding_source`, `data_repository`, `taxa_system` |
| Existing campaign | Reuse-if-identical against production `campaign` |
| Existing sensor calibration | Reuse-if-identical on `elevation_source` against production `sensor_campaign` (wavelengths are compared in `wavelengths.csv`) |
| New calibration has wavelengths | A `(campaign_name, sensor_name, sensor_date)` not in production must have its bands in `wavelengths.csv` |

### `wavelengths.csv`

| Check | Detail |
|-------|--------|
| `(campaign_name, sensor_name, sensor_date)` resolves | Must exist in this bundle or in production `sensor_campaign` |
| Band indices 0-based contiguous | For each calibration: sorted bands must equal `[0, 1, ..., N]` with no gaps |
| Wavelengths monotonically increasing | Wavelength values must be strictly ascending when sorted by band |
| Wavelength range | All wavelength values must be within 350–2600 nm. Values outside this range almost certainly indicate the wrong unit (µm instead of nm) or corrupted data |
| FWHM range | All fwhm values must be within 0.1–100 nm. Catches the µm/nm unit mistake (e.g. `0.01` when `10 nm` was intended). FWHM is not checked for monotonicity — it commonly varies non-monotonically across a sensor's spectral range |
| Matches production | Bands for a calibration already in production must be identical to it — a new calibration needs a new `sensor_date` |

### `granule_metadata.csv`

| Check | Detail |
|-------|--------|
| `(campaign_name, sensor_name, sensor_date)` resolves | Must exist in this bundle or in production `sensor_campaign` |
| `sensor_date` not after `acquisition_date` (warning) | A granule should use a calibration that existed when it was flown |
| `granule_id` not already in database | Must not already exist in production `granule` |

### `plots.geojson`

| Check | Detail |
|-------|--------|
| Valid FeatureCollection | Must be a GeoJSON FeatureCollection with at least one feature |
| All geometries are Points or Polygons | Other geometry types are rejected |
| Coordinates within WGS84 bounds | lon −180..180, lat −90..90 |
| Polygons topologically valid | Checked via Shapely. `make_valid` is attempted before failing |
| Polygon area > 0 | Degenerate zero-area polygons rejected |
| Required properties present | All required properties must be non-null |
| Enum property values valid | `campaign_name`, `extraction_method`, `delineation_method`, `plot_method`, `polygon_confidence` |
| `granule_id` resolves | Must exist in this bundle or in production `granule` |
| `(campaign_name, plot_name, granule_id)` unique within file | No two features in this submission may share the same plot-granule intersection |
| `(campaign_name, plot_name, granule_id)` unique in database | Must not already exist in production `plot_raster_intersect` |
| Existing plot | Reuse-if-identical on `site_id`, `plot_method` against production `plot` — a new granule over an existing plot reuses it |

### `traits.csv`

| Check | Detail |
|---|---|
| `(campaign_name, plot_name)` resolves | Must exist in this bundle or in production `plot` |
| `error_type` required when `error` is set | If `error` has a value, `error_type` must also be present |
| Trait fields are all populated or all blank | `trait`, `value`, `method`, `handling`, and `units` must either all be populated or all be blank. This allows samples with no trait measurements. |
| Existing plot event | Reuse-if-identical on `(campaign_name, plot_name, collection_date)` against production `insitu_plot_event` |
| Existing sample | Reuse-if-identical on `(campaign_name, plot_name, collection_date, sample_name)` against production `sample` |
| Existing leaf trait | Reuse-if-identical on `(campaign_name, plot_name, collection_date, sample_name, trait, method, handling, units)` (the production `leaf_traits_unique` key), comparing `value`, `error`, `error_type` |
| Trait record is not duplicated | `(sample_name, plot_name, collection_date, trait, method, handling, units)` must be unique within `traits.csv` |

### `spectra.csv`

| Check | Detail |
|-------|--------|
| `(campaign_name, plot_name)` resolves | Must exist in this bundle or in production `plot` |
| `(campaign_name, plot_name, granule_id)` in `plot_raster_intersect` | The plot-granule intersection must exist in this bundle or in production |
| Band columns 0-based contiguous | Sorted integer headers must equal `[0, 1, ..., N]` |
| Granule sensor matches | The row's `campaign_name` / `sensor_name` must match its granule's |
| Band count matches wavelength count | Number of band columns must equal the band count of the granule's calibration `(campaign_name, sensor_name, sensor_date)` |
| No duplicate pixels within file | `(campaign_name, plot_name, granule_id, glt_row, glt_column)` must be unique |
| No existing pixels in database | Same key must not already exist in production `pixel` |
| Pixel coordinates within WGS84 bounds | `lon`/`lat` must be within −180..180 and −90..90. Out-of-bounds coordinates are a blocking error |
| Pixel footprint intersects plot shape | A GSD × GSD square centred on the pixel centroid (`lon`/`lat`) must intersect the plot polygon. Matches rioxarray `all_touched=True` semantics — edge pixels whose footprint overlaps the boundary are accepted. Falls back to a centroid-only check if GSD is unknown. Pixels outside the plot are a **warning**, reported as a bucketed summary by distance from the boundary (< 1 m, 1–10 m, 10–100 m, > 100 m) |

### `doi.csv`

| Check | Detail |
|-------|--------|
| DOI format | `doi` must be a bare DOI matching `10.<4–9 digits>/...` |
| Scope columns match the role | Required scope columns are set and any scope column the role doesn't allow is blank (see the role table under the file spec) |
| No duplicate DOI rows | `(campaign_name, doi, role, scopes)` must be unique. DOIs compare case-insensitively and `site_ids` lists compare after sorting |
| `campaign_name` exists | Must be in this bundle's `campaign_metadata.csv` or in production |
| Scopes exist | Each `sensor_name`, `plot_method`, `site_ids` entry and `trait` (+ `trait_method`) must exist for that campaign in this bundle or in production |
| Existing DOI row | Reuse-if-identical on the `doi_unique` key, comparing `citation_text` |
| Site coverage (warning) | If a campaign's `plot_information` / `plot_shapes` DOIs all use `site_ids`, each plot site in this bundle not listed in any of them produces a warning |

`site_ids` is normalized during QAQC (trimmed, deduplicated and sorted) before it is staged.

### Cross-file checks

Runs last, after all per-file checks, whenever `traits.csv` is in the bundle. All checks in
this section produce **warnings only** — none block ingestion. Checks that compare two files are
skipped when the other file isn't in the bundle.

| Check | Detail |
|-------|--------|
| Plots with no traits | Each `(campaign_name, plot_name)` in `plots.geojson` that has no rows in `traits.csv` produces a warning. One warning per plot |
| Traits with no granule coverage | Each unique `(campaign_name, plot_name)` in `traits.csv` that has no matching feature in `plots.geojson` and isn't already in production produces a warning. One warning per pair |
| Sample trait count below bundle mode | Groups `traits.csv` by `(campaign_name, plot_name, collection_date, sample_name)` and counts non-blank `trait` values per group. Warns for any sample whose count is below the bundle mode |
| Samples with no trait measurements | Each sample group where every `trait` value is blank/null produces a warning. A bundle-level summary warning is also appended: "N of M samples in this bundle have no trait measurements" |

---

## Adding a New Check

Each bundle file has its own check module in `qaqc/app/checks/`. A check module is a plain
Python file with one public function and any number of private helper functions below it.

**1. Add a helper to `universal.py` if the logic is reusable across files:**

```python
# universal.py
def check_my_new_rule(df: pd.DataFrame, file_name: str) -> list[dict]:
    """One sentence describing what this checks."""
    errors = []
    for idx, row in df.iterrows():
        if <condition>:
            errors.append({
                "file": file_name, "row": idx + 2,
                "column": "column_name", "message": "human-readable description",
            })
    return errors
```

**2. Add a private function to the relevant check module and call it from `check()`:**

```python
# traits.py
def check(context: CheckContext) -> CheckResult:
    df = context.data["traits"]
    errors, warnings = run_mechanical_checks(df, context.enums, CONFIG)
    errors += _check_plot_fk(df, context)
    errors += _check_error_type_conditional(df)
    errors += _check_my_new_rule(df)           # ← add one line here
    return CheckResult("traits", len(df), errors, warnings)

def _check_my_new_rule(df: pd.DataFrame) -> list[dict]:
    """One sentence describing what this checks."""
    ...
```

**3. To add a check for an entirely new bundle file:**

1. Create `checks/config/<file_name>.json` declaring `required_cols`, `nullable_cols`,
   `enum_cols`, `type_cols`, `pk_cols`
2. Create `checks/<file_name>.py` with a `check(context) -> CheckResult` function
3. Add it to `CHECKS` in `checks/runner.py`

The docstring at the top of each check file lists every check that runs in plain English —
keep it up to date when adding checks.

---

## Enum Values

Enum types are defined in `schema/plants_v5_types.sql` and loaded from the database at
runtime by the QAQC Lambda (`db.py:load_enums`). The database is the single source of truth
for valid enum values — adding a new sensor name or taxa to the DB automatically makes it
valid in the next QAQC run.

Because enum types are defined at the database level they are shared between the
`vswir_plants` and `vswir_plants_staging` schemas. A single `ALTER TYPE` statement covers
both — there is no separate staging step for enums, and promotion does not touch enum types.

### Adding new enum values

Use `schema/add_enum_values.py`. The script takes a YAML file and a Secrets Manager ARN,
connects directly to the database, and runs `ALTER TYPE ... ADD VALUE IF NOT EXISTS` for
each declared value. It is idempotent — values that already exist are skipped.

```bash
# 1. Create a YAML file declaring the values to add
cat > new_values.yaml << 'EOF'
Sensor_name:
  - "AVIRIS-5"
TAXA:
  - "Quercus robur"
EOF

# 2. Dry run first to see what would be added
python schema/add_enum_values.py new_values.yaml \
  --secret-arn <secret-arn> \
  --dry-run

# 3. Apply
python schema/add_enum_values.py new_values.yaml \
  --secret-arn <secret-arn>
```

**Important notes:**
- PostgreSQL only supports adding enum values, not removing or renaming them. Renaming
  requires recreating the type — that is a manual migration.
- New values are appended to the end of the sort order.
- The QAQC Lambda caches enum values per warm container. After adding new values, a Lambda
  cold start (redeploy or function update) is needed to pick them up immediately.
- `viewConfig.js` in the frontend contains a hardcoded copy of enum values used for query
  filter dropdowns. Update it manually after adding new values.

---

## Pipeline Architecture

```
React Admin Page (superadmins Cognito group only)
  - Upload panel: file inputs for each bundle file (any subset, at least one), submit button
  - Batch list: status, QAQC report, approve/reject buttons
  - QAQC_FAIL batches: per-file replace panel + Recheck Bundle button
         |
         v
POST /ingest  (API Gateway → Ingest Trigger Lambda)
         |
         v
Ingest Trigger Lambda
  - Validates superadmins Cognito group
  - Assigns batch_id (UUID)
  - Reads file slot definitions from S3 (ingestion/bundle_config.json)
  - Generates presigned S3 PUT URLs — client uploads files directly to S3
  - Writes DynamoDB record: status=PENDING
  - Invokes QAQC Lambda asynchronously (fire and forget)
  - Returns { batch_id, uploaded_by, uploaded_at } immediately
         |
         v  (async Lambda invoke)
QAQC Lambda
  - Updates DynamoDB: status=QAQC_RUNNING, increments run_count, sets last_checked_at
  - Downloads the files that were uploaded (a missing slot = not provided)
  - Loads enum values from production DB
  - Loads production reference sets (key sets + full rows for the reuse-if-identical rule)
  - Runs the checks for the provided files in dependency order, collecting ALL errors;
    a file that wasn't provided is reported as "not provided"
  - Writes full qaqc_report.json to S3
  - If errors: updates DynamoDB status=QAQC_FAIL with summary + S3 report key
  - If pass: loads the new (not reused) rows into vswir_plants_staging
  - Updates DynamoDB: status=QAQC_PASS with row counts + S3 report key
         |
         v  (UI polls for status, admin reviews QAQC report)
         |
         +--[QAQC_FAIL]--> Admin reviews structured error list in UI
         |                   - Errors show file, row number, column, and message
         |                   - Fix files locally and re-upload per-slot
         |                   - Click "Recheck Bundle" → resets to PENDING → re-runs QAQC
         |
POST /ingest/{batch_id}/approve  or  POST /ingest/{batch_id}/reject
         |
         +--[approve]--> Promotion Lambda
         |                 - Copies staging → production in dependency order (INSERT … SELECT, ids kept)
         |                 - Refreshes materialized view (plot_pixels_mv)
         |                 - Deletes staging rows for this batch_id
         |                 - Updates DynamoDB: status=PROMOTED
         |
         +--[reject]---> Rejection Lambda
                           - Deletes staging rows for this batch_id
                           - Updates DynamoDB: status=REJECTED
```

---

## API Routes

| Method | Path | Lambda | Auth |
|--------|------|--------|------|
| `GET`  | `/ingest/config` | Ingest Trigger | superadmins |
| `POST` | `/ingest/upload-urls` | Ingest Trigger | superadmins |
| `GET`  | `/ingest` | Ingest Trigger | superadmins |
| `GET`  | `/ingest/{batch_id}` | Ingest Trigger | superadmins |
| `GET`  | `/ingest/{batch_id}/file/{slot}/upload-url` | Ingest Trigger | superadmins |
| `POST` | `/ingest` | Ingest Trigger | superadmins |
| `POST` | `/ingest/{batch_id}/recheck` | Ingest Trigger | superadmins |
| `POST` | `/ingest/{batch_id}/approve` | Promotion | superadmins |
| `POST` | `/ingest/{batch_id}/reject` | Rejection | superadmins |

---

## DynamoDB Record

Batches are stored in the `vswir-plants-export-jobs` table with `job_type = ingestion_batch`.

```json
{
  "job_id":              "uuid (batch_id)",
  "job_type":            "ingestion_batch",
  "status":              "PENDING | QAQC_RUNNING | QAQC_PASS | QAQC_FAIL | PROMOTED | REJECTED",
  "uploaded_by":         "cognito username",
  "uploaded_at":         "2026-04-03T00:00:00+00:00",
  "created_at":          "2026-04-03T00:00:00+00:00",
  "run_count":           2,
  "last_checked_at":     "2026-04-03T12:30:00+00:00",
  "files":               ["campaign_metadata", "wavelengths", "..."],   // slots provided
  "qaqc_report": {
    "campaign_metadata": { "passed": true,  "row_count": 4 },
    "spectra":           { "passed": false, "row_count": 15420 }
  },
  "qaqc_report_s3_key":  "ingestion/{batch_id}/qaqc_report.json",
  "promoted_at":         "2026-04-03T01:00:00+00:00"
}
```

`qaqc_report` in DynamoDB is a lightweight pass/fail + row count summary. The full structured
error and warning detail is stored in S3 at `qaqc_report_s3_key`. `GET /ingest/{batch_id}`
returns a presigned URL for the full report.

**Status lifecycle:**
```
PENDING → QAQC_RUNNING → QAQC_PASS → PROMOTED
                       ↘ QAQC_FAIL → (files replaced + recheck) → PENDING → ...

Any non-PROMOTED status → REJECTED
```

---

## Bundle Config

File slot definitions live in S3 so adding a new file to the bundle requires only an S3
update — no code deploy.

**S3 path:** `s3://vswir-plants-config/ingestion/bundle_config.json`
**Local copy (for reference):** `api/backend/ingestion/bundle_config.json`

```json
{
  "file_slots": {
    "campaign_metadata": ".csv",
    "wavelengths":        ".csv",
    "granule_metadata":   ".csv",
    "plots":              ".geojson",
    "traits":             ".csv",
    "spectra":            ".csv",
    "doi":                ".csv"
  }
}
```

Both the Ingest Trigger Lambda and the frontend read this config at runtime. The frontend
falls back to hardcoded defaults if the config endpoint fails.

---

## Code Structure

```
api/backend/ingestion/
  bundle_config.json             — file slot definitions (also in S3; local copy for reference)

  ingest_trigger/
    app/
      main.py                    — router: auth → route → handler
      auth.py                    — Cognito token validation
      multipart.py               — multipart/form-data body parsing
      store.py                   — S3 presigned URLs, DynamoDB reads/writes, Lambda invoke
    Dockerfile
    requirements.txt

  qaqc/
    app/
      main.py                    — handler + orchestration
      s3_files.py                — file download, parsing, report writing
      dynamo.py                  — DynamoDB status updates (run_count, last_checked_at)
      db.py                      — database connection + enum loader (cached per container)
      db_refs.py                 — production reference set loaders
      staging.py                 — bulk inserts into vswir_plants_staging
        checks/
          types.py                 — CheckContext, CheckResult dataclasses
          universal.py             — shared check functions + load_config + run_mechanical_checks
          runner.py                — ordered check execution; register new checks here
          campaign.py
          wavelengths.py
          granule.py
          plots.py
          traits.py
          spectra.py
          doi.py
          cross_file.py            — cross-file data quality warnings (runs last)
          config/                  — per-file JSON schemas (required_cols, enums, pk_cols, ...)
          campaign_metadata.json
          wavelengths.json
          granule_metadata.json
          plots.json
          traits.json
          spectra.json
          doi.json
    Dockerfile
    requirements.txt

  promotion/
    app/
      main.py                    — handler: auth → validate → promote → mark done
      promote.py                 — staging → production transaction (INSERT … SELECT per table)
    Dockerfile
    requirements.txt

  rejection/
    app/
      main.py                    — handler: auth → validate → delete staging → mark rejected
    requirements.txt

schema/
  plants_v5_types.sql            — PostgreSQL enum type definitions
  plants_v5_tables.sql           — production schema
  plants_v5_staging_tables.sql   — staging schema (mirrors production + batch_id; ids from production sequences)
  plants_v5_staging_views.sql    — staging views (staged rows joined to staging ∪ production parents)
  plants_v5_views.sql            — production views
  add_enum_values.py             — CLI tool for appending new enum values
```

