// api/api.js
import client from './client';
import { parseParquetData } from './parquetUtils';
import { SELECT_CONFIGS } from '../viewConfig';
import { parseSensorKey } from './helpers';
import { mergeLinkedQueryPages } from './linkedQueryExport';

/**
 * POST /query — 3-stage linked plot/trait/granule query.
 */
export async function fetchLinkedQuery(payload) {
  const response = await client.post('/query', payload);
  const raw = typeof response.data === 'string'
    ? response.data
    : JSON.stringify(response.data);
  const sanitized = raw.replace(/:\s*NaN\b/g, ': null');
  return JSON.parse(sanitized);
}

/**
 * POST /query/pixels — footprints of the pixels extracted for one plot on one
 * granule, as gsd-wide squares (GeoJSON) built in the granule's projection.
 */
export async function fetchPixelFootprints({ plotId, granuleId, schema = 'production' }) {
  const payload = { plot_id: plotId, granule_id: granuleId };
  if (schema !== 'production') payload.schema = schema;
  const response = await client.post('/query/pixels', payload);
  return typeof response.data === 'string' ? JSON.parse(response.data) : response.data;
}

/**
 * Fetch ALL matching results for a linked query (used for downloads, spectra
 * and algorithm runs).
 *
 * Fetched in pages of ALL_PAGE_SIZE plots and merged here: one response with
 * every result can exceed Lambda's 6 MB response limit (e.g. SHIFT, 486 plots),
 * which the API returns as a 500. Each page is an ordinary /query request.
 * A granule that covers plots on several pages comes back once per page, each
 * time with that page's plots and pixels; those copies are merged so the result
 * matches what a single all-at-once response would have contained.
 */
const ALL_PAGE_SIZE = 100;
const ALL_CONCURRENCY = 3;

export async function fetchLinkedQueryAll(payload) {
  const { limit: _l, offset: _o, ...rest } = payload;
  const first = await fetchLinkedQuery({ ...rest, limit: ALL_PAGE_SIZE, offset: 0 });
  const total = first.total_plots ?? 0;
  const offsets = [];
  for (let off = ALL_PAGE_SIZE; off < total; off += ALL_PAGE_SIZE) offsets.push(off);

  const pages = [first];
  for (let i = 0; i < offsets.length; i += ALL_CONCURRENCY) {
    const batch = offsets.slice(i, i + ALL_CONCURRENCY);
    // eslint-disable-next-line no-await-in-loop
    const results = await Promise.all(batch.map(off => fetchLinkedQuery({ ...rest, limit: ALL_PAGE_SIZE, offset: off })));
    pages.push(...results);
  }

  return mergeLinkedQueryPages(pages);
}

/**
 * Fetch Parquet data from API
 */
export async function fetchParquet(view, filters, limit = null, offset = 0, schema = 'production', pathOverride = null) {
  const select = SELECT_CONFIGS[view];
  const payload = {
    view,
    format: 'parquet',
    select,
    offset,
  };

  if (limit !== null && Number.isInteger(limit)) {
    payload.limit = limit;
  }

  const validFilters = Object.fromEntries(
    Object.entries(filters).filter(([_, v]) => v !== null && v !== undefined)
  );

  if (Object.keys(validFilters).length > 0) {
    payload.filters = validFilters;
  }

  if (schema !== 'production') {
    payload.schema = schema;
  }

  let response;
  try {
    const endpoint = pathOverride ? `/query/${pathOverride}` : `/query/${view}`;
    response = await client.post(endpoint, payload, {
      responseType: 'arraybuffer'
    });
  } catch (err) {
    // Axios puts the error response on err.response.
    // Because we requested arraybuffer, the body is a raw buffer — decode it.
    const raw = err.response?.data;
    if (raw instanceof ArrayBuffer) {
      try {
        const text = new TextDecoder().decode(raw);
        const json = JSON.parse(text);
        const status = err.response.status;
        if (status === 404) throw new Error('No data found for the selected filters.');
        throw new Error(json.error || json.message || `Request failed (${status})`);
      } catch (inner) {
        if (inner.message) throw inner;
      }
    }
    throw new Error(err.message || 'Request failed');
  }

  return parseParquetData(response.data, select);
}

/**
 * Wavelength/fwhm of one sensor calibration, from extracted_metadata_view.
 * Throws unless exactly one row matches — taking the first of several would
 * silently label the bands with another calibration's wavelengths.
 */
async function fetchSensorMetadata(sensorKey, schema) {
  const { campaign, sensor, sensorDate } = parseSensorKey(sensorKey);
  const filters = { campaign_name: campaign, sensor_name: sensor };
  if (sensorDate) filters.sensor_date = sensorDate;
  const metaRequest = {
    view: 'extracted_metadata_view',
    format: 'json',
    select: ['wavelength_center', 'fwhm'],
    filters,
  };
  if (schema !== 'production') metaRequest.schema = schema;
  const metaResponse = await client.post('/query/metadata', metaRequest);
  const metaRows = metaResponse.data ?? [];
  if (metaRows.length !== 1) {
    throw new Error(
      `Expected 1 wavelength set for ${sensorKey}, found ${metaRows.length}` +
      (sensorDate ? '' : ' — the sensor has several calibrations; a sensor_date is needed')
    );
  }
  return { campaign, sensor, sensorDate, ...metaRows[0] };
}

