-- ===========================================================================
-- Test dataset: small, hand-made, every expected answer known.
--
-- Production (vswir_plants), campaign SHIFT, sensor AVIRIS-NG:
--
--   granule G1 (2022-03-01 18:00)  covers plots A, B, C
--   granule G2 (2022-04-01 19:30)  covers plots A, D
--
--   plot  site  method      shapes            pixels (pixel_id)
--   A     S1    individual  G1 + G2 (2 shapes) G1: 101, 102   G2: 111
--   B     S1    individual  G1                 G1: 201
--   C     S2    individual  G1                 G1: 301, 302, 303
--   D     S1    plot        G2                 G2: 401          (no traits)
--
--   traits: A nitrogen 2.1 + lma 80 (sample a1, 2022-03-02)
--           B nitrogen 1.5          (sample b1, 2022-03-02)
--           C carbon 45             (sample c1, 2022-03-03)
--
--   DOIs (what each should match):
--     10.1000/overview  campaign_overview                  -> always (campaign in results)
--     10.1000/rad-ng    radiance_dataset AVIRIS-NG         -> when a G1/G2 pixel is in results
--     10.1000/rad-ais1  radiance_dataset NEON AIS 1        -> never (no such sensor)
--     10.1000/shapes-s2 plot_shapes site_ids {S2}          -> only when plot C is in results
--     10.1000/method-pl plot_method 'plot'                 -> only when plot D is in results
--     10.1000/n-chem    trait_method nitrogen/chemical     -> when A or B traits are in results
--     10.1000/c-data    trait_data carbon                  -> when C's trait is in results
--
-- Staging (vswir_plants_staging), batch 'batch-1':
--   granule G3 (2023-03-01 17:00), plot E (site S3, plot_id 5) with pixels 501, 502,
--   trait E nitrogen 3.0 (sample e1, 2023-03-02), DOI 10.1000/staged-overview.
--
-- Geometry: plots are ~20 m squares near lon -119.70, lat 34.50 (UTM 11N, EPSG 32611),
-- spaced 0.001 deg (~90 m) apart in longitude. Pixel lon/lat sit inside their plot.
-- ===========================================================================

SET search_path = vswir_plants, public;

INSERT INTO campaign (campaign_name, primary_funding_source, data_repository)
VALUES ('SHIFT', 'NASA', 'ORNL DAAC');

INSERT INTO sensor_campaign (campaign_name, sensor_name, sensor_date, elevation_source, wavelength_center, fwhm)
VALUES ('SHIFT', 'AVIRIS-NG', '2022-01-01', 'Copernicus 30m DEM', '{450,550,650}', '{5,5,5}');

INSERT INTO granule (granule_id, campaign_name, sensor_name, sensor_date, acquisition_start_time, acquisition_date,
                     cloudy_conditions, cloud_type, gsd, raster_epsg)
VALUES ('G1', 'SHIFT', 'AVIRIS-NG', '2022-01-01', '18:00', '2022-03-01', 'less than 10%', 'cumulus', 1.0, 32611),
       ('G2', 'SHIFT', 'AVIRIS-NG', '2022-01-01', '19:30', '2022-04-01', 'not recorded', 'haze',    1.0, 32611);

INSERT INTO plot (plot_id, campaign_name, site_id, plot_name, plot_method) VALUES
  (1, 'SHIFT', 'S1', 'A', 'individual'),
  (2, 'SHIFT', 'S1', 'B', 'individual'),
  (3, 'SHIFT', 'S2', 'C', 'individual'),
  (4, 'SHIFT', 'S1', 'D', 'plot');
SELECT setval('plot_plot_id_seq', 100);

-- shape ids: 11 = A on G1, 12 = A on G2, 21 = B, 31 = C, 41 = D
INSERT INTO plot_shape (plot_shape_id, geom) VALUES
  (11, ST_GeomFromText('POLYGON((-119.7000 34.5000,-119.6998 34.5000,-119.6998 34.5002,-119.7000 34.5002,-119.7000 34.5000))', 4326)),
  (12, ST_GeomFromText('POLYGON((-119.70001 34.50001,-119.69981 34.50001,-119.69981 34.50021,-119.70001 34.50021,-119.70001 34.50001))', 4326)),
  (21, ST_GeomFromText('POLYGON((-119.6990 34.5000,-119.6988 34.5000,-119.6988 34.5002,-119.6990 34.5002,-119.6990 34.5000))', 4326)),
  (31, ST_GeomFromText('POLYGON((-119.6980 34.5000,-119.6978 34.5000,-119.6978 34.5002,-119.6980 34.5002,-119.6980 34.5000))', 4326)),
  (41, ST_GeomFromText('POLYGON((-119.6970 34.5000,-119.6968 34.5000,-119.6968 34.5002,-119.6970 34.5002,-119.6970 34.5000))', 4326));
