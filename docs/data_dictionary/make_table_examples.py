#!/usr/bin/env python3
"""Build table_examples.json: a few real rows per table, all about one plot, for the schema diagram popups.

    python make_table_examples.py BUNDLE_DIR PLOT_NAME [COLLECTION_DATE]

BUNDLE_DIR is an ingestion bundle (the seven submission files). Re-run when the bundle or the tables change.
Ids the database generates (plot_id, pixel_id, ...) are illustrative.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
csv.field_size_limit(10**9)

# illustrative ids for columns the database generates
IDS = {"plot_id": 101, "plot_shape_id": 2045, "doi_id": 1, "trait_id": 50001, "pixel_id": 900001}
ROWS = {"leaf_traits": 12, "sample": 5, "pixel": 2, "extracted_spectra": 2, "doi": 2}
TRAITS_PER_SAMPLE = 2
PREFERRED_TRAITS = ["lma", "nitrogen", "carbon", "lwc", "wet weight", "dry weight"]


def read_csv(p: Path, keep=lambda r: True, limit=None):
    out = []
    with open(p, encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            if keep(r):
                out.append(r)
                if limit and len(out) >= limit:
                    break
    return out


def clean(v):
    return "" if v in (None, "NA") else v


def main() -> int:
    bundle, plot = Path(sys.argv[1]), sys.argv[2]
    traits_file = next(p for p in bundle.glob("*.csv") if "trait" in p.name.lower())
    camp = read_csv(bundle / "campaign_metadata.csv")[0]
    waves = read_csv(bundle / "wavelengths.csv", lambda r: r["sensor_name"] == camp["sensor_name"])
    granules = {g["granule_id"]: g for g in read_csv(bundle / "granule_metadata.csv")}
    feats = [f for f in json.loads((bundle / "plots.geojson").read_text(encoding="utf-8"))["features"]
             if f["properties"]["plot_name"] == plot]
    traits = read_csv(traits_file, lambda r: r["plot_name"] == plot)
    day = sys.argv[3] if len(sys.argv) > 3 else traits[0]["collection_date"]
    traits = [t for t in traits if t["collection_date"] == day]
    # every sample of this visit, and the same few traits for each, to show one plot -> many samples -> many traits
    samples = list({t["sample_name"]: t for t in traits}.values())[:ROWS["sample"]]
    names = {s["sample_name"] for s in samples}
    common = set.intersection(*({t["trait"] for t in traits if t["sample_name"] == n} for n in names))
    pick = [x for x in PREFERRED_TRAITS if x in common][:TRAITS_PER_SAMPLE] or sorted(common)[:TRAITS_PER_SAMPLE]
    traits = [t for s in samples for t in traits if t["sample_name"] == s["sample_name"] and t["trait"] in pick]
    sample = samples[0]

    # the granule closest in time to the field visit that has pixels for this plot
    pix_by_gran: dict[str, list] = {}
    with open(bundle / "spectra.csv", encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["plot_name"] == plot:
                pix_by_gran.setdefault(r["granule_id"], []).append(r)
    feats = [f for f in feats if f["properties"]["granule_id"] in pix_by_gran]
    day = sample["collection_date"]
    feat = min(feats, key=lambda f: abs(int(granules[f["properties"]["granule_id"]]["acquisition_date"]
                                            .replace("-", "")) - int(day.replace("-", ""))))
    gran = granules[feat["properties"]["granule_id"]]
    pixels = pix_by_gran[gran["granule_id"]][:ROWS["pixel"]]
    n_bands = len(waves)

    ring = feat["geometry"]["coordinates"][0]
    geom = f"{feat['geometry']['type'].upper()}((" + ", ".join(f"{x:.5f} {y:.5f}" for x, y in ring[:2]) + \
        f", … {len(ring)} points))"
    shared = {**camp, **gran, **feat["properties"], **sample, "geom": geom,
              "wavelength_center": [float(w["wavelength"]) for w in waves],
              "fwhm": [float(w["fwhm"]) for w in waves]}

    tables = {p.stem: yaml.safe_load(p.read_text(encoding="utf-8")) for p in (HERE / "tables").glob("*.yaml")}
    # every DOI that applies to this example: a blank scope column means the whole campaign
    scope = {"sensor_name": {gran["sensor_name"]}, "plot_method": {feat["properties"].get("plot_method", "")},
             "trait": {t["trait"] for t in traits}, "trait_method": {t["method"] for t in traits}}

    def applies(d):
        if d.get("site_ids") and sample["site_id"] not in d["site_ids"].split(";"):
            return False
        return all(not d.get(c) or d[c] in ok for c, ok in scope.items())
    dois = read_csv(bundle / "doi.csv", applies)
    out = {"source": f"{camp['campaign_name']} plot {plot}, granule {gran['granule_id']}", "tables": {}}
    for t, y in tables.items():
        if t.startswith("output_"):
            continue  # produced by PLANTS processing, not in a submission bundle
        if t == "doi":
            records = dois
        elif t == "leaf_traits":
            records = traits[:ROWS[t]]
        elif t == "sample":
            records = samples
        elif t in ("pixel", "extracted_spectra"):
            records = pixels
        else:
            records = [{}]
        rows = []
        for i, rec in enumerate(records):
            row = {}
            for f in y["fields"]:
                c = f["name"]
                if c in IDS:
                    row[c] = IDS[c] + (i if c in ("doi_id", "trait_id", "pixel_id") else 0)
                elif c == "radiance":
                    row[c] = [float(rec[str(b)]) for b in range(n_bands)]
                elif c in rec:
                    row[c] = clean(rec[c])
                else:
                    row[c] = clean(shared.get(c, ""))
            rows.append(row)
        out["tables"][t] = rows
    (HERE / "table_examples.json").write_text(json.dumps(out, indent=1), encoding="utf-8", newline="\n")
    print("wrote table_examples.json from", out["source"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
