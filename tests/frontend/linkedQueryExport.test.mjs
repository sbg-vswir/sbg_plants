// Tests for the download logic the site runs (src/utils/linkedQueryExport.js).
// Run with Node's built-in runner:  node --test tests/frontend/
// Data mirrors tests/db/fixtures.sql: plots A(1) B(2) C(3) D(4), granules G1 G2.
import { test } from 'node:test';
import assert from 'node:assert/strict';

import {
  mergeGranules, mergeLinkedQueryPages, pixelRangesBySensor, mergedDownloadRows, rowsToCsv,
} from '../../api/frontend/react-app/src/utils/linkedQueryExport.js';

const SENSOR = { campaign_name: 'SHIFT', sensor_name: 'AVIRIS-NG', sensor_date: '2022-01-01' };
const G1 = {
  granule_id: 'G1', ...SENSOR, acquisition_date: '2022-03-01',
  plot_ids: [1, 2, 3], pixel_ids: [101, 102, 201, 301, 302, 303],
  plot_pixel_map: { 1: 2, 2: 1, 3: 3 }, plot_pixel_ids: { 1: [101, 102], 2: [201], 3: [301, 302, 303] },
};
const G2 = {
  granule_id: 'G2', ...SENSOR, acquisition_date: '2022-04-01',
  plot_ids: [1, 4], pixel_ids: [111, 401],
  plot_pixel_map: { 1: 1, 4: 1 }, plot_pixel_ids: { 1: [111], 4: [401] },
};
const TRAITS = [
  { plot_id: 1, plot_name: 'A', trait: 'nitrogen', value: 2.1 },
  { plot_id: 1, plot_name: 'A', trait: 'lma', value: 80 },
  { plot_id: 2, plot_name: 'B', trait: 'nitrogen', value: 1.5 },
  { plot_id: 3, plot_name: 'C', trait: 'carbon', value: 45 },
];

const pick = (rows, name, trait) => rows.filter(r => r.plot_name === name && r.trait === trait)
  .map(r => [r.granule_id, r.pixel_ids, r.pixel_count]).sort();

// --- mergedDownloadRows: each row carries only its own plot's pixels -----------

test('each trait row gets only its own plot\'s pixels on each granule', () => {
  const rows = mergedDownloadRows([G1, G2], TRAITS);
  assert.equal(rows.length, 6);                       // A: 2 traits x 2 granules, B: 1, C: 1
  assert.deepEqual(pick(rows, 'B', 'nitrogen'), [['G1', '201', 1]]);
  assert.deepEqual(pick(rows, 'A', 'nitrogen'), [['G1', '101;102', 2], ['G2', '111', 1]]);
  assert.deepEqual(pick(rows, 'A', 'lma'), [['G1', '101;102', 2], ['G2', '111', 1]]);
  assert.deepEqual(pick(rows, 'C', 'carbon'), [['G1', '301;302;303', 3]]);
});

test('no row ever lists another plot\'s pixel', () => {
  const owner = { 101: 1, 102: 1, 111: 1, 201: 2, 301: 3, 302: 3, 303: 3, 401: 4 };
  for (const r of mergedDownloadRows([G1, G2], TRAITS)) {
    for (const p of r.pixel_ids.split(';')) assert.equal(owner[p], r.plot_id, `pixel ${p} on plot ${r.plot_name}`);
  }
});

test('rows carry the granule\'s acquisition, and the trait values unchanged', () => {
  const rows = mergedDownloadRows([G1, G2], TRAITS);
  const r = rows.find(x => x.plot_name === 'A' && x.trait === 'nitrogen' && x.granule_id === 'G2');
  assert.equal(r.acquisition_date, '2022-04-01');
  assert.equal(r.value, 2.1);
  assert.equal(r.sensor_name, 'AVIRIS-NG');
});

test('a trait whose plot has no granule is still one row, without pixels', () => {
  const rows = mergedDownloadRows([G1], [{ plot_id: 9, plot_name: 'Z', trait: 'lma', value: 1 }]);
  assert.deepEqual(rows, [{ plot_id: 9, plot_name: 'Z', trait: 'lma', value: 1 }]);
});

test('a plot listed on a granule but with no pixel list gets an empty list, not others\' pixels', () => {
  const g = { ...G1, plot_pixel_ids: { 2: [201] } };
  const rows = mergedDownloadRows([g], [{ plot_id: 1, plot_name: 'A', trait: 'lma', value: 80 }]);
  assert.equal(rows[0].pixel_ids, '');
  assert.equal(rows[0].pixel_count, 0);
});

test('refuses to build rows if the API sent no per-plot pixel ids (old API)', () => {
  const { plot_pixel_ids, ...old } = G1;
  assert.throws(() => mergedDownloadRows([old], TRAITS), /per-plot pixel ids/);
});

// --- page merging ---------------------------------------------------------------