/**
 * Start spectra extraction job.
 * spectraType: 'radiance' | 'reflectance'
 *
 * pixelRangesBySensor: { "campaign|sensor|sensor_date": pixelRanges } (see sensorKey())
 *   where pixelRanges is a list of [start, end] numeric ranges or a flat array of pixel_ids
 */
export async function extractSpectra(pixelRangesBySensor, spectraType = 'radiance', schema = 'production') {
  const view = spectraType === 'reflectance' ? 'reflectance_view' : 'extracted_spectra_view';

  const jobEntries = await Promise.all(
    Object.entries(pixelRangesBySensor).map(async ([sensorKey, pixelRanges]) => {
      const { campaign, sensor, sensorDate, wavelength_center, fwhm } =
        await fetchSensorMetadata(sensorKey, schema);

      const payload = {
        view,
        format: 'parquet',
        filters: { pixel_id: pixelRanges },
        metadata: {
          campaign_name: campaign,
          sensor_name: sensor,
          sensor_date: sensorDate,
          wavelength_center,
          fwhm,
          spectral_column: spectraType === 'reflectance' ? 'reflectance' : 'radiance',
        },
      };
      if (schema !== 'production') payload.schema = schema;

      const response = await client.post(`/query/${view}`, payload);
      return [sensorKey, response.data.job_id];
    })
  );

  return Object.fromEntries(jobEntries);
}

/**
 * Fetch pixel IDs for a completed algorithm job, grouped by campaign|sensor|sensor_date.
 * Returns: { "campaign|sensor|sensor_date": [pixel_id, ...], ... }
 */
export async function fetchJobPixelIds(parentJobId) {
  const response = await client.get(`/job_status/${parentJobId}`, {
    params: { mode: 'pixels' },
  });
  return response.data.pixels_by_sensor;
}

/**
 * Submit a download job for a completed algorithm job.
 * Fetches pixel IDs from DynamoDB, then submits one async worker job per
 * campaign|sensor|sensor_date key via the existing SQS worker path.
 *
 * Returns: { "campaign|sensor|sensor_date": job_id, ... } — same shape as extractSpectra
 */
export async function downloadAlgorithmJobData(parentJobId, algorithm, schema = 'production') {
  const pixelsBySensor = await fetchJobPixelIds(parentJobId);
  const jobEntries = await Promise.all(
    Object.entries(pixelsBySensor).map(async ([sensorKey, pixelIds]) => {
      // algorithm jobs always run on production pixels
      const { campaign, sensor, sensorDate, wavelength_center, fwhm } =
        await fetchSensorMetadata(sensorKey, 'production');

      const payload = {
        view:    algorithm.downloadView,
        format:  'parquet',
        filters: { pixel_id: pixelIds },
        metadata: {
          campaign_name:   campaign,
          sensor_name:     sensor,
          sensor_date:     sensorDate,
          wavelength_center,
          fwhm,
          spectral_column: algorithm.downloadSpectralColumn ?? 'reflectance',
        },
      };
      if (schema !== 'production') payload.schema = schema;
      console.log(schema, payload)
      const response = await client.post(`/query/${algorithm.downloadView}`, payload);
      return [sensorKey, response.data.job_id];
    })
  );

  return Object.fromEntries(jobEntries);
}

export async function pollJobStatus(jobId, mode = 'single') {
  try {
    const response = await client.get(`/job_status/${jobId}`, {
      params: { mode }
    });
    return response.data;
  } catch (err) {
    if (err.response?.status === 404) {
      if (mode === 'single') return { status: 'queued', rowsProcessed: 0 };
      if (mode === 'summary') return {};
    }
    throw new Error('Error fetching job status');
  }
}

/**
 * GET /enums — enum option lists (taxa, sensor names, etc.) queried live
 * from the database, keyed the same way as viewConfig.js's ENUMS object.
 */
export async function fetchEnums() {
  const response = await client.get('/enums');
  return response.data;
}

/**
 * Admin API calls
 */
export const adminApi = {
  listUsers: () =>
    client.get('/admin/users').then(r => r.data),

  createUser: (data) =>
    client.post('/admin/users', data).then(r => r.data),

  deleteUser: (username) =>
    client.delete(`/admin/users/${username}`).then(r => r.data),

  addToGroup: (username, group) =>
    client.post(`/admin/users/${username}/groups`, { group }).then(r => r.data),

  removeFromGroup: (username, group) =>
    client.delete(`/admin/users/${username}/groups/${group}`).then(r => r.data),

  // Set a temporary password; the user must choose a new one at next sign-in.
  resetPassword: (username, temporaryPassword) =>
    client.post(`/admin/users/${encodeURIComponent(username)}/password`, { temporaryPassword }).then(r => r.data),
};

