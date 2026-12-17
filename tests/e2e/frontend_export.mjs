// Runs the site's own download code (src/utils/linkedQueryExport.js) on /query
// pages saved by the Python end-to-end test.
//   node frontend_export.mjs pages.json out.json
// out.json: { csv: <linked_query.csv text>, ranges: { sensorKey: [[start, end], ...] } }
import { readFileSync, writeFileSync } from 'node:fs';
import {
  mergeLinkedQueryPages, mergedDownloadRows, pixelRangesBySensor, rowsToCsv,
} from '../../api/frontend/react-app/src/utils/linkedQueryExport.js';

const [pagesPath, outPath] = process.argv.slice(2);
const merged = mergeLinkedQueryPages(JSON.parse(readFileSync(pagesPath, 'utf8')));
const rows = mergedDownloadRows(merged.granules ?? [], merged.traits ?? []);
writeFileSync(outPath, JSON.stringify({
  csv: rows.length ? rowsToCsv(rows) : '',
  ranges: pixelRangesBySensor(merged.granules ?? []),
}));