SELECT setval('plot_shape_plot_shape_id_seq', 100);

INSERT INTO plot_raster_intersect (plot_id, granule_id, plot_shape_id, extraction_method, delineation_method,
                                   shape_aligned_to_granule, polygon_confidence) VALUES
  (1, 'G1', 11, 'internal centroids', 'in field', true, 'high'),
  (1, 'G2', 12, 'internal centroids', 'in field', true, 'high'),
  (2, 'G1', 21, 'internal centroids', 'in field', true, 'high'),
  (3, 'G1', 31, 'internal centroids', 'in field', true, 'medium'),
  (4, 'G2', 41, 'internal centroids', 'in field', true, 'low');

-- pixel rows: glt_row/glt_column advance along the plot; geometry columns are plain constants
INSERT INTO pixel (pixel_id, plot_id, granule_id, glt_row, glt_column, shade_mask, path_length,
                   to_sensor_azimuth, to_sensor_zenith, to_sun_azimuth, to_sun_zenith, solar_phase,
                   slope, aspect, utc_time, cosine_i, lon, lat, elevation)
SELECT v.pixel_id, v.plot_id, v.granule_id, v.r, v.c, v.shade, 5000, 90, 5, 180, 30, 35, 0, 0, 18.0, 0.87, v.lon, v.lat, 100
FROM (VALUES
  (101, 1, 'G1', 10, 20, false, -119.69995, 34.50005),
  (102, 1, 'G1', 10, 21, false, -119.69990, 34.50005),
  (111, 1, 'G2', 50, 60, true,  -119.69992, 34.50010),
  (201, 2, 'G1', 10, 30, false, -119.69895, 34.50005),
  (301, 3, 'G1', 10, 40, false, -119.69795, 34.50005),
  (302, 3, 'G1', 10, 41, false, -119.69790, 34.50005),
  (303, 3, 'G1', 11, 40, false, -119.69795, 34.50010),
  (401, 4, 'G2', 50, 90, false, -119.69695, 34.50005)
) AS v(pixel_id, plot_id, granule_id, r, c, shade, lon, lat);
SELECT setval('pixel_pixel_id_seq', 1000);

INSERT INTO extracted_spectra (pixel_id, radiance)
SELECT pixel_id, ARRAY[pixel_id + 0.5, pixel_id + 1.5, pixel_id + 2.5]::float4[] FROM pixel;

INSERT INTO insitu_plot_event (plot_id, collection_date, plot_veg_type, subplot_cover_method, floristic_survey) VALUES
  (1, '2022-03-02', 'shrub', 'N/A', false),
  (2, '2022-03-02', 'shrub', 'N/A', false),
  (3, '2022-03-03', 'tree',  'quadrat', true);

INSERT INTO sample (collection_date, plot_id, sample_name, taxa, veg_or_cover_type, phenophase,
                    sample_fc_class, sample_fc_percent, plant_status, canopy_position) VALUES
  ('2022-03-02', 1, 'a1', 'Alnus incana', 'broadleaf', 'leaves fully expanded', 'pv', 80, 'flowering', 'full sun'),
  ('2022-03-02', 2, 'b1', 'Alnus incana', 'broadleaf', 'leaves fully expanded', 'pv', 60, 'flowering', 'full sun'),
  ('2022-03-03', 3, 'c1', 'Acomastylis rossii', 'forb', 'not recorded', 'pv', 40, 'flowering', 'not recorded');

INSERT INTO leaf_traits (sample_name, plot_id, collection_date, trait, value, method, handling, units) VALUES
  ('a1', 1, '2022-03-02', 'nitrogen', 2.1, 'chemical analysis', 'oven dried', 'concentration in percent dry mass'),
  ('a1', 1, '2022-03-02', 'lma',      80,  'weight based',      'fresh',      'grams dry mass per g m2'),
  ('b1', 2, '2022-03-02', 'nitrogen', 1.5, 'chemical analysis', 'oven dried', 'concentration in percent dry mass'),
  ('c1', 3, '2022-03-03', 'carbon',   45,  'chemical analysis', 'oven dried', 'concentration in percent dry mass');