export async function submitIsofitRun(payload) {
    const response = await client.post(`/run_isofit`, payload, {responseType: 'json'});
    return response;
}

export async function listIsofitJobs(limit = 5) {
  const response = await client.get('/data_product_jobs', {
    params: { limit, job_type: 'isofit_parent' }
  });
  return response.data.jobs;
}

/**
 * Generic algorithm job submission — works for any entry in ALGORITHM_REGISTRY.
 */
export async function submitAlgorithmRun(algorithm, payload) {
  const response = await client.post(algorithm.apiEndpoint, payload, { responseType: 'json' });
  return response;
}

/**
 * List recent parent jobs for any registered algorithm.
 * Uses GET /data_product_jobs?job_type=<algorithm.jobType>
 */
export async function listAlgorithmJobs(algorithm, limit = 5) {
  const response = await client.get('/data_product_jobs', {
    params: { limit, job_type: algorithm.jobType },
  });
  return response.data.jobs;
}

/**
 * Promote staging output rows for a completed job to production.
 * POST /data_products/{productKey}/jobs/{jobId}/promote
 */
export async function promoteProductJob(productKey, jobId) {
  const response = await client.post(
    `/data_products/${productKey}/jobs/${jobId}/promote`
  );
  return response.data;
}

/**
 * Delete staging rows for a job without promoting.
 * DELETE /data_products/{productKey}/jobs/{jobId}
 */
export async function deleteAlgorithmJob(productKey, jobId) {
  const response = await client.delete(
    `/data_products/${productKey}/jobs/${jobId}`
  );
  return response.data;
}

// DynamoDB uses job_id as the primary key — normalize to batch_id for the frontend
function normalizeBatch(batch) {
  if (batch && batch.job_id && !batch.batch_id) {
    batch.batch_id = batch.job_id;
  }
  return batch;
}

/**
 * Ingestion API calls
 */
export const ingestApi = {
  // Get bundle file slot definitions from S3-backed config
  getConfig: () =>
    client.get('/ingest/config').then(r => r.data),

  // Upload a bundle of files via presigned S3 URLs — returns { batch_id }
  submitBatch: async (files, name) => {
    // 1. Request presigned PUT URLs + a batch_id from the Lambda
    const { batch_id, upload_urls } = await client.post('/ingest/upload-urls').then(r => r.data);

    // 2. Upload each provided file directly to S3 (bypasses API Gateway size
    //    limit). Every slot is optional — slots without a file are skipped.
    const provided = Object.keys(upload_urls).filter(slot => files[slot]);
    if (!provided.length) throw new Error('Select at least one file');
    await Promise.all(
      provided.map(slot => {
        const url  = upload_urls[slot];
        const file = files[slot];
        return fetch(url, {
          method: 'PUT',
          body: file,
          headers: { 'Content-Type': 'application/octet-stream' },
        }).then(res => {
          if (!res.ok) throw new Error(`S3 upload failed for slot '${slot}': ${res.status}`);
        });
      })
    );

    // 3. Notify the Lambda that files are ready — creates DynamoDB record + invokes QAQC
    return client.post('/ingest', { batch_id, name, files: provided }).then(r => r.data);
  },

  // List all batches for the current user
  listBatches: () =>
    client.get('/ingest').then(r => r.data.map(normalizeBatch)),

  // Get a single batch — includes qaqc_report
  getBatch: (batchId) =>
    client.get(`/ingest/${batchId}`).then(r => normalizeBatch(r.data)),

  // Approve a QAQC_PASS batch
  approveBatch: (batchId) =>
    client.post(`/ingest/${batchId}/approve`).then(r => r.data),

  // Reject a batch
  rejectBatch: (batchId) =>
    client.post(`/ingest/${batchId}/reject`).then(r => r.data),

  // Replace a single file slot on any not-yet-promoted batch via presigned S3 URL.
  // The backend marks the batch FILES_CHANGED and clears its staged rows.
  replaceFile: async (batchId, slot, file) => {
    // 1. Get a presigned PUT URL for this slot
    const { upload_url } = await client.get(`/ingest/${batchId}/file/${slot}/upload-url`).then(r => r.data);

    // 2. Upload directly to S3
    const res = await fetch(upload_url, {
      method: 'PUT',
      body: file,
      headers: { 'Content-Type': 'application/octet-stream' },
    });
    if (!res.ok) throw new Error(`S3 upload failed for slot '${slot}': ${res.status}`);

    return { slot, replaced: true };
  },

  // Re-trigger QAQC on any not-yet-promoted batch (e.g. after replacing files)
  recheckBatch: (batchId) =>
    client.post(`/ingest/${batchId}/recheck`).then(r => r.data),

  // Permanently delete a batch — removes S3 files and the DynamoDB record.
  // Only allowed for QAQC_PASS / QAQC_FAIL / REJECTED / FILES_CHANGED batches (enforced server-side).
  deleteBatch: (batchId) =>
    client.delete(`/ingest/${batchId}`).then(r => r.data),
};