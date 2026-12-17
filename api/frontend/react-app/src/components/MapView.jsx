import React, { useEffect, useRef, useState, startTransition } from 'react';
import { Paper, Typography, Box, Stack, Chip, IconButton, Collapse, Tooltip } from '@mui/material';
import { Map as MapIcon, ExpandMore as ExpandMoreIcon, ExpandLess as ExpandLessIcon } from '@mui/icons-material';
import { MapContainer, TileLayer, GeoJSON, useMap, ScaleControl, Pane } from 'react-leaflet';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import 'leaflet-draw';
import 'leaflet-draw/dist/leaflet.draw.css';
import { palette } from '../theme';

// Fix leaflet-draw ES module bug: readableArea references bare `type` global.
if (typeof window !== 'undefined' && !window.type) {
  window.type = '';
}

// Leaflet only measures its container on load and window resize. When the
// container changes width for another reason (the plot details pane opening or
// closing beside the map), tell it to re-measure so tiles fill the new size.
function ResizeWatcher() {
  const map = useMap();

  useEffect(() => {
    if (typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(() => map.invalidateSize());
    observer.observe(map.getContainer());
    return () => observer.disconnect();
  }, [map]);

  return null;
}

// Custom recenter button rendered as a Leaflet top-right control
function RecenterControl({ onRecenter }) {
  const map = useMap();

  useEffect(() => {
    const control = L.control({ position: 'topleft' });
    control.onAdd = () => {
      const container = L.DomUtil.create('div', 'leaflet-bar leaflet-control');
      const btn = L.DomUtil.create('a', '', container);
      btn.href = '#';
      btn.title = 'Recenter map';
      btn.role = 'button';
      btn.style.cssText = 'display:flex;align-items:center;justify-content:center;width:30px;height:30px;text-decoration:none;color:#444;padding:0;box-sizing:border-box;';
      btn.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><line x1="12" y1="2" x2="12" y2="7"/><line x1="12" y1="17" x2="12" y2="22"/><line x1="2" y1="12" x2="7" y2="12"/><line x1="17" y1="12" x2="22" y2="12"/></svg>';
      btn.onmouseover = () => { btn.style.background = '#CE9E4A'; };
      btn.onmouseout  = () => { btn.style.background = '#fff'; };
      L.DomEvent.on(btn, 'click', (e) => { L.DomEvent.preventDefault(e); L.DomEvent.stopPropagation(e); onRecenter(); });
      return container;
    };
    control.addTo(map);
    return () => control.remove();
  }, [map, onRecenter]); // eslint-disable-line react-hooks/exhaustive-deps

  return null;
}
// Fits the map to the bounds of the current GeoJSON data whenever it changes.
// Falls back to setView(center, zoom) when there's no data to fit.
function MapUpdater({ mapData, center, zoom, recenterTrigger }) {
  const map = useMap();

  const fitMap = () => {
    if (!mapData?.features?.length) {
      map.setView([20, 0], 2);
      return;
    }
    try {
      const layer = L.geoJSON(mapData);
      const bounds = layer.getBounds();
      if (bounds.isValid()) {
        map.fitBounds(bounds, { padding: [40, 40], maxZoom: 14 });
      }
    } catch {
      map.setView(center, zoom);
    }
  };

  useEffect(() => { fitMap(); }, [mapData]);           // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (recenterTrigger) fitMap(); }, [recenterTrigger]); // eslint-disable-line react-hooks/exhaustive-deps

  return null;
}

// Ray-casting point-in-polygon on [lng, lat] rings (first ring = outer, rest = holes).
function pointInRings(lng, lat, rings) {
  let inside = false;
  rings.forEach((ring, ri) => {
    let inRing = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [xi, yi] = ring[i];
      const [xj, yj] = ring[j];
      if ((yi > lat) !== (yj > lat) && lng < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inRing = !inRing;
    }
    if (ri === 0) inside = inRing;
    else if (inRing) inside = false;
  });
  return inside;
}

function geometryContains(geom, lng, lat) {
  if (!geom) return false;
  if (geom.type === 'Polygon')      return pointInRings(lng, lat, geom.coordinates);
  if (geom.type === 'MultiPolygon') return geom.coordinates.some(rings => pointInRings(lng, lat, rings));
  return false;
}

// Plot shapes: every shape of a plot (one per granule it was delineated on) as a
// black dotted outline. No fill, so stacked shapes don't turn into a solid blob.
const POLY_STYLE       = { weight: 1.5, color: '#000', opacity: 1, dashArray: '2 3', fill: false };
const POLY_HOVER_STYLE = { weight: 2.5 };
// Zoomed out, plots can be a pixel or two wide; a click this close still counts.
const CLICK_TOLERANCE_PX = 5;
// Halo: see-through light-blue dot under each plot so small plots stay visible.
// Drawn below the shapes so it never hides them; radius grows with zoom.
const HALO_STYLE       = { weight: 1, color: palette.secondary.main, fillColor: palette.secondary.main, fillOpacity: 0.35, interactive: true };
const HALO_HOVER_FILL  = 0.55;
const haloRadius = (zoom) => Math.max(4, Math.min(14, zoom - 4));

// Selected plot: EMIT-gold fill (the app's "selected" colour) with solid black
// boundaries (unselected plots are dotted black).
const SELECTED_COLOR = '#CE9E4A';
const SELECTED_STYLE = { weight: 2.5, color: '#000', opacity: 1, dashArray: null, fill: true, fillColor: SELECTED_COLOR, fillOpacity: 0.35 };
// Selected plot with one granule chosen: that granule's shape solid white and
// on top, the plot's other shapes faded.
const GRANULE_STYLE = { weight: 3, color: '#FFFFFF', opacity: 1, dashArray: null, fill: true, fillColor: SELECTED_COLOR, fillOpacity: 0.2 };
const FADED_STYLE   = { weight: 1, color: '#000', opacity: 0.3, dashArray: '2 3', fill: false };
// A date hovered in the picker or Granules tab while another date is chosen:
// dashed outline on top, no fill, so the chosen date's shape and pixels stay as they are.
const PREVIEW_STYLE = { weight: 2.5, color: '#FFFFFF', opacity: 1, dashArray: '6 4', fill: false };
// Pixel footprints of the chosen granule (drawn above the shapes, not clickable).
const FOOTPRINT_STYLE       = { weight: 1, color: '#00E5FF', opacity: 0.95, fillColor: '#00E5FF', fillOpacity: 0.2 };
const FOOTPRINT_SHADE_STYLE = { ...FOOTPRINT_STYLE, color: '#9aa7b0', fillColor: '#5b6770', fillOpacity: 0.35, dashArray: '2 2' };
// Zoom at which 1 m pixels are big enough to see; choosing a granule zooms in to at least this.
const FOOTPRINT_MIN_ZOOM = 18;
// Selecting a plot zooms in toward it, but no closer than this.
const PLOT_SELECT_MAX_ZOOM = 17;

// Granule label for the date picker: "2018-06-13 17:55".
function granuleWhen(info, granuleId) {
  const date = info?.acquisition_date ? String(info.acquisition_date).slice(0, 10) : null;
  const time = info?.acquisition_start_time ? String(info.acquisition_start_time).slice(0, 5) : null;
  if (date) return [date, time].filter(Boolean).join(' ');
  // Not in the page's granule list (e.g. excluded by a granule filter): use the id.
  const m = /_(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})/.exec(granuleId || '');
  return m ? `${m[1]}-${m[2]}-${m[3]} ${m[4]}:${m[5]}` : granuleId;
}
function granuleSortKey(info, granuleId) {
  return `${granuleWhen(info, granuleId)}|${granuleId}`;
}

