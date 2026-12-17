-- ===========================================================================
-- Synthetic data at NEON staging scale, for the performance tests only.
-- Loaded into its own database container (never alongside fixtures.sql).
--
-- Shape of the real staging data on 2026-12-16, which this mirrors:
--   3 batches, ~3,900 plots, ~9,800 plot shapes / plot-granule links,
--   ~1,100 granules, ~123,000 pixels, ~5,100 samples, ~67,000 traits,
--   one 420-plot campaign (East River 2018) inside a larger one.
--   Sample names are near-unique and collection dates spread over years, as
--   in NEON: that is what makes Postgres misestimate the trait join (the
--   30 s citations lookup on 2026-12-16), so keep it that way.
--
-- Values are synthetic; only the sizes and the join structure matter here.
-- ===========================================================================
SET search_path = vswir_plants_staging, public;

-- batches b = 1..3, plots i = 0..1299 per batch, plot_id = 10000 + b*2000 + i
CREATE TEMP TABLE p AS
SELECT b, i, 10000 + b * 2000 + i AS plot_id, 'scale-batch-' || b AS batch_id,
       CASE WHEN i < 140 THEN 'East River 2018' ELSE 'NEON' END AS campaign_name,
       -106.9 + (i % 100) * 0.001 AS lon0, 38.9 + (i / 100) * 0.001 + b * 0.05 AS lat0
FROM generate_series(1, 3) b, generate_series(0, 1299) i;

INSERT INTO granule (granule_id, campaign_name, sensor_name, sensor_date, acquisition_start_time, acquisition_date,
                     cloudy_conditions, cloud_type, gsd, raster_epsg, batch_id)
SELECT 'SG' || b || '_' || g, CASE WHEN g < 40 THEN 'East River 2018' ELSE 'NEON' END,
       (ARRAY['NEON AIS 1', 'NEON AIS 2', 'NEON AIS 3'])[1 + g % 3]::vswir_plants."Sensor_name",
       '2019-01-01', make_time(14 + g % 5, (g * 7) % 60, 0), DATE '2019-06-01' + (g % 60),
       'less than 10%', 'cumulus', 1.0, 32613, 'scale-batch-' || b
FROM generate_series(1, 3) b, generate_series(0, 374) g;

INSERT INTO plot (plot_id, campaign_name, site_id, plot_name, plot_method, batch_id)
SELECT plot_id, campaign_name, 'SITE' || (i % 20), 'P' || b || '_' || i, 'plot', batch_id FROM p;

-- each plot on 2 or 3 granules, one shape per plot-granule link
CREATE TEMP TABLE link AS
SELECT p.*, k, 'SG' || b || '_' || ((i * 7 + k * 131) % 375 +
       CASE WHEN p.campaign_name = 'East River 2018' THEN 0 ELSE 0 END) AS granule_id,
       p.plot_id * 10 + k AS plot_shape_id
FROM p, generate_series(0, 2) k
WHERE k < 2 + (i % 2);

INSERT INTO plot_shape (plot_shape_id, geom, batch_id)
SELECT plot_shape_id,
       ST_MakeEnvelope(lon0 + k * 0.00001, lat0, lon0 + 0.0002 + k * 0.00001, lat0 + 0.0002, 4326), batch_id
FROM link;

INSERT INTO plot_raster_intersect (plot_id, granule_id, plot_shape_id, extraction_method, delineation_method,
                                   shape_aligned_to_granule, polygon_confidence, batch_id)
SELECT plot_id, granule_id, plot_shape_id, 'internal centroids', 'in field', true, 'high', batch_id FROM link;

-- 5..20 pixels per plot-granule link (~12.5 on average)
INSERT INTO pixel (pixel_id, plot_id, granule_id, glt_row, glt_column, shade_mask, path_length,
                   to_sensor_azimuth, to_sensor_zenith, to_sun_azimuth, to_sun_zenith, solar_phase,
                   slope, aspect, utc_time, cosine_i, lon, lat, elevation, batch_id)
SELECT 1000000 + row_number() OVER (), plot_id, granule_id, 19000 + n, 300 + k, n % 7 = 0, 5000, 90, 5, 180, 30, 35,
       10, 180, 15.0, 0.8, lon0 + 0.00005 + (n % 4) * 0.00002, lat0 + 0.00005 + (n / 4) * 0.00002, 3000, batch_id
FROM link, generate_series(0, 19) n
WHERE n < 5 + (i + k) % 16;

INSERT INTO extracted_spectra (pixel_id, radiance, batch_id)
SELECT pixel_id, ARRAY[1.0, 2.0, 3.0]::float4[], batch_id FROM pixel WHERE batch_id LIKE 'scale-batch-%';

