import { useState, useCallback, useRef, useEffect, useMemo } from 'react';
import { fetchLinkedQuery, fetchLinkedQueryAll, fetchPixelFootprints } from '../utils/api';
import { pixelRangesBySensor, mergedDownloadRows } from '../utils/linkedQueryExport';
import { useSchema } from '../context/SchemaContext';

/**
 * All state and logic for LinkedQueryPage.
 */
export function useLinkedQuery() {
  const { schema } = useSchema();
  // -------------------------------------------------------------------------
  // Filter state
  // -------------------------------------------------------------------------
  const [campaignName, setCampaignName]     = useState([]);
  const [geojsonContent, setGeojsonContent] = useState(null);
  const [geojsonIsDrawn, setGeojsonIsDrawn] = useState(false);
  const [traitFilters, setTraitFilters]     = useState({
    trait:                 [],
    taxa:                  [],
    veg_or_cover_type:     [],
    phenophase:            [],
    plant_status:          [],
    canopy_position:       [],
    plot_veg_type:         [],
    subplot_cover_method:  [],
    sample_fc_class:       [],
    handling:              [],
    method:                [],
    sample_name:           '',
    plot_name:             '',
    collection_date_start: '',
    collection_date_end:   '',
  });
  const [granuleFilters, setGranuleFilters] = useState({
    granule_id:             '',
    sensor_name:            [],
    cloudy_conditions:      [],
    cloud_type:             [],
    acquisition_date_start: '',
    acquisition_date_end:   '',
  });

  // -------------------------------------------------------------------------
  // Pagination state
  // -------------------------------------------------------------------------
  const [offset, setOffset] = useState(0);
  const [limit]             = useState(100);

  // -------------------------------------------------------------------------
  // Response state
  // -------------------------------------------------------------------------
  const [plots,    setPlots]    = useState(null);
  const [hasQueried, setHasQueried] = useState(false);
  const [traits,   setTraits]   = useState([]);
  const [granules, setGranules] = useState([]);
  const [citations, setCitations] = useState([]);  // DOIs for the whole result set, not just the page
  const [totalPlots,    setTotalPlots]    = useState(0);
  const [totalTraits,   setTotalTraits]   = useState(0);
  const [totalGranules, setTotalGranules] = useState(0);
  const [truncated, setTruncated] = useState(false);
  const [loading,  setLoading]  = useState(false);
  const [error,    setError]    = useState(null);
  const [displayedOffset, setDisplayedOffset] = useState(0);

  const lastPayloadRef    = useRef(null);
  const allGranulesCache  = useRef(null);
  const allTraitsCache    = useRef(null);

  // -------------------------------------------------------------------------
  // Pixel count state
  // -------------------------------------------------------------------------
  const [totalPixelCount, setTotalPixelCount] = useState(null);  // null = not yet fetched
  const [pixelCountLoading, setPixelCountLoading] = useState(false);
  const [totalCsvRows, setTotalCsvRows] = useState(null);  // null = not yet computed

  // -------------------------------------------------------------------------
  // Selected plot state
  // -------------------------------------------------------------------------
  const [selectedPlotId, setSelectedPlotId] = useState(null);

  // Cached so other state changes don't re-filter every trait and granule.
  const selectedTraits = useMemo(() => (selectedPlotId
    ? traits.filter(t => t.plot_id === selectedPlotId)
    : []), [traits, selectedPlotId]);

  // Name of the selected plot, from the plot itself (it may have no traits).
  const selectedPlotName = useMemo(() => {
    if (selectedPlotId == null) return null;
    const f = plots?.features?.find(ft => (ft.properties?.plot_id ?? ft.properties?.id) === selectedPlotId);
    return f?.properties?.plot_name ?? null;
  }, [plots, selectedPlotId]);

  const selectedGranules = useMemo(() => (selectedPlotId
    ? granules.filter(g => Array.isArray(g.plot_ids) && g.plot_ids.includes(selectedPlotId))
    : []), [granules, selectedPlotId]);

  // -------------------------------------------------------------------------
  // Selected granule of the selected plot: the map shows that granule's shape
  // of the plot and the footprints of the pixels extracted from it.
  // -------------------------------------------------------------------------
  const [selectedGranuleId, setSelectedGranuleId] = useState(null);
  // A newly selected plot seen on only one granule gets that granule right away,
  // so its pixel footprints show without a second click.
  useEffect(() => {
    let only = null;
    if (selectedPlotId != null) {
      const ids = new Set((plots?.features || [])
        .filter(ft => (ft.properties?.plot_id ?? ft.properties?.id) === selectedPlotId)
        .flatMap(ft => ft.properties?.granule_ids || []));
      if (ids.size === 1) [only] = ids;
    }
    setSelectedGranuleId(only);
  }, [selectedPlotId, plots]);

  // { plotId, granuleId, loading, error, data } for the selected granule.
  const [footprints, setFootprints] = useState(null);
  const footprintCache = useRef(new Map());
  useEffect(() => { footprintCache.current = new Map(); }, [schema]);
  useEffect(() => {
    if (selectedPlotId == null || !selectedGranuleId) { setFootprints(null); return undefined; }
    const key = `${schema}|${selectedPlotId}|${selectedGranuleId}`;
    const base = { plotId: selectedPlotId, granuleId: selectedGranuleId };
    const cached = footprintCache.current.get(key);
    if (cached) { setFootprints({ ...base, loading: false, error: null, data: cached }); return undefined; }
    let cancelled = false;
    setFootprints({ ...base, loading: true, error: null, data: null });
    fetchPixelFootprints({ plotId: selectedPlotId, granuleId: selectedGranuleId, schema })
      .then((data) => {
        footprintCache.current.set(key, data);
        if (!cancelled) setFootprints({ ...base, loading: false, error: null, data });
      })
      .catch((err) => {
        if (!cancelled) setFootprints({ ...base, loading: false, error: err?.response?.data?.error || err.message || 'Could not load pixels', data: null });
      });
    return () => { cancelled = true; };
  }, [selectedPlotId, selectedGranuleId, schema]);

  // -------------------------------------------------------------------------
  // Build query payload
  // -------------------------------------------------------------------------
  const _buildPayload = useCallback((overrideOffset = offset) => {
    const payload = { limit, offset: overrideOffset };

    if (campaignName.length) payload.campaign_name = campaignName;
    if (geojsonContent) payload.geojson = geojsonContent;

    const tf = {};
    if (traitFilters.trait?.length)                tf.trait                = traitFilters.trait;
    if (traitFilters.taxa?.length)                 tf.taxa                 = traitFilters.taxa;
    if (traitFilters.veg_or_cover_type?.length)    tf.veg_or_cover_type    = traitFilters.veg_or_cover_type;
    if (traitFilters.phenophase?.length)           tf.phenophase           = traitFilters.phenophase;
    if (traitFilters.plant_status?.length)         tf.plant_status         = traitFilters.plant_status;
    if (traitFilters.canopy_position?.length)      tf.canopy_position      = traitFilters.canopy_position;
    if (traitFilters.plot_veg_type?.length)        tf.plot_veg_type        = traitFilters.plot_veg_type;
    if (traitFilters.subplot_cover_method?.length) tf.subplot_cover_method = traitFilters.subplot_cover_method;
    if (traitFilters.sample_fc_class?.length)      tf.sample_fc_class      = traitFilters.sample_fc_class;
    if (traitFilters.handling?.length)             tf.handling             = traitFilters.handling;
    if (traitFilters.method?.length)               tf.method               = traitFilters.method;
    if (traitFilters.sample_name)                  tf.sample_name          = traitFilters.sample_name;
    if (traitFilters.plot_name)                    tf.plot_name            = traitFilters.plot_name;
    if (traitFilters.collection_date_start)        tf.collection_date_start = traitFilters.collection_date_start;
    if (traitFilters.collection_date_end)          tf.collection_date_end   = traitFilters.collection_date_end;
    if (Object.keys(tf).length)                    payload.trait_filters   = tf;

    const gf = {};
    if (granuleFilters.granule_id) {
      const ids = granuleFilters.granule_id.split(',').map(s => s.trim()).filter(Boolean);
      if (ids.length === 1) gf.granule_id = ids[0];
      else if (ids.length > 1) gf.granule_id = ids;
    }
    if (granuleFilters.sensor_name?.length)         gf.sensor_name            = granuleFilters.sensor_name;
    if (granuleFilters.cloudy_conditions?.length)   gf.cloudy_conditions      = granuleFilters.cloudy_conditions;
    if (granuleFilters.cloud_type?.length)          gf.cloud_type             = granuleFilters.cloud_type;
    if (granuleFilters.acquisition_date_start)       gf.acquisition_date_start = granuleFilters.acquisition_date_start;
    if (granuleFilters.acquisition_date_end)         gf.acquisition_date_end   = granuleFilters.acquisition_date_end;
    if (Object.keys(gf).length)                      payload.granule_filters   = gf;

    if (schema !== 'production') payload.schema = schema;

    return payload;
  }, [campaignName, geojsonContent, traitFilters, granuleFilters, limit, offset, schema]);

  // -------------------------------------------------------------------------
  // Execute query
  // -------------------------------------------------------------------------
  const _runQuery = useCallback(async (payload) => {
    setLoading(true);
    setError(null);
    setTotalPixelCount(null);
    setPixelCountLoading(true);
    setTotalCsvRows(null);
    allGranulesCache.current = null;
    allTraitsCache.current = null;
    console.log('[useLinkedQuery] _runQuery called with payload:', payload);
    try {
      const data = await fetchLinkedQuery({ ...payload, format: 'geojson' });
      console.log('[useLinkedQuery] response keys:', Object.keys(data), 'total_plots:', data.total_plots);
      const plotsGeojson = data.plots_geojson ?? (data.plots?.type === 'FeatureCollection' ? data.plots : null);
      setPlots(plotsGeojson);
      setHasQueried(true);
      setTraits(data.traits    ?? []);
      setGranules(data.granules ?? []);
      // The backend only computes citations on the first page (offset 0);
      // keep the ones we have while paging.
      if ((payload.offset ?? 0) === 0) setCitations(data.citations ?? []);
      setTotalPlots(data.total_plots    ?? 0);
      setTotalTraits(data.total_traits   ?? 0);
      setTotalGranules(data.total_granules ?? 0);
      setTruncated(data.truncated ?? false);
      setDisplayedOffset(payload.offset ?? 0);
      lastPayloadRef.current = payload;

      // total_pixel_count / total_csv_rows now come straight from the backend
      // as cheap SQL aggregates (see orchestration.py) — no need to fetch every
      // matching plot's full granule/trait rows just to sum them client-side.
      setTotalPixelCount(data.total_pixel_count ?? 0);
      setTotalCsvRows(data.total_csv_rows ?? 0);
      setPixelCountLoading(false);
    } catch (err) {
      console.error('[useLinkedQuery] error:', err);
      setError(err.response?.data?.error ?? err.message ?? 'Query failed');
      setPixelCountLoading(false);
    } finally {
      setLoading(false);
    }
  }, []);

  const handleReset = useCallback(() => {
    // Filters
    setCampaignName([]);
    setGeojsonContent(null);
    setGeojsonIsDrawn(false);
    setTraitFilters({
      trait: [], taxa: [], veg_or_cover_type: [], phenophase: [],
      plant_status: [], canopy_position: [], plot_veg_type: [],
      subplot_cover_method: [], sample_fc_class: [], handling: [],
      method: [], sample_name: '', plot_name: '',
      collection_date_start: '', collection_date_end: '',
    });
    setGranuleFilters({
      granule_id: '',
      sensor_name: [], cloudy_conditions: [], cloud_type: [],
      acquisition_date_start: '', acquisition_date_end: '',
    });
    // Results
    setPlots(null);
    setHasQueried(false);
    setTraits([]);
    setGranules([]);
    setCitations([]);
    setTotalPlots(0);
    setTotalTraits(0);
    setTotalGranules(0);
    setTruncated(false);
    setOffset(0);
    setDisplayedOffset(0);
    setSelectedPlotId(null);
    setError(null);
    setTotalPixelCount(null);
    setPixelCountLoading(false);
    setTotalCsvRows(null);
    lastPayloadRef.current = null;
    allGranulesCache.current = null;
    allTraitsCache.current = null;
  }, []);

  // Reset results when schema changes so stale data from the other schema is never shown
  useEffect(() => {
    handleReset();
  }, [schema]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleApply = useCallback(() => {
    console.log('[useLinkedQuery] handleApply called');
    const payload = _buildPayload(0);
    console.log('[useLinkedQuery] payload built:', payload);
    setOffset(0);
    setSelectedPlotId(null);
    _runQuery(payload);
  }, [_buildPayload, _runQuery]);

  const handleNext = useCallback(() => {
    const newOffset = offset + limit;
    setOffset(newOffset);
    setSelectedPlotId(null);
    _runQuery(_buildPayload(newOffset));
  }, [offset, limit, _buildPayload, _runQuery]);

  const handlePrev = useCallback(() => {
    const newOffset = Math.max(0, offset - limit);
    setOffset(newOffset);
    setSelectedPlotId(null);
    _runQuery(_buildPayload(newOffset));
  }, [offset, limit, _buildPayload, _runQuery]);

  // -------------------------------------------------------------------------
  // getPixelRanges — fetches ALL matched granules (not just current page)
  // then computes pixel ranges for spectra extraction.
  // -------------------------------------------------------------------------
  const getPixelRanges = useCallback(async () => {
    const payload = lastPayloadRef.current;
    if (!payload) return {};

    // Use cached granules from background fetch if available — avoids a second call.
    let allGranules = allGranulesCache.current;
    if (!allGranules) {
      const raw = typeof payload === 'string' ? payload : JSON.stringify(payload);
      const sanitized = raw.replace(/:\s*NaN\b/g, ': null');
      const basePayload = JSON.parse(sanitized);
      const data = await fetchLinkedQueryAll({ ...basePayload, format: 'json' });
      allGranules = data.granules ?? [];
      allGranulesCache.current = allGranules;
    }

    return pixelRangesBySensor(allGranules);
  }, []);

  // -------------------------------------------------------------------------
  // getMergedDownloadData — one row per trait measurement, granule columns
  // joined alongside. pixel_ids kept as a semicolon-separated string.
  // Async — fetches ALL pages. Uses cache populated by background fetch.
  // -------------------------------------------------------------------------
  const getMergedDownloadData = useCallback(async () => {
    const payload = lastPayloadRef.current;
    if (!payload) return [];

    // Ensure both caches are warm
    let allG = allGranulesCache.current;
    let allT = allTraitsCache.current;
    if (!allG || !allT) {
      const raw = typeof payload === 'string' ? payload : JSON.stringify(payload);
      const sanitized = raw.replace(/:\s*NaN\b/g, ': null');
      const basePayload = JSON.parse(sanitized);
      delete basePayload.offset;
      delete basePayload.limit;
      const data = await fetchLinkedQueryAll({ ...basePayload, format: 'json' });
      allG = data.granules ?? [];
      allT = data.traits   ?? [];
      allGranulesCache.current = allG;
      allTraitsCache.current   = allT;
    }

    return mergedDownloadRows(allG, allT);
  }, []);

  // -------------------------------------------------------------------------
  // Map data
  // -------------------------------------------------------------------------
  const mapData = plots?.type === 'FeatureCollection' ? plots : null;

  const filterMapData = geojsonContent && !geojsonIsDrawn
    ? { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: geojsonContent, properties: {} }] }
    : null;

  // Page-level pixel count — sum of pixel_ids across granules on the current page.
  const pagePixelCount = granules.reduce(
    (sum, g) => sum + (Array.isArray(g.pixel_ids) ? g.pixel_ids.length : 0), 0
  );

  return {
    // Filter state
    campaignName, setCampaignName,
    geojsonContent, setGeojsonContent, geojsonIsDrawn,
    setDrawnGeojson:    (geom) => { setGeojsonContent(geom); setGeojsonIsDrawn(geom != null); },
    setUploadedGeojson: (geom) => { setGeojsonContent(geom); setGeojsonIsDrawn(false); },
    traitFilters, setTraitFilters,
    granuleFilters, setGranuleFilters,

    // Pagination
    offset, limit,
    displayedOffset,
    handleReset, handleApply, handleNext, handlePrev,

    // Response
    plots, traits, granules, citations,
    totalPlots, totalTraits, totalGranules,
    truncated, loading, error, setError,
    hasQueried,

    // Selected plot
    selectedPlotId, setSelectedPlotId,
    selectedTraits, selectedGranules, selectedPlotName,
    selectedGranuleId, setSelectedGranuleId,
    footprints,

    // Map
    mapData,
    filterMapData,

    // Download / pixel ranges
    getMergedDownloadData,
    getPixelRanges,

    // Pixel counts
    pagePixelCount,
    totalPixelCount,
    pixelCountLoading,
    totalCsvRows,
  };
}
