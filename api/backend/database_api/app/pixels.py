"""
POST /query/pixels — pixel footprints for one plot on one granule.

Used by the linked query map: after a plot's granule is chosen, the map draws
the pixels extracted for that plot as squares, built in the granule's own
projection (raster_epsg) and converted back to lon/lat for the map.

Experimental (FOOTPRINT_MODE = "raw_cells"): glt_row/glt_column are the raw
sensor line and sample, so each pixel is drawn as its raw sensor cell: a slanted
rectangle spanning one sample step across the flight line and one line step
along it. The steps and orientation come from a least-squares fit of position
against (sample, line) over the plot's pixels (on NEON ~1.6 m x ~0.34 m), and
cells are centred on the fitted positions so they tile. If the fit is poor or
the pixels don't span both directions, it falls back to gsd squares centred on
lon/lat ("centred"). Set FOOTPRINT_MODE = "centred" to turn the experiment off.
"""

import json
import logging

from app.db import get_connection

logger = logging.getLogger("lambda_handler")

# A plot on one granule normally has tens to a few thousand pixels; this only
# guards against an unexpectedly huge response.
MAX_PIXELS = 20000


def _bad_request(message):
    return {"statusCode": 400, "body": json.dumps({"error": message})}


def _squares(lons, lats, gsd, epsg):
    """Return a list of 5-point lon/lat rings, one gsd-wide square per pixel."""
    half = gsd / 2.0
    offsets = ((-half, -half), (half, -half), (half, half), (-half, half), (-half, -half))
    try:
        from pyproj import Transformer
        to_raster = Transformer.from_crs(4326, epsg, always_xy=True)
        to_lonlat = Transformer.from_crs(epsg, 4326, always_xy=True)
        xs, ys = to_raster.transform(lons, lats)
        rings = []
        for x, y in zip(xs, ys):
            cx = [x + dx for dx, _ in offsets]
            cy = [y + dy for _, dy in offsets]
            rlon, rlat = to_lonlat.transform(cx, cy)
            rings.append([[float(a), float(b)] for a, b in zip(rlon, rlat)])
        return rings
    except Exception:
        # Unknown or geographic EPSG: fall back to a metre-sized square in lon/lat.
        import math
        rings = []
        for lon, lat in zip(lons, lats):
            dlat = half / 111320.0
            dlon = half / (111320.0 * max(math.cos(math.radians(lat)), 1e-6))
            rings.append([[lon + sx * dlon, lat + sy * dlat]
                          for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1))])
        return rings


FOOTPRINT_MODE = "raw_cells"   # or "centred"


def _raw_cells(xs, ys, rows, cols):
    """
    Fit x, y = origin + col * step_c + row * step_r and return
    (cells, residual_p95) with one 4-corner ring per pixel in raster
    coordinates, or (None, residual_p95) when the fit is unusable.
    """
    import numpy as np
    xs, ys = np.asarray(xs, float), np.asarray(ys, float)
    rows, cols = np.asarray(rows, float), np.asarray(cols, float)
    if len(xs) < 3 or np.ptp(rows) == 0 or np.ptp(cols) == 0:
        return None, None
    A = np.c_[np.ones_like(rows), cols - cols.mean(), rows - rows.mean()]
    cx_coef, *_ = np.linalg.lstsq(A, xs, rcond=None)
    cy_coef, *_ = np.linalg.lstsq(A, ys, rcond=None)
    fx, fy = A @ cx_coef, A @ cy_coef
    p95 = float(np.percentile(np.hypot(xs - fx, ys - fy), 95))
    step_c = np.array([cx_coef[1], cy_coef[1]])   # one sample, across track
    step_r = np.array([cx_coef[2], cy_coef[2]])   # one line, along track
    # Reject degenerate or implausible fits (steps near zero or > 20 m).
    for v in (step_c, step_r):
        n = float(np.hypot(*v))
        if n < 0.05 or n > 20:
            return None, p95
    hc, hr = step_c / 2.0, step_r / 2.0
    cells = []
    for x, y in zip(fx, fy):
        c = np.array([x, y])
        ring = [c - hc - hr, c + hc - hr, c + hc + hr, c - hc + hr, c - hc - hr]
        cells.append([(float(p[0]), float(p[1])) for p in ring])
    return cells, p95