INSERT INTO insitu_plot_event (plot_id, collection_date, plot_veg_type, subplot_cover_method, floristic_survey, batch_id)
SELECT plot_id, DATE '2016-01-01' + (plot_id % 900), 'tree', 'N/A', false, batch_id FROM p;

-- 1 sample per plot, a second for every third plot (~5,200)
CREATE TEMP TABLE s AS
SELECT p.*, 'NEON.PLA.' || plot_id || '.' || j AS sample_name FROM p, generate_series(1, 2) j WHERE j = 1 OR i % 3 = 0;

INSERT INTO sample (collection_date, plot_id, sample_name, taxa, veg_or_cover_type, phenophase,
                    sample_fc_class, sample_fc_percent, plant_status, canopy_position, batch_id)
SELECT DATE '2016-01-01' + (plot_id % 900), plot_id, sample_name, 'Alnus incana', 'broadleaf', 'leaves fully expanded',
       'pv', 50, 'flowering', 'full sun', batch_id FROM s;

-- 13 traits per sample (~67,000)
INSERT INTO leaf_traits (sample_name, plot_id, collection_date, trait, value, method, handling, units, batch_id)
SELECT sample_name, plot_id, DATE '2016-01-01' + (plot_id % 900), (enum_range(NULL::vswir_plants."Trait"))[t],
       1 + (plot_id % 50) / 10.0, 'chemical analysis', 'oven dried', 'concentration in percent dry mass', batch_id
FROM s, generate_series(1, 13) t;

INSERT INTO doi (campaign_name, doi, citation_text, role, sensor_name, plot_method, trait_method, trait, site_ids, batch_id)
SELECT c, '10.1000/' || replace(lower(c), ' ', '-') || '-' || r, c || ' ' || r, r::vswir_plants."DOI_role",
       CASE WHEN r = 'radiance_dataset' THEN 'NEON AIS 1'::vswir_plants."Sensor_name" END,
       CASE WHEN r = 'plot_method' THEN 'plot'::vswir_plants."PLOT_method" END,
       CASE WHEN r = 'trait_method' THEN 'chemical analysis'::vswir_plants."Trait_method" END,
       CASE WHEN r IN ('trait_method', 'trait_data') THEN (enum_range(NULL::vswir_plants."Trait"))[1] END,
       CASE WHEN r = 'plot_shapes' THEN ARRAY['SITE1'] END,
       'scale-batch-1'
FROM unnest(ARRAY['NEON', 'East River 2018']) c,
     unnest(ARRAY['campaign_overview', 'radiance_dataset', 'plot_shapes', 'plot_method', 'trait_method', 'trait_data']) r;

-- ---------------------------------------------------------------------------
-- Production data, so the staging views (which also read production) see
-- realistic sizes there too: 2,000 SHIFT plots, ~3,300 samples, ~43,000 traits.
-- ---------------------------------------------------------------------------
INSERT INTO vswir_plants.campaign (campaign_name, primary_funding_source) VALUES ('SHIFT', 'NASA');

INSERT INTO vswir_plants.plot (plot_id, campaign_name, site_id, plot_name, plot_method)
SELECT i, 'SHIFT', 'S' || (i % 30), 'SH' || i, 'individual' FROM generate_series(1, 2000) i;

INSERT INTO vswir_plants.insitu_plot_event (plot_id, collection_date, plot_veg_type, subplot_cover_method, floristic_survey)
SELECT i, DATE '2022-02-01' + (i % 120), 'tree', 'N/A', false FROM generate_series(1, 2000) i;

INSERT INTO vswir_plants.sample (collection_date, plot_id, sample_name, taxa, veg_or_cover_type, phenophase,
                                 sample_fc_class, sample_fc_percent, plant_status, canopy_position)
SELECT DATE '2022-02-01' + (i % 120), i, 'SH-' || i || '-' || j, 'Alnus incana', 'broadleaf',
       'leaves fully expanded', 'pv', 50, 'flowering', 'full sun'
FROM generate_series(1, 2000) i, generate_series(1, 2) j WHERE j = 1 OR i % 3 = 0;

INSERT INTO vswir_plants.leaf_traits (sample_name, plot_id, collection_date, trait, value, method, handling, units)
SELECT s.sample_name, s.plot_id, s.collection_date, (enum_range(NULL::vswir_plants."Trait"))[t],
       1 + (s.plot_id % 50) / 10.0, 'chemical analysis', 'oven dried', 'concentration in percent dry mass'
FROM vswir_plants.sample s, generate_series(1, 13) t;

ANALYZE;