test('a granule split across pages merges back to the whole', () => {
  // page 1 has plots A, B; page 2 has C, D
  const p1 = { total_plots: 4, truncated: true, traits: TRAITS.slice(0, 3), plots: [{ plot_id: 1 }, { plot_id: 2 }],
    granules: [
      { ...G1, plot_ids: [1, 2], pixel_ids: [101, 102, 201], plot_pixel_map: { 1: 2, 2: 1 }, plot_pixel_ids: { 1: [101, 102], 2: [201] } },
      { ...G2, plot_ids: [1], pixel_ids: [111], plot_pixel_map: { 1: 1 }, plot_pixel_ids: { 1: [111] } },
    ] };
  const p2 = { total_plots: 4, truncated: false, traits: TRAITS.slice(3), plots: [{ plot_id: 3 }, { plot_id: 4 }],
    granules: [
      { ...G1, plot_ids: [3], pixel_ids: [303, 301, 302], plot_pixel_map: { 3: 3 }, plot_pixel_ids: { 3: [301, 302, 303] } },
      { ...G2, plot_ids: [4], pixel_ids: [401], plot_pixel_map: { 4: 1 }, plot_pixel_ids: { 4: [401] } },
    ] };
  const m = mergeLinkedQueryPages([p1, p2]);
  assert.equal(m.truncated, false);
  assert.equal(m.traits.length, 4);
  assert.deepEqual(m.plots.map(p => p.plot_id), [1, 2, 3, 4]);
  const byId = Object.fromEntries(m.granules.map(g => [g.granule_id, g]));
  for (const whole of [G1, G2]) {
    const got = byId[whole.granule_id];
    assert.deepEqual([...got.plot_ids].sort(), [...whole.plot_ids].sort());
    assert.deepEqual(got.pixel_ids, whole.pixel_ids);
    assert.deepEqual(got.plot_pixel_ids, { ...whole.plot_pixel_ids });
    assert.deepEqual(got.plot_pixel_map, { ...whole.plot_pixel_map });
  }
  // and the CSV rows from merged pages equal the rows from an all-at-once response
  assert.deepEqual(mergedDownloadRows(m.granules, m.traits), mergedDownloadRows([G1, G2], TRAITS));
});

test('merging does not modify the pages it was given', () => {
  const page = { granules: [G1] };
  const before = JSON.stringify(page);
  const m = mergeGranules([page, { granules: [{ ...G1, plot_ids: [9], pixel_ids: [999], plot_pixel_ids: { 9: [999] } }] }]);
  assert.equal(JSON.stringify(page), before);
  assert.deepEqual(m[0].plot_pixel_ids[9], [999]);
});

test('geojson pages merge their features', () => {
  const f = n => ({ type: 'Feature', properties: { n } });
  const m = mergeLinkedQueryPages([
    { plots_geojson: { type: 'FeatureCollection', features: [f(1)] } },
    { plots_geojson: { type: 'FeatureCollection', features: [f(2), f(3)] } },
  ]);
  assert.deepEqual(m.plots_geojson.features.map(x => x.properties.n), [1, 2, 3]);
  assert.deepEqual(m.granules, []);
});

// --- pixel ranges for the spectra job ----------------------------------------------

test('pixel ranges cover exactly the result pixels, per sensor calibration', () => {
  const other = { ...G2, granule_id: 'G9', sensor_date: '2023-01-01T00:00:00Z', pixel_ids: [5, 6, 7, 9] };
  assert.deepEqual(pixelRangesBySensor([G1, G2, other]), {
    'SHIFT|AVIRIS-NG|2022-01-01': [[101, 102], [111, 111], [201, 201], [301, 303], [401, 401]],
    'SHIFT|AVIRIS-NG|2023-01-01': [[5, 7], [9, 9]],
  });
});

test('duplicate pixel ids are requested once', () => {
  assert.deepEqual(pixelRangesBySensor([G1, { ...G1, granule_id: 'G1b' }]),
    { 'SHIFT|AVIRIS-NG|2022-01-01': [[101, 102], [201, 201], [301, 303]] });
});

test('a granule with no pixels adds no bogus range', () => {
  assert.deepEqual(pixelRangesBySensor([{ ...G1, pixel_ids: [] }]), {});
});

// --- CSV text -------------------------------------------------------------------------

test('CSV quoting keeps every value in its own column', () => {
  const csv = rowsToCsv([
    { a: 'plain', b: 'has,comma', c: 'has "quote"', d: 'two\nlines', e: null, f: undefined, g: 0, h: '101;102' },
  ]);
  assert.equal(csv, 'a,b,c,d,e,f,g,h\nplain,"has,comma","has ""quote""","two\nlines",,,0,101;102');
});

test('CSV columns come from the first row, in order', () => {
  assert.equal(rowsToCsv([{ x: 1, y: 2 }, { y: 4, x: 3 }]), 'x,y\n1,2\n3,4');
});
