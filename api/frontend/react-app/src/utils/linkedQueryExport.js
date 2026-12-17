/**
 * What goes into a linked-query download, as plain functions with no React or
 * network code, so tests can run exactly this code (tests/frontend, tests/e2e).
 *
 *   mergeLinkedQueryPages  — /query pages -> one result, as if fetched all at once
 *   pixelRangesBySensor    — granules -> pixel_id ranges per sensor calibration (spectra jobs)
 *   mergedDownloadRows     — traits x overlapping granules -> CSV rows, with each
 *                            row's own plot's pixel_ids (the join key to the spectra)
 *   rowsToCsv              — rows -> CSV text
 */
import { toRanges, sensorKey } from './helpers.js';

/**
 * A granule that covers plots on several pages comes back once per page, each
 * time with that page's plots and pixels; those copies are merged so the result
 * matches what a single all-at-once response would have contained.
 */
export function mergeGranules(pages) {
  const byId = new Map();
  for (const page of pages) {
    for (const g of page.granules ?? []) {
      const prev = byId.get(g.granule_id);
      if (!prev) {
        byId.set(g.granule_id, {
          ...g,
          plot_ids:  [...(g.plot_ids ?? [])],
          pixel_ids: [...(g.pixel_ids ?? [])],
          plot_pixel_map: { ...(g.plot_pixel_map ?? {}) },
          plot_pixel_ids: { ...(g.plot_pixel_ids ?? {}) },
        });
        continue;
      }
      prev.plot_ids  = [...new Set([...prev.plot_ids, ...(g.plot_ids ?? [])])];
      prev.pixel_ids = [...new Set([...prev.pixel_ids, ...(g.pixel_ids ?? [])])].sort((a, b) => a - b);
      Object.assign(prev.plot_pixel_map, g.plot_pixel_map ?? {});
      Object.assign(prev.plot_pixel_ids, g.plot_pixel_ids ?? {});
    }
  }
  return [...byId.values()];
}

/** Merge every page of a /query search into one result. pages[0] is the first page. */
export function mergeLinkedQueryPages(pages) {
  const first = pages[0];
  const merged = {
    ...first,
    truncated: false,
    traits:   pages.flatMap(p => p.traits ?? []),
    granules: mergeGranules(pages),
  };
  // Plots come back as a list (json) or a FeatureCollection (geojson).
  if (Array.isArray(first.plots)) merged.plots = pages.flatMap(p => p.plots ?? []);
  if (first.plots_geojson) {
    merged.plots_geojson = { type: 'FeatureCollection', features: pages.flatMap(p => p.plots_geojson?.features ?? []) };
  }
  return merged;
}

/** { "campaign|sensor|sensor_date": [[start, end], ...] } for the spectra jobs. */
export function pixelRangesBySensor(allGranules) {
  const grouped = {};
  for (const g of allGranules) {
    if (!Array.isArray(g.pixel_ids) || g.pixel_ids.length === 0) continue;   // toRanges([]) would give [[undefined, undefined]]
    const key = sensorKey(g.campaign_name, g.sensor_name, g.sensor_date);
    if (!grouped[key]) grouped[key] = [];
    grouped[key].push(...g.pixel_ids);
  }
  const result = {};
  for (const [key, ids] of Object.entries(grouped)) {
    const sorted = [...new Set(ids)].sort((a, b) => a - b);
    result[key] = toRanges(sorted);
  }
  return result;
}

/**
 * One row per trait measurement; for each trait row join every overlapping
 * granule. pixel_ids is a semicolon-separated string.
 */
export function mergedDownloadRows(allG, allT) {
  // Build a lookup: plot_id → list of granules that overlap it
  const plotGranules = {};
  for (const g of allG) {
    for (const pid of (g.plot_ids ?? [])) {
      if (!plotGranules[pid]) plotGranules[pid] = [];
      plotGranules[pid].push(g);
    }
  }

  // Pixel ids of one plot on one granule. Throws rather than falling back to
  // the granule-wide list, which would attach other plots' pixels to the row.
  const plotPixels = (g, plotId) => {
    if (!g.plot_pixel_ids) throw new Error('The API did not return per-plot pixel ids; refresh and try again.');
    const ids = g.plot_pixel_ids[String(plotId)];
    return Array.isArray(ids) ? ids : [];
  };

  return allT.flatMap(t => {
    const overlapping = plotGranules[t.plot_id] ?? [];
    if (overlapping.length === 0) {
      return [{ ...t }];
    }
    return overlapping.map(g => ({
      ...t,
      granule_id:             g.granule_id,
      campaign_name:          g.campaign_name,
      sensor_name:            g.sensor_name,
      sensor_date:            g.sensor_date,
      acquisition_date:       g.acquisition_date,
      acquisition_start_time: g.acquisition_start_time,
      cloudy_conditions:      g.cloudy_conditions,
      cloud_type:             g.cloud_type,
      // Only this trait's plot's pixels on this granule, so the row joins to
      // its own plot's spectra (g.pixel_ids is every plot's pixels on the granule).
      pixel_ids:              plotPixels(g, t.plot_id).join(';'),
      pixel_count:            plotPixels(g, t.plot_id).length,
    }));
  });
}

/** CSV text; columns are the first row's keys. */
export function rowsToCsv(rows) {
  const cols = Object.keys(rows[0]);
  return [
    cols.join(','),
    ...rows.map(row =>
      cols.map(c => {
        const val = row[c];
        if (val === null || val === undefined) return '';
        const str = String(val);
        if (str.includes(',') || str.includes('"') || str.includes('\n')) {
          return `"${str.replace(/"/g, '""')}"`;
        }
        return str;
      }).join(',')
    ),
  ].join('\n');
}