INSERT INTO doi (campaign_name, doi, citation_text, role, sensor_name, plot_method, trait_method, trait, site_ids) VALUES
  ('SHIFT', '10.1000/overview',  'Overview',        'campaign_overview', NULL,        NULL,   NULL,                NULL,       NULL),
  ('SHIFT', '10.1000/rad-ng',    'AVIRIS-NG data',  'radiance_dataset',  'AVIRIS-NG', NULL,   NULL,                NULL,       NULL),
  ('SHIFT', '10.1000/rad-ais1',  'AIS 1 data',      'radiance_dataset',  'NEON AIS 1', NULL,  NULL,                NULL,       NULL),
  ('SHIFT', '10.1000/shapes-s2', 'S2 shapes',       'plot_shapes',       NULL,        NULL,   NULL,                NULL,       '{S2}'),
  ('SHIFT', '10.1000/method-pl', 'Plot method',     'plot_method',       NULL,        'plot', NULL,                NULL,       NULL),
  ('SHIFT', '10.1000/n-chem',    'Nitrogen method', 'trait_method',      NULL,        NULL,   'chemical analysis', 'nitrogen', NULL),
  ('SHIFT', '10.1000/c-data',    'Carbon data',     'trait_data',        NULL,        NULL,   NULL,                'carbon',   NULL);

-- ---------------------------------------------------------------------------
-- Staging: batch-1
-- ---------------------------------------------------------------------------
SET search_path = vswir_plants_staging, public;

INSERT INTO granule (granule_id, campaign_name, sensor_name, sensor_date, acquisition_start_time, acquisition_date,
                     cloudy_conditions, cloud_type, gsd, raster_epsg, batch_id)
VALUES ('G3', 'SHIFT', 'AVIRIS-NG', '2022-01-01', '17:00', '2023-03-01', 'less than 10%', 'cumulus', 1.0, 32611, 'batch-1');

INSERT INTO plot (plot_id, campaign_name, site_id, plot_name, plot_method, batch_id)
VALUES (5, 'SHIFT', 'S3', 'E', 'individual', 'batch-1');

INSERT INTO plot_shape (plot_shape_id, geom, batch_id) VALUES
  (51, ST_GeomFromText('POLYGON((-119.6960 34.5000,-119.6958 34.5000,-119.6958 34.5002,-119.6960 34.5002,-119.6960 34.5000))', 4326), 'batch-1');

INSERT INTO plot_raster_intersect (plot_id, granule_id, plot_shape_id, extraction_method, delineation_method,
                                   shape_aligned_to_granule, polygon_confidence, batch_id)
VALUES (5, 'G3', 51, 'internal centroids', 'in field', true, 'high', 'batch-1');

INSERT INTO pixel (pixel_id, plot_id, granule_id, glt_row, glt_column, shade_mask, path_length,
                   to_sensor_azimuth, to_sensor_zenith, to_sun_azimuth, to_sun_zenith, solar_phase,
                   slope, aspect, utc_time, cosine_i, lon, lat, elevation, batch_id)
VALUES (501, 5, 'G3', 70, 10, false, 5000, 90, 5, 180, 30, 35, 0, 0, 17.0, 0.87, -119.69595, 34.50005, 100, 'batch-1'),
       (502, 5, 'G3', 70, 11, false, 5000, 90, 5, 180, 30, 35, 0, 0, 17.0, 0.87, -119.69590, 34.50005, 100, 'batch-1');

INSERT INTO extracted_spectra (pixel_id, radiance, batch_id)
SELECT pixel_id, ARRAY[pixel_id + 0.5, pixel_id + 1.5, pixel_id + 2.5]::float4[], batch_id FROM pixel;

INSERT INTO insitu_plot_event (plot_id, collection_date, plot_veg_type, subplot_cover_method, floristic_survey, batch_id)
VALUES (5, '2023-03-02', 'meadow', 'point', false, 'batch-1');

INSERT INTO sample (collection_date, plot_id, sample_name, taxa, veg_or_cover_type, phenophase,
                    sample_fc_class, sample_fc_percent, plant_status, canopy_position, batch_id)
VALUES ('2023-03-02', 5, 'e1', 'Alnus incana', 'broadleaf', 'leaves fully expanded', 'pv', 70, 'flowering', 'full sun', 'batch-1');

INSERT INTO leaf_traits (sample_name, plot_id, collection_date, trait, value, method, handling, units, batch_id)
VALUES ('e1', 5, '2023-03-02', 'nitrogen', 3.0, 'chemical analysis', 'oven dried', 'concentration in percent dry mass', 'batch-1');

INSERT INTO doi (campaign_name, doi, citation_text, role, batch_id)
VALUES ('SHIFT', '10.1000/staged-overview', 'Staged overview', 'campaign_overview', 'batch-1');
