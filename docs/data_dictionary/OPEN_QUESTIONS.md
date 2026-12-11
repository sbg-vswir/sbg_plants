# Things found while building the dictionary

Found by comparing `schema/plants_v5_*.sql`, `api/backend/ingestion/INGESTION.md` and
`api/backend/enums_api/app/enum_config.py` on `main` (commit 1459193). None of these were changed;
they need a decision.

## Likely bugs

1. **INGESTION.md example feature would fail QA/QC.** It uses capitalised enum values (the enum
   values are lower case) and omits the required `polygon_confidence`.
2. **`raw_cosine_i`** is listed in the `spectra.csv` spec but there is no such column in `pixel`.

## Enums

3. **`CAO4` sensor** (PUUM 2019) is not in `Sensor_name`, per the NEON ingestion notes.
4. **Same name, two meanings.** `leaf_traits.units` uses enum `Trait_units`; `leaf_traits.method`
   uses `Trait_method`; `plot_veg_type` uses `VEGETATION_type`. Column names do not reveal the
   enum, so every table links to its enums.
5. `POLYGON_confidence` is not in the `enum_config.py` whitelist.

## Units and meaning not stated anywhere

6. Radiance units, reflectance scale, reflectance uncertainty meaning, `canopy_water_content`
   units, `elevation` vertical datum, `acquisition_start_time` time zone.
7. `glt_row` / `glt_column`: raw sensor indices vs map-grid indices.
8. `taxa_system`: one value, or several per campaign (schema comment asks).
9. `granule.raster_epsg`: the schema comment asks whether to remove it.
