-- Restore plot_shape_view (both schemas) to the definitions live before granule_ids was added, 2026-12-16.
BEGIN;
DROP VIEW vswir_plants.plot_shape_view;
CREATE VIEW vswir_plants.plot_shape_view AS
 SELECT DISTINCT ON (p.plot_id, ps.plot_shape_id) p.plot_id,
    p.plot_name,
    p.campaign_name,
    p.site_id,
    p.plot_method,
    ps.plot_shape_id,
    ps.geom
   FROM vswir_plants.plot p
     JOIN vswir_plants.plot_raster_intersect pri ON pri.plot_id = p.plot_id
     JOIN vswir_plants.plot_shape ps ON ps.plot_shape_id = pri.plot_shape_id;
ALTER VIEW vswir_plants.plot_shape_view OWNER TO dbadmin;
GRANT SELECT ON vswir_plants.plot_shape_view TO postgrest_user;
DROP VIEW vswir_plants_staging.plot_shape_view;
CREATE VIEW vswir_plants_staging.plot_shape_view AS
 SELECT DISTINCT ON (p.plot_id, ps.plot_shape_id) p.plot_id,
    p.plot_name,
    p.campaign_name,
    p.site_id,
    p.plot_method,
    ps.plot_shape_id,
    ps.geom
   FROM vswir_plants_staging.plot_raster_intersect pri
     JOIN vswir_plants_staging.all_plot p ON p.plot_id = pri.plot_id AND (p.batch_id IS NULL OR p.batch_id::text = pri.batch_id::text)
     JOIN vswir_plants_staging.plot_shape ps ON ps.plot_shape_id = pri.plot_shape_id AND ps.batch_id::text = pri.batch_id::text;
ALTER VIEW vswir_plants_staging.plot_shape_view OWNER TO dbadmin;
GRANT DELETE ON vswir_plants_staging.plot_shape_view TO ingestion_promotion;
GRANT SELECT ON vswir_plants_staging.plot_shape_view TO ingestion_promotion;
GRANT DELETE ON vswir_plants_staging.plot_shape_view TO ingestion_staging;
GRANT INSERT ON vswir_plants_staging.plot_shape_view TO ingestion_staging;
GRANT SELECT ON vswir_plants_staging.plot_shape_view TO ingestion_staging;
GRANT UPDATE ON vswir_plants_staging.plot_shape_view TO ingestion_staging;
GRANT SELECT ON vswir_plants_staging.plot_shape_view TO postgrest_user;
COMMIT;