// FeatureClickHandler — all of a plot's shapes (dotted) + one light-blue halo per plot,
// and click handling.
// A click selects the plot under the cursor; when several plots are under it,
// onMultiHit opens a small picker listing them instead.
function FeatureClickHandler({
  mapData, onFeatureClick, onMultiHit, highlightRef, selectedPlotId, resultKey,
  selectedGranuleId, onGranuleSelect, granulePreviewRef,
}) {
  const map = useMap();
  const polyLayerRef = useRef(null);
  const haloLayerRef = useRef(null);
  const plotsRef     = useRef(new Map());
  const selectedRef  = useRef(selectedPlotId);
  selectedRef.current = selectedPlotId;
  const granuleRef   = useRef(selectedGranuleId);
  granuleRef.current = selectedGranuleId;
  const previewRef   = useRef(null);      // granule hovered in the picker or the Granules tab
  const restyleRef   = useRef(null);

  useEffect(() => {
    if (!onFeatureClick || !mapData?.features?.length) return;

    if (polyLayerRef.current) { map.removeLayer(polyLayerRef.current); polyLayerRef.current = null; }
    if (haloLayerRef.current) { map.removeLayer(haloLayerRef.current); haloLayerRef.current = null; }

    // Group the shapes by plot: plotId -> { plotId, properties, features: [], layer, halo, center }
    const plots = new Map();
    mapData.features.forEach((feature) => {
      const plotId = feature.properties?.plot_id ?? feature.properties?.id;
      if (plotId == null || !feature.geometry) return;
      if (!plots.has(plotId)) plots.set(plotId, { plotId, properties: feature.properties || {}, features: [] });
      plots.get(plotId).features.push(feature);
    });
    plotsRef.current = plots;

    // Style each of a plot's shapes: plain, selected, or (selected plot with a
    // granule chosen or previewed) that granule's shape highlighted, others faded.
    // Only bring shapes to front when asked (not on hover: re-ordering the shape
    // under the cursor makes the browser fire mouseout/mouseover again, which
    // loops and swallows clicks).
    const stylePlot = (e, hover, toFront) => {
      const isSel  = e.plotId === selectedRef.current;
      const chosen = isSel ? granuleRef.current : null;
      const prev   = isSel ? previewRef.current : null;
      const has = (sub, gid) => gid && (sub.feature?.properties?.granule_ids || []).includes(gid);
      const front = [];
      e.layer?.eachLayer((sub) => {
        let s;
        if (!isSel) s = POLY_STYLE;
        else if (chosen) {
          // A date is chosen: its shape stays; a different hovered date is a dashed preview.
          if (prev && prev !== chosen && has(sub, prev)) { s = PREVIEW_STYLE; front.push([2, sub]); }
          else if (has(sub, chosen)) { s = GRANULE_STYLE; front.push([1, sub]); }
          else s = FADED_STYLE;
        } else if (prev) {
          // No date chosen yet: the hovered date's shape is highlighted.
          if (has(sub, prev)) { s = GRANULE_STYLE; front.push([1, sub]); } else s = FADED_STYLE;
        } else { s = SELECTED_STYLE; front.push([0, sub]); }
        sub.setStyle(hover ? { ...s, weight: Math.max(s.weight, POLY_HOVER_STYLE.weight) } : s);
      });
      // Chosen shape above the rest, a hovered preview above that.
      if (toFront) front.sort((a, b) => a[0] - b[0]).forEach(([, sub]) => sub.bringToFront());
      // The selected plot's halo turns orange too, so it is easy to find zoomed out.
      e.halo?.setStyle(isSel
        ? { color: SELECTED_COLOR, fillColor: SELECTED_COLOR, fillOpacity: 0.6 }
        : { color: HALO_STYLE.color, fillColor: HALO_STYLE.fillColor });
      if (toFront && isSel) e.halo?.bringToFront();
    };
    restyleRef.current = (plotId, toFront) => { const e = plots.get(plotId); if (e) stylePlot(e, false, toFront); };

    const hoverPlot = (e, on) => {
      stylePlot(e, on, false);
      const selHalo = e.plotId === selectedRef.current;
      e.halo?.setStyle({
        fillOpacity: on ? HALO_HOVER_FILL : (selHalo ? 0.6 : HALO_STYLE.fillOpacity),
        radius:      haloRadius(map.getZoom()) + (on ? 3 : 0),
      });
    };

    const polyLayer = L.featureGroup();
    const haloGroup = L.featureGroup();
    plots.forEach((e) => {
      const label = plotLabel(e.properties, e.plotId);
      const layer = L.geoJSON({ type: 'FeatureCollection', features: e.features }, { style: POLY_STYLE });
      layer.bindTooltip(label, { sticky: true, direction: 'top', offset: [0, -8] });
      layer.on('mouseover', () => hoverPlot(e, true));
      layer.on('mouseout',  () => hoverPlot(e, false));
      polyLayer.addLayer(layer);
      e.layer = layer;
      try {
        e.center = layer.getBounds().getCenter();
        const halo = L.circleMarker(e.center, { ...HALO_STYLE, radius: haloRadius(map.getZoom()) });
        halo.bindTooltip(label, { direction: 'top', offset: [0, -8] });
        halo.on('mouseover', () => hoverPlot(e, true));
        halo.on('mouseout',  () => hoverPlot(e, false));
        haloGroup.addLayer(halo);
        e.halo = halo;
      } catch { /* no bounds (empty geometry) */ }
    });

    // Halos first, shapes on top.
    haloGroup.addTo(map);
    polyLayer.addTo(map);
    polyLayer.bringToFront();
    haloLayerRef.current = haloGroup;
    polyLayerRef.current = polyLayer;

    // Lets the picker highlight a plot while its row is hovered.
    if (highlightRef) {
      highlightRef.current = (plotId, on) => { const e = plots.get(plotId); if (e) hoverPlot(e, on); };
    }
    // Lets the date picker and the Granules tab preview a granule's shape.
    if (granulePreviewRef) {
      granulePreviewRef.current = (granuleId) => {
        previewRef.current = granuleId || null;
        const e = plots.get(selectedRef.current);
        if (e) stylePlot(e, false, true);
      };
    }

    // Is the click inside one of the plot's shapes, or within a few pixels of a tiny one?
    const hitsFeature = (feature, lat, lng, clickPt) => {
      if (geometryContains(feature.geometry, lng, lat)) return true;
      const b  = L.geoJSON(feature).getBounds();
      const nw = map.latLngToContainerPoint(b.getNorthWest());
      const se = map.latLngToContainerPoint(b.getSouthEast());
      return clickPt.x >= nw.x - CLICK_TOLERANCE_PX && clickPt.x <= se.x + CLICK_TOLERANCE_PX
          && clickPt.y >= nw.y - CLICK_TOLERANCE_PX && clickPt.y <= se.y + CLICK_TOLERANCE_PX
          && (se.x - nw.x < 2 * CLICK_TOLERANCE_PX || se.y - nw.y < 2 * CLICK_TOLERANCE_PX);
    };

    // One click handler for the whole map: collect every plot under the cursor.
    const onClick = (ev) => {
      const { lat, lng } = ev.latlng;
      const clickPt = ev.containerPoint;
      const r = haloRadius(map.getZoom()) + 2;
      const hits = [];
      plots.forEach((e) => {
        const onHalo  = e.center && map.latLngToContainerPoint(e.center).distanceTo(clickPt) <= r;
        const onShape = onHalo || e.features.some(f => hitsFeature(f, lat, lng, clickPt));
        if (onShape) hits.push(e);
      });
      if (hits.length === 0) {
        onMultiHit?.(null);
        if (granuleRef.current) onGranuleSelect?.(null);   // empty map: back to all shapes
        return;
      }

      // Clicking the selected plot again cycles: all shapes → pick a date → all shapes.
      const selHit = onGranuleSelect && hits.find(e => e.plotId === selectedRef.current);
      if (selHit) {
        if (granuleRef.current) { onMultiHit?.(null); onGranuleSelect(null); return; }
        const under = selHit.features.filter(f => hitsFeature(f, lat, lng, clickPt));
        const granuleIds = [...new Set((under.length ? under : selHit.features)
          .flatMap(f => f.properties?.granule_ids || []))];
        const others = hits.filter(e => e !== selHit).map(e => ({ plotId: e.plotId, properties: e.properties }));
        if (granuleIds.length === 1 && others.length === 0) { onMultiHit?.(null); onGranuleSelect(granuleIds[0]); return; }
        if (granuleIds.length === 0 && others.length === 0) { onMultiHit?.(null); return; }
        onMultiHit?.({ x: clickPt.x, y: clickPt.y, plotId: selHit.plotId, granuleIds, plots: others });
        return;
      }

      if (hits.length === 1 || !onMultiHit) { onMultiHit?.(null); startTransition(() => onFeatureClick(hits[0].plotId)); return; }
      onMultiHit({
        x: clickPt.x,
        y: clickPt.y,
        plots: hits.map(e => ({ plotId: e.plotId, properties: e.properties })),
      });
    };
    map.on('click', onClick);

    // The picker is placed in screen pixels, so close it when the map moves.
    const closePicker = () => onMultiHit?.(null);
    map.on('movestart zoomstart', closePicker);

    // Halo radius follows zoom; keep shapes above halos.
    const onZoom = () => {
      const rr = haloRadius(map.getZoom());
      haloGroup.eachLayer(h => h.setRadius(rr));
      polyLayer.bringToFront();
    };
    map.on('zoomend', onZoom);

    return () => {
      map.off('click', onClick);
      map.off('movestart zoomstart', closePicker);
      map.off('zoomend', onZoom);
      if (highlightRef) highlightRef.current = null;
      if (granulePreviewRef) granulePreviewRef.current = null;
      previewRef.current = null;
      restyleRef.current = null;
      plotsRef.current = new Map();
      if (polyLayerRef.current) { map.removeLayer(polyLayerRef.current); polyLayerRef.current = null; }
      if (haloLayerRef.current) { map.removeLayer(haloLayerRef.current); haloLayerRef.current = null; }
    };
  }, [mapData, onFeatureClick, resultKey, map]); // eslint-disable-line react-hooks/exhaustive-deps

  // Selected plot: emphasize its shapes; with a granule chosen, highlight that one.
  useEffect(() => {
    if (selectedPlotId == null) return undefined;
    previewRef.current = null;
    restyleRef.current?.(selectedPlotId, true);
    const plotId = selectedPlotId;
    return () => {
      const e = plotsRef.current.get(plotId);
      e?.layer?.setStyle(POLY_STYLE);
      e?.halo?.setStyle({ color: HALO_STYLE.color, fillColor: HALO_STYLE.fillColor, fillOpacity: HALO_STYLE.fillOpacity });
    };
  }, [selectedPlotId, selectedGranuleId, mapData, resultKey, map]);

  // Selecting a plot zooms in a bit toward it (never out, and not all the way in).
  useEffect(() => {
    if (selectedPlotId == null) return;
    const e = plotsRef.current.get(selectedPlotId);
    if (!e?.features.length) return;
    try {
      const b = L.geoJSON({ type: 'FeatureCollection', features: e.features }).getBounds();
      if (!b.isValid()) return;
      const target = Math.min(map.getBoundsZoom(b.pad(1)), PLOT_SELECT_MAX_ZOOM);
      if (map.getZoom() < target) {
        map.flyTo(b.getCenter(), target, { duration: 0.6 });
      } else if (!map.getBounds().contains(b)) {
        map.panTo(b.getCenter());
      }
    } catch { /* empty geometry */ }
  }, [selectedPlotId, map]);

  // Choosing a granule zooms to its shape when the pixels would be too small to see.
  useEffect(() => {
    if (selectedPlotId == null || !selectedGranuleId) return;
    const e = plotsRef.current.get(selectedPlotId);
    const feats = e?.features.filter(f => (f.properties?.granule_ids || []).includes(selectedGranuleId)) || [];
    if (!feats.length) return;
    try {
      const b = L.geoJSON({ type: 'FeatureCollection', features: feats }).getBounds();
      if (!b.isValid()) return;
      if (map.getZoom() < FOOTPRINT_MIN_ZOOM || !map.getBounds().contains(b)) {
        map.flyToBounds(b, { padding: [60, 60], maxZoom: 20, duration: 0.6 });
      }
    } catch { /* empty geometry */ }
  }, [selectedPlotId, selectedGranuleId, map]);

  return null;
}