def handle_pixel_footprints(body: dict, schema: str) -> dict:
    try:
        plot_id = int(body.get("plot_id"))
    except (TypeError, ValueError):
        return _bad_request("plot_id must be an integer")
    granule_id = body.get("granule_id")
    if not isinstance(granule_id, str) or not granule_id.strip():
        return _bad_request("granule_id is required")
    granule_id = granule_id.strip()

    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(
            f'SELECT gsd, raster_epsg FROM "{schema}".granule_view WHERE granule_id = %s LIMIT 1',
            (granule_id,),
        )
        row = cur.fetchone()
        if row is None:
            return {"statusCode": 404, "body": json.dumps({"error": "Granule not found"})}
        gsd, epsg = float(row[0]), int(row[1])

        # Staging can hold the same pixel in more than one batch: keep one per grid cell.
        cur.execute(
            f"""
            SELECT DISTINCT ON (glt_row, glt_column)
                   pixel_id, lon, lat, shade_mask, glt_row, glt_column
            FROM "{schema}".pixel
            WHERE plot_id = %s AND granule_id = %s
            ORDER BY glt_row, glt_column, pixel_id
            LIMIT %s
            """,
            (plot_id, granule_id, MAX_PIXELS + 1),
        )
        pixels = cur.fetchall()

    truncated = len(pixels) > MAX_PIXELS
    pixels = pixels[:MAX_PIXELS]
    lons = [float(p[1]) for p in pixels]
    lats = [float(p[2]) for p in pixels]
    method, fit_p95 = "centred", None
    rings = None
    if pixels:
        try:
            from pyproj import Transformer
            to_raster = Transformer.from_crs(4326, epsg, always_xy=True)
            to_lonlat = Transformer.from_crs(epsg, 4326, always_xy=True)
            xs, ys = to_raster.transform(lons, lats)
            cells = None
            if FOOTPRINT_MODE == "raw_cells":
                cells, fit_p95 = _raw_cells(xs, ys, [p[4] for p in pixels], [p[5] for p in pixels])
            if cells is not None:
                rings = []
                for ring in cells:
                    rlon, rlat = to_lonlat.transform([q[0] for q in ring], [q[1] for q in ring])
                    rings.append([[float(a), float(b)] for a, b in zip(rlon, rlat)])
                method = "raw_cells"
        except Exception:
            logger.exception("Raw-cell footprints failed; using centred squares")
            rings = None
    if rings is None:
        rings = _squares(lons, lats, gsd, epsg)

    features = [
        {
            "type": "Feature",
            "geometry": {"type": "Polygon", "coordinates": [ring]},
            "properties": {
                "pixel_id": int(p[0]),
                "lon": float(p[1]),
                "lat": float(p[2]),
                "shade_mask": p[3],
                "glt_row": int(p[4]),
                "glt_column": int(p[5]),
            },
        }
        for p, ring in zip(pixels, rings)
    ]
    result = {
        "plot_id": plot_id,
        "granule_id": granule_id,
        "gsd": gsd,
        "raster_epsg": epsg,
        "pixel_count": len(features),
        "footprint_method": method,  # "raw_cells" (fitted sensor cells) or "centred" (gsd squares on lon/lat)
        "fit_p95_m": None if fit_p95 is None else round(fit_p95, 3),
        "truncated": truncated,
        "footprints": {"type": "FeatureCollection", "features": features},
    }
    return {
        "statusCode": 200,
        "body": json.dumps(result),
        "headers": {"Content-Type": "application/json"},
    }