// CtrlScrollZoom — the scroll wheel scrolls the page; Ctrl/⌘ + wheel (or a
// trackpad pinch, which browsers send as ctrl+wheel) zooms the map.
// Plain wheel over the map calls onHint so the page can show a tip.
function CtrlScrollZoom({ onHint }) {
  const map = useMap();
  useEffect(() => {
    const el = map.getContainer();
    let last = 0;
    const onWheel = (e) => {
      if (!(e.ctrlKey || e.metaKey)) { onHint?.(); return; }
      e.preventDefault();               // stop the browser's own page zoom
      const now = Date.now();
      if (now - last < 120) return;      // one zoom step per notch, not per event
      last = now;
      const delta = e.deltaY < 0 ? 1 : -1;
      const zoom  = Math.max(map.getMinZoom(), Math.min(map.getMaxZoom(), map.getZoom() + delta));
      map.setZoomAround(map.mouseEventToContainerPoint(e), zoom);
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => el.removeEventListener('wheel', onWheel);
  }, [map, onHint]);
  return null;
}

// DrawControl — adds Leaflet Draw polygon/rectangle toolbar.
function DrawControl({ onShapeDrawn, clearRef, showRef }) {
  const map = useMap();
  const drawnItemsRef = useRef(null);

  useEffect(() => {
    const drawnItems = new L.FeatureGroup();
    map.addLayer(drawnItems);
    drawnItemsRef.current = drawnItems;

    // Expose a clear function so the panel Clear button can wipe the drawn layer.
    if (clearRef) {
      clearRef.current = () => {
        drawnItems.clearLayers();
      };
    }

    // Expose a show/hide toggle for the toolbar chip.
    if (showRef) {
      showRef.current = (visible) => {
        if (visible) {
          if (!map.hasLayer(drawnItems)) map.addLayer(drawnItems);
        } else {
          if (map.hasLayer(drawnItems)) map.removeLayer(drawnItems);
        }
      };
    }

    const drawControl = new L.Control.Draw({
      draw: {
        polygon:      { allowIntersection: false, shapeOptions: { color: palette.success.main, fillColor: palette.success.main, fillOpacity: 0.5 } },
        rectangle:    { shapeOptions: { color: palette.success.main, fillColor: palette.success.main, fillOpacity: 0.5 } },
        circle:       false,
        marker:       false,
        polyline:     false,
        circlemarker: false,
      },
      edit: { featureGroup: drawnItems },
    });
    map.addControl(drawControl);

    const onCreate = (e) => {
      drawnItems.clearLayers();
      drawnItems.addLayer(e.layer);
      map.dragging.enable();
      onShapeDrawn(e.layer.toGeoJSON().geometry);
    };

    const onDeleted = () => {
      map.dragging.enable();
      onShapeDrawn(null);
    };

    const onDrawStart = () => { map.dragging.disable(); };
    const onDrawStop  = () => { map.dragging.enable(); };

    map.on(L.Draw.Event.CREATED,    onCreate);
    map.on(L.Draw.Event.DELETED,    onDeleted);
    map.on(L.Draw.Event.DRAWSTART,  onDrawStart);
    map.on(L.Draw.Event.DRAWSTOP,   onDrawStop);

    return () => {
      map.off(L.Draw.Event.CREATED,   onCreate);
      map.off(L.Draw.Event.DELETED,   onDeleted);
      map.off(L.Draw.Event.DRAWSTART, onDrawStart);
      map.off(L.Draw.Event.DRAWSTOP,  onDrawStop);
      map.dragging.enable();
      map.removeControl(drawControl);
      map.removeLayer(drawnItems);
      drawnItemsRef.current = null;
      if (clearRef) clearRef.current = null;
      if (showRef)  showRef.current  = null;
    };
  }, [map]); // eslint-disable-line react-hooks/exhaustive-deps

  return null;
}

// PlotPicker — small gray context-menu style list of the plots under a click.
const PICKER_WIDTH = 240;
function plotLabel(props, plotId) {
  return props.plot_name || `Plot ${plotId}`;
}
function plotSubLabel(props) {
  return [props.campaign_name, props.plot_method, props.site_id].filter(Boolean).join(' · ');
}
function PickerHeader({ children, top }) {
  return (
    <Box sx={{ px: 1.25, py: 0.25, color: '#555', fontSize: 11, borderBottom: '1px solid #c8c8c8', mb: 0.25, ...(top ? {} : { borderTop: '1px solid #c8c8c8', mt: 0.5 }) }}>
      {children}
    </Box>
  );
}
function PlotPicker({ picker, containerRef, onPick, onClose, highlightRef, granuleInfo, onPickGranule, granulePreviewRef }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  // A preview left on when the picker closes (Escape, map move) is cleared.
  useEffect(() => () => granulePreviewRef?.current?.(null), [granulePreviewRef]);

  // Keep the menu inside the map: flip left/up when it would overflow.
  const box = containerRef.current?.getBoundingClientRect();
  const maxH = 260;
  let left = picker.x + 6;
  let top  = picker.y + 6;
  if (box) {
    if (left + PICKER_WIDTH > box.width) left = Math.max(4, picker.x - PICKER_WIDTH - 6);
    if (top + maxH > box.height) top = Math.max(4, box.height - maxH - 4);
  }

  return (
    <Box
      onMouseDown={(e) => e.stopPropagation()}
      onWheel={(e) => e.stopPropagation()}
      sx={{
        position: 'absolute', left, top, zIndex: 1100, width: PICKER_WIDTH, maxHeight: maxH,
        overflowY: 'auto', bgcolor: '#f0f0f0', border: '1px solid #a0a0a0',
        boxShadow: '2px 2px 6px rgba(0,0,0,0.35)', py: 0.5, fontSize: 12,
      }}
    >
      {picker.granuleIds && (
        <>
          <PickerHeader top>Choose a date ({picker.granuleIds.length})</PickerHeader>
          {[...picker.granuleIds]
            .sort((a, b) => granuleSortKey(granuleInfo?.[b], b).localeCompare(granuleSortKey(granuleInfo?.[a], a)))
            .map((gid) => (
              <Box
                key={gid}
                onClick={() => { granulePreviewRef.current?.(null); onPickGranule(gid); }}
                onMouseEnter={() => granulePreviewRef.current?.(gid)}
                onMouseLeave={() => granulePreviewRef.current?.(null)}
                sx={{ px: 1.25, py: 0.4, cursor: 'default', '&:hover': { bgcolor: '#d6d6d6' } }}
              >
                <Box sx={{ color: '#111', whiteSpace: 'nowrap' }}>{granuleWhen(granuleInfo?.[gid], gid)}</Box>
                <Box sx={{ color: '#666', fontSize: 11, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                  {[granuleInfo?.[gid]?.sensor_name, gid].filter(Boolean).join(' · ')}
                </Box>
              </Box>
            ))}
        </>
      )}
      {picker.plots.length > 0 && (
        <PickerHeader top={!picker.granuleIds}>
          {picker.granuleIds ? `Other plots here (${picker.plots.length})` : `${picker.plots.length} plots here`}
        </PickerHeader>
      )}
      {picker.plots.map(({ plotId, properties }) => (
        <Box
          key={plotId}
          onClick={() => { highlightRef.current?.(plotId, false); onPick(plotId); }}
          onMouseEnter={() => highlightRef.current?.(plotId, true)}
          onMouseLeave={() => highlightRef.current?.(plotId, false)}
          sx={{ px: 1.25, py: 0.4, cursor: 'default', '&:hover': { bgcolor: '#d6d6d6' } }}
        >
          <Box sx={{ color: '#111', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
            {plotLabel(properties, plotId)}
          </Box>
          {plotSubLabel(properties) && (
            <Box sx={{ color: '#666', fontSize: 11, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
              {plotSubLabel(properties)}
            </Box>
          )}
        </Box>
      ))}
    </Box>
  );
}

// Style for query results — default Leaflet blue
const RESULT_STYLE = {};

// Style for uploaded GeoJSON filter boundary
const FILTER_STYLE = {
  color:       '#0D3E70',
  weight:      2,
  opacity:     1,
  fillColor:   '#436B9B',
  fillOpacity: 0.4,
};

/**
 * MapView
 *
 * Props (all optional):
 *   mapData          : GeoJSON FeatureCollection — query results
 *   filterData       : GeoJSON FeatureCollection — filter boundary
 *   center           : [lat, lng]
 *   zoom             : number
 *   defaultCollapsed : bool
 *   height           : number (px)
 *   onFeatureClick   : (plotId) => void  — called when a result feature is clicked
 *   onShapeDrawn     : (geojson) => void — called when user draws/uploads a polygon
 */
function MapView({
  mapData, filterData, center, zoom,
  defaultCollapsed = false, height = 500,
  onFeatureClick, onShapeDrawn, clearDrawnRef, drawnShape, selectedPlotId,
  selectedGranuleId, onGranuleSelect, granuleInfo, granulePreviewRef: granulePreviewRefProp, footprints,
}) {
  const [resultKey, setResultKey]       = useState(0);
  const [filterKey, setFilterKey]       = useState(0);
  const [showResults, setShowResults]   = useState(true);
  const [showFilter, setShowFilter]     = useState(true);
  const [showDrawn, setShowDrawn]       = useState(true);
  const [collapsed, setCollapsed]       = useState(defaultCollapsed);
  const [recenterTrigger, setRecenterTrigger] = useState(0);
  const showDrawnRef = useRef(null);
  const [picker, setPicker] = useState(null);   // { x, y, plots } when a click hits several plots
  const [scrollHint, setScrollHint] = useState(false);
  const hintTimer = useRef(null);
  const showScrollHint = React.useCallback(() => {
    setScrollHint(true);
    clearTimeout(hintTimer.current);
    hintTimer.current = setTimeout(() => setScrollHint(false), 1200);
  }, []);
  useEffect(() => () => clearTimeout(hintTimer.current), []);
  const mapBoxRef    = useRef(null);
  const highlightRef = useRef(null);
  const ownPreviewRef = useRef(null);
  const granulePreviewRef = granulePreviewRefProp ?? ownPreviewRef;
  const [showFootprints, setShowFootprints] = useState(true);

  // Escape: back from one granule to all of the plot's shapes.
  useEffect(() => {
    if (!selectedGranuleId || !onGranuleSelect) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') onGranuleSelect(null); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [selectedGranuleId, onGranuleSelect]);
  useEffect(() => { setPicker(null); }, [selectedPlotId, selectedGranuleId]);

  const fpData = footprints?.data?.footprints;
  const fpCurrent = footprints && footprints.plotId === selectedPlotId && footprints.granuleId === selectedGranuleId;

  useEffect(() => { if (mapData)    { setResultKey(prev => prev + 1); setShowResults(true); } setPicker(null); }, [mapData]);
  useEffect(() => { if (filterData) { setFilterKey(prev => prev + 1); setShowFilter(true);  } }, [filterData]);
  useEffect(() => { if (drawnShape) { setShowDrawn(true); showDrawnRef.current?.(true); } }, [drawnShape]);

  const handleToggleDrawn = () => {
    const next = !showDrawn;
    setShowDrawn(next);
    showDrawnRef.current?.(next);
  };

  return (
    <Paper elevation={2} sx={{ mb: 3, overflow: 'visible', borderRadius: 1 }}>
      <Box sx={{ bgcolor: 'grey.100', p: { xs: 1, sm: 2 }, borderBottom: collapsed ? 'none' : '1px solid', borderColor: 'divider', position: 'relative', zIndex: 1, borderRadius: '4px 4px 0 0' }}>
        {/* Row 1 — title + collapse */}
        <Stack direction="row" spacing={1} alignItems="center">
          <MapIcon color="primary" fontSize="small" />
          <Typography variant="h6" sx={{ fontSize: { xs: '1rem', sm: '1.25rem' } }}>Map View</Typography>
          {mapData && !collapsed && (
            <Typography variant="caption" color="text.secondary">
              {mapData.features?.length || 0} features
            </Typography>
          )}
          <Box sx={{ flex: 1 }} />
          <IconButton size="small" onClick={() => setCollapsed(v => !v)}>
            {collapsed ? <ExpandMoreIcon /> : <ExpandLessIcon />}
          </IconButton>
        </Stack>

        {/* Row 2 — layer controls, only when expanded */}
        {!collapsed && (
          <Stack direction="row" spacing={0.5} alignItems="center" flexWrap="wrap" sx={{ mt: 1, gap: 0.5 }}>
            {drawnShape && (
              <Chip
                label="Drawn area"
                size="small"
                onClick={handleToggleDrawn}
                sx={{
                  bgcolor:    showDrawn ? 'success.main' : 'transparent',
                  color:      showDrawn ? 'success.contrastText' : 'success.main',
                  border:     '1px solid',
                  borderColor: 'success.main',
                  cursor:     'pointer',
                  fontWeight: 500,
                  '&:hover': { bgcolor: '#36633A', borderColor: '#36633A', color: '#ffffff' },
                }}
              />
            )}
            {filterData && (
              <Chip
                label="Filter boundary"
                size="small"
                onClick={() => setShowFilter(v => !v)}
                sx={{
                  bgcolor:    showFilter ? '#0D3E70' : 'transparent',
                  color:      showFilter ? '#ffffff' : '#0D3E70',
                  border:     '1px solid',
                  borderColor: '#0D3E70',
                  cursor:     'pointer',
                  fontWeight: 500,
                  '&:hover': { bgcolor: '#1A2A42', borderColor: '#1A2A42', color: '#ffffff' },
                }}
              />
            )}
            {fpCurrent && fpData && (
              <Chip
                label="Pixel footprints"
                size="small"
                onClick={() => setShowFootprints(v => !v)}
                sx={{
                  bgcolor:    showFootprints ? '#00A3B8' : 'transparent',
                  color:      showFootprints ? '#ffffff' : '#00A3B8',
                  border:     '1px solid',
                  borderColor: '#00A3B8',
                  cursor:     'pointer',
                  fontWeight: 500,
                  '&:hover': { bgcolor: '#007F8F', borderColor: '#007F8F', color: '#ffffff' },
                }}
              />
            )}
            {mapData && (
              <Chip
                label="Query results"
                size="small"
                onClick={() => setShowResults(v => !v)}
                sx={{
                  bgcolor:    showResults ? 'secondary.main' : 'transparent',
                  color:      showResults ? 'secondary.contrastText' : 'secondary.main',
                  border:     '1px solid',
                  borderColor: 'secondary.main',
                  cursor:     'pointer',
                  fontWeight: 500,
                  '&:hover': { bgcolor: '#087099', borderColor: '#087099', color: '#ffffff' },
                }}
              />
            )}
          </Stack>
        )}
      </Box>
      <Collapse in={!collapsed}>
        <Box ref={mapBoxRef} sx={{ height, position: 'relative' }}>
          <MapContainer
            center={center}
            zoom={zoom}
            maxZoom={22}
            scrollWheelZoom={false}
            style={{ height: '100%', width: '100%' }}
            attributionControl={false}
          >
            <TileLayer
              url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
              maxZoom={22}
              maxNativeZoom={19}
            />
            <ScaleControl position="bottomright" imperial={false} />
            <ResizeWatcher />
            <CtrlScrollZoom onHint={showScrollHint} />
            <RecenterControl onRecenter={() => setRecenterTrigger(v => v + 1)} />
            <MapUpdater mapData={mapData ?? filterData} center={center} zoom={zoom} recenterTrigger={recenterTrigger} />

            {onShapeDrawn && <DrawControl onShapeDrawn={onShapeDrawn} clearRef={clearDrawnRef} showRef={showDrawnRef} />}

            {filterData && showFilter && (
              <GeoJSON data={filterData} key={filterKey} style={FILTER_STYLE} />
            )}

            {mapData && showResults && !onFeatureClick && (
              <GeoJSON data={mapData} key={resultKey} style={RESULT_STYLE} />
            )}
            {mapData && showResults && onFeatureClick && (
              <FeatureClickHandler
                mapData={mapData}
                onFeatureClick={onFeatureClick}
                onMultiHit={setPicker}
                highlightRef={highlightRef}
                selectedPlotId={selectedPlotId}
                resultKey={resultKey}
                selectedGranuleId={selectedGranuleId}
                onGranuleSelect={onGranuleSelect}
                granulePreviewRef={granulePreviewRef}
              />
            )}
            {/* Above the plot shapes; not clickable, so clicks reach the plots underneath. */}
            <Pane name="pixel-footprints" style={{ zIndex: 450 }}>
              {fpCurrent && fpData && showFootprints && showResults && (
                <GeoJSON
                  key={`${footprints.plotId}|${footprints.granuleId}`}
                  data={fpData}
                  interactive={false}
                  style={(f) => (f.properties?.shade_mask ? FOOTPRINT_SHADE_STYLE : FOOTPRINT_STYLE)}
                />
              )}
            </Pane>
          </MapContainer>
          {/* Chosen granule: what is shown, and how to get back */}
          {selectedGranuleId && selectedPlotId != null && showResults && (
            <Box sx={{
              position: 'absolute', left: 8, bottom: 8, zIndex: 1000, maxWidth: 'calc(100% - 120px)',
              bgcolor: 'rgba(255,255,255,0.9)', borderRadius: 1, px: 1, py: 0.5, boxShadow: 1,
            }}>
              <Typography variant="caption" sx={{ display: 'block', fontWeight: 600 }}>
                {granuleWhen(granuleInfo?.[selectedGranuleId], selectedGranuleId)}
                {granuleInfo?.[selectedGranuleId]?.sensor_name ? ` · ${granuleInfo[selectedGranuleId].sensor_name}` : ''}
              </Typography>
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
                {!fpCurrent || footprints.loading ? 'Loading pixels…'
                  : footprints.error ? `Pixels unavailable: ${footprints.error}`
                  : `${footprints.data.pixel_count} pixel${footprints.data.pixel_count === 1 ? '' : 's'} · ${footprints.data.gsd} m${footprints.data.truncated ? ' (first 20,000)' : ''}`}
                {' · click plot or Esc for all dates'}
              </Typography>
            </Box>
          )}
          {picker && showResults && (
            <PlotPicker
              picker={picker}
              containerRef={mapBoxRef}
              highlightRef={highlightRef}
              onPick={(plotId) => { setPicker(null); startTransition(() => onFeatureClick(plotId)); }}
              onClose={() => setPicker(null)}
              granuleInfo={granuleInfo}
              granulePreviewRef={granulePreviewRef}
              onPickGranule={(gid) => { setPicker(null); onGranuleSelect?.(gid); }}
            />
          )}
          {/* Shown briefly when someone scrolls over the map without Ctrl/⌘ */}
          <Box sx={{
            position: 'absolute', inset: 0, zIndex: 1050, pointerEvents: 'none',
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            bgcolor: 'rgba(0,0,0,0.35)', opacity: scrollHint ? 1 : 0, transition: 'opacity 0.25s',
          }}>
            <Typography sx={{ color: '#fff', fontWeight: 500, textShadow: '0 1px 3px rgba(0,0,0,0.6)' }}>
              Use {typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl'} + scroll to zoom the map
            </Typography>
          </Box>
          {/* CRS badge — top right */}
          <Box sx={{
            position: 'absolute', top: 8, right: 8, zIndex: 1000,
            bgcolor: 'rgba(255,255,255,0.5)', borderRadius: 1,
            px: 0.25, py: 0, pointerEvents: 'none',
          }}>
            <Typography variant="caption" sx={{ fontSize: '0.65rem', color: 'text.secondary', fontFamily: 'monospace' }}>
              EPSG:4326
            </Typography>
          </Box>
        </Box>
      </Collapse>
    </Paper>
  );
}

export default MapView;
