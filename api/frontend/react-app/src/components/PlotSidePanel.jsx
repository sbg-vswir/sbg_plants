import React, { useState, useEffect } from 'react';
import {
  Box, Paper, Typography, Stack, Divider, IconButton, Collapse,
  Table, TableBody, TableCell, TableHead, TableRow, useMediaQuery, useTheme,
  Tabs, Tab,
} from '@mui/material';
import {
  Close as CloseIcon,
  ExpandMore as ExpandMoreIcon,
  ExpandLess as ExpandLessIcon,
} from '@mui/icons-material';

const MISSING = new Set(['not recorded', 'not collected', 'unknown', 'n/a', '']);
const present  = (v) => v != null && !MISSING.has(String(v).toLowerCase().trim());
const dateStr  = (v) => (v ? String(v).slice(0, 10) : null);

function Row({ label, value, alwaysShow }) {
  if (!alwaysShow && !present(value) && value !== 0) return null;
  return (
    <Stack direction="row" spacing={1} sx={{ py: 0.25 }}>
      <Typography variant="caption" color="text.secondary" sx={{ minWidth: 120, flexShrink: 0 }}>
        {label}
      </Typography>
      <Typography variant="caption">{value ?? '—'}</Typography>
    </Stack>
  );
}

function SectionHeader({ title, count }) {
  return (
    <Typography variant="subtitle2" color="text.secondary" sx={{ mb: 1 }}>
      {title} ({count})
    </Typography>
  );
}

const GranuleCard = React.forwardRef(function GranuleCard({ g, open, onToggle, plotId, selected, onHover }, ref) {
  const pixelCount = (g.plot_pixel_map && plotId != null)
    ? (g.plot_pixel_map[String(plotId)] ?? null)
    : null;
  return (
    <Box ref={ref} sx={{ borderRadius: 1, border: selected ? '2px solid #CE9E4A' : '1px solid', borderColor: selected ? '#CE9E4A' : 'grey.200' }}>
      <Box
        sx={{ px: 1.5, py: 1, cursor: 'pointer', bgcolor: selected ? '#F6E9C9' : 'grey.50', borderRadius: open ? '4px 4px 0 0' : 1, '&:hover': { bgcolor: '#F6E9C9' } }}
        onClick={() => onToggle()}
        onMouseEnter={onHover ? () => onHover(true) : undefined}
        onMouseLeave={onHover ? () => onHover(false) : undefined}
      >
        {/* Row 1: granule ID + chevron */}
        <Stack direction="row" alignItems="flex-start" justifyContent="space-between">
          <Typography variant="caption" sx={{
            fontWeight: 600, fontFamily: 'monospace',
            wordBreak: 'break-all', overflowWrap: 'anywhere',
            flex: 1, mr: 0.5, lineHeight: 1.4,
          }}>
            {g.granule_id}
          </Typography>
          <IconButton size="small" tabIndex={-1} sx={{ flexShrink: 0, mt: -0.5 }}>
            {open ? <ExpandLessIcon fontSize="small" /> : <ExpandMoreIcon fontSize="small" />}
          </IconButton>
        </Stack>
        {/* Row 2: date · conditions · px */}
        <Stack direction="row" spacing={0.5} sx={{ mt: 0.25, flexWrap: 'wrap', gap: 0.25 }}>
          <Typography variant="caption" color="text.secondary">
            {dateStr(g.acquisition_date) ?? '—'}
            {g.acquisition_start_time ? ` ${String(g.acquisition_start_time).slice(0, 5)}` : ''}
          </Typography>
          <Typography variant="caption" color="text.secondary">
            · {g.cloudy_conditions ?? '—'}
          </Typography>
          {pixelCount !== null && (
            <Typography variant="caption" color="text.secondary">· {pixelCount} px</Typography>
          )}
        </Stack>
      </Box>
      <Collapse in={open}>
        <Box sx={{ px: 1.5, pb: 1.5, pt: 0.5, bgcolor: 'white' }}>
          <Row label="Campaign" value={g.campaign_name} />
          <Row label="Sensor"   value={g.sensor_name} />
          <Row label="Date"     value={dateStr(g.acquisition_date)} />
          <Row label="Time"     value={g.acquisition_start_time} />
          <Row label="Cloud conditions" value={g.cloudy_conditions ?? '—'} alwaysShow />
          <Row label="Cloud type"       value={present(g.cloud_type) ? g.cloud_type : null} />
          <Row label="Pixels"           value={pixelCount} />
        </Box>
      </Collapse>
    </Box>
  );
});

function PlotSidePanel({ plotId, traits, granules, onClose }) {
  const [open, setOpen] = useState(true);
  const [openGranuleIdx, setOpenGranuleIdx] = useState(null);
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));

  useEffect(() => { setOpenGranuleIdx(null); setOpen(true); }, [plotId]);

  if (!plotId) return null;

  const plotName = traits[0]?.plot_name;

  return (
    <Paper elevation={2} sx={{ width: '100%', p: { xs: 1.5, sm: 2 } }}>
      {/* Header */}
      <Stack direction="row" alignItems="center" justifyContent="space-between" sx={{ mb: open ? 1.5 : 0 }}>
        <Typography variant="h6" sx={{ fontWeight: 600, lineHeight: 1.2 }}>
          {present(plotName) ? plotName : `Plot ${plotId}`}
        </Typography>
        <Stack direction="row">
          <IconButton size="small" onClick={() => setOpen(v => !v)} aria-label={open ? 'Collapse' : 'Expand'}>
            {open ? <ExpandLessIcon /> : <ExpandMoreIcon />}
          </IconButton>
          <IconButton size="small" onClick={onClose} aria-label="Close"><CloseIcon /></IconButton>
        </Stack>
      </Stack>

      <Collapse in={open}>
      <Divider sx={{ mb: 1.5 }} />

      {/* Body — row on desktop, column on mobile */}
      <Stack
        direction={{ xs: 'column', md: 'row' }}
        spacing={1.5}
        alignItems="flex-start"
        divider={isMobile ? <Divider flexItem /> : <Divider orientation="vertical" flexItem />}
      >
        {/* Trait measurements */}
        <Box sx={{ flex: '0 0 55%', minWidth: 0, width: { xs: '100%', md: 'auto' } }}>
          <SectionHeader
            title="Trait measurements"
            count={traits.length}
          />
          <Box>
            {traits.length === 0 ? (
              <Typography variant="body2" color="text.secondary">
                No trait measurements for this plot.
              </Typography>
            ) : (
              <Box sx={{ overflowX: 'auto', maxHeight: 320, overflowY: 'auto' }}>
                <Table size="small" stickyHeader>
                  <TableHead>
                    <TableRow>
                      {[
                        'Trait', 'Value', 'Units', 'Date', 'Sample', 'Taxa',
                        'Veg/Cover type', 'Phenophase', 'FC class', 'FC %',
                        'Canopy pos.', 'Plot veg type', 'Cover method',
                      ].map(h => (
                        <TableCell key={h} sx={{ fontWeight: 600, whiteSpace: 'nowrap' }}>{h}</TableCell>
                      ))}
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {traits.map((t, i) => (
                      <TableRow key={i} sx={{ '&:hover': { bgcolor: '#F6E9C9' } }}>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{present(t.trait)              ? t.trait              : '—'}</TableCell>
                        <TableCell>                                {t.value != null              ? t.value              : '—'}</TableCell>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{present(t.units)              ? t.units              : '—'}</TableCell>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{dateStr(t.collection_date)    ?? '—'                     }</TableCell>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{present(t.sample_name)        ? t.sample_name        : '—'}</TableCell>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{present(t.taxa)               ? t.taxa               : '—'}</TableCell>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{present(t.veg_or_cover_type)  ? t.veg_or_cover_type  : '—'}</TableCell>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{present(t.phenophase)         ? t.phenophase         : '—'}</TableCell>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{present(t.sample_fc_class)    ? t.sample_fc_class    : '—'}</TableCell>
                        <TableCell>                                {t.sample_fc_percent != null  ? t.sample_fc_percent  : '—'}</TableCell>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{present(t.canopy_position)    ? t.canopy_position    : '—'}</TableCell>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{present(t.plot_veg_type)      ? t.plot_veg_type      : '—'}</TableCell>
                        <TableCell sx={{ whiteSpace: 'nowrap' }}>{present(t.subplot_cover_method) ? t.subplot_cover_method : '—'}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </Box>
            )}
          </Box>
        </Box>

        {/* Overlapping granules */}
        <Box sx={{ flex: '1 1 0%', minWidth: 0, width: { xs: '100%', md: 'auto' } }}>
          <SectionHeader
            title="Overlapping granules"
            count={granules.length}
          />
          <Box>
            {granules.length === 0 ? (
              <Typography variant="body2" color="text.secondary">
                No overlapping granules for this plot.
              </Typography>
            ) : (
              <Stack spacing={1} sx={{ maxHeight: { xs: 'none', md: 400 }, overflowY: { xs: 'visible', md: 'auto' }, pr: 0.5 }}>
                {granules.map((g, i) => (
                  <GranuleCard
                    key={i}
                    g={g}
                    open={openGranuleIdx === i}
                    onToggle={() => setOpenGranuleIdx(openGranuleIdx === i ? null : i)}
                    plotId={plotId}
                  />
                ))}
              </Stack>
            )}
          </Box>
        </Box>
      </Stack>
      </Collapse>
    </Paper>
  );
}

// ── Pane layout: sits beside the map at the map's height, scrolls inside ──────

// Group trait rows into samples: one entry per (sample_name, collection_date).
function groupSamples(traits) {
  const bySample = new Map();
  traits.forEach((t) => {
    const key = `${t.sample_name ?? ''}|${dateStr(t.collection_date) ?? ''}`;
    if (!bySample.has(key)) bySample.set(key, { key, first: t, traits: [] });
    bySample.get(key).traits.push(t);
  });
  return [...bySample.values()].sort((x, y) =>
    String(dateStr(y.first.collection_date) ?? '').localeCompare(String(dateStr(x.first.collection_date) ?? ''))
    || String(x.first.sample_name ?? '').localeCompare(String(y.first.sample_name ?? '')));
}

// Value as shown in the sample pane: missing values read "not recorded".
const orNotRecorded = (v) => (v == null || String(v).trim() === '' ? 'not recorded' : v);

// One sample: taxa in bold, then sample name · date · trait count; click to see
// the sample's details and its traits.
function SampleItem({ sample, open, onToggle }) {
  const s = sample.first;
  return (
    <Box sx={{ borderBottom: '1px solid', borderColor: 'divider' }}>
      <Stack
        direction="row" alignItems="center" spacing={1}
        onClick={onToggle}
        sx={{ py: 0.75, px: 0.5, cursor: 'pointer', '&:hover': { bgcolor: '#F6E9C9' } }}
      >
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography variant="body2" sx={{ fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            Taxa: {orNotRecorded(s.taxa)}
          </Typography>
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {[
              `Sample ${orNotRecorded(s.sample_name)}`,
              dateStr(s.collection_date),
              `${sample.traits.length} trait${sample.traits.length === 1 ? '' : 's'}`,
            ].filter(Boolean).join(' · ')}
          </Typography>
        </Box>
        {open ? <ExpandLessIcon fontSize="small" color="action" /> : <ExpandMoreIcon fontSize="small" color="action" />}
      </Stack>
      <Collapse in={open} unmountOnExit>
        <Box sx={{ px: 1, pb: 1.25 }}>
          {/* Every field is listed; missing ones read "not recorded" */}
          <Row alwaysShow label="Veg/Cover type" value={orNotRecorded(s.veg_or_cover_type)} />
          <Row alwaysShow label="Phenophase"     value={orNotRecorded(s.phenophase)} />
          <Row alwaysShow label="Plant status"   value={orNotRecorded(s.plant_status)} />
          <Row alwaysShow label="Canopy pos."    value={orNotRecorded(s.canopy_position)} />
          <Row alwaysShow label="FC class"       value={orNotRecorded(s.sample_fc_class)} />
          <Row alwaysShow label="FC %"           value={orNotRecorded(s.sample_fc_percent)} />
          <Row alwaysShow label="Handling"       value={orNotRecorded(s.handling)} />
          <Row alwaysShow label="Plot veg type"  value={orNotRecorded(s.plot_veg_type)} />
          <Row alwaysShow label="Cover method"   value={orNotRecorded(s.subplot_cover_method)} />
          <Table size="small" sx={{ mt: 1, '& td, & th': { px: 0.75, py: 0.4 } }}>
            <TableHead>
              <TableRow>
                <TableCell sx={{ fontWeight: 600 }}>Trait</TableCell>
                <TableCell sx={{ fontWeight: 600 }} align="right">Value</TableCell>
                <TableCell sx={{ fontWeight: 600 }}>Units</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {sample.traits.map((t, i) => (
                <TableRow key={i}>
                  <TableCell>{present(t.trait) ? t.trait : '—'}</TableCell>
                  <TableCell align="right">{t.value != null ? t.value : '—'}</TableCell>
                  <TableCell sx={{ color: 'text.secondary' }}>{present(t.units) ? t.units : ''}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Box>
      </Collapse>
    </Box>
  );
}

export function PlotDetailsPane({
  plotId, plotName: plotNameProp, traits, granules, onClose, height,
  selectedGranuleId, onSelectGranule, onPreviewGranule,
}) {
  const [tab, setTab] = useState(0);   // 0 = traits, 1 = granules; kept when switching plots
  const [openSampleKey, setOpenSampleKey] = useState(null);
  const [openGranuleIdx, setOpenGranuleIdx] = useState(null);
  const samples = React.useMemo(() => groupSamples(traits), [traits]);
  // Newest first, like the map's date picker.
  const sortedGranules = React.useMemo(() => [...granules].sort((a, b) =>
    `${b.acquisition_date ?? ''} ${b.acquisition_start_time ?? ''}`.localeCompare(`${a.acquisition_date ?? ''} ${a.acquisition_start_time ?? ''}`)),
  [granules]);
  const cardRefs = React.useRef({});

  useEffect(() => { setOpenSampleKey(null); setOpenGranuleIdx(null); }, [plotId]);

  // A granule chosen on the map: show the Granules tab with its card open and in view.
  useEffect(() => {
    if (!selectedGranuleId) return;
    setTab(1);
    const idx = sortedGranules.findIndex(g => g.granule_id === selectedGranuleId);
    if (idx >= 0) setOpenGranuleIdx(idx);
    const id = requestAnimationFrame(() => cardRefs.current[selectedGranuleId]?.scrollIntoView({ block: 'nearest', behavior: 'smooth' }));
    return () => cancelAnimationFrame(id);
  }, [selectedGranuleId, sortedGranules]);

  if (!plotId) {
    return (
      <Paper elevation={2} sx={{ height, display: 'flex', alignItems: 'center', justifyContent: 'center', p: 3 }}>
        <Typography variant="body2" color="text.secondary" align="center">
          Click a plot on the map to see its traits and granules.
        </Typography>
      </Paper>
    );
  }

  const plotName = plotNameProp ?? traits[0]?.plot_name;

  return (
    <Paper elevation={2} sx={{ height, display: 'flex', flexDirection: 'column', minWidth: 0 }}>
      <Stack direction="row" alignItems="center" justifyContent="space-between" sx={{ px: 2, pt: 1.25, flexShrink: 0 }}>
        <Typography variant="h6" sx={{ fontWeight: 600, lineHeight: 1.2, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
          {present(plotName) ? plotName : `Plot ${plotId}`}
        </Typography>
        <IconButton size="small" onClick={onClose} aria-label="Close"><CloseIcon /></IconButton>
      </Stack>

      <Box sx={{ borderBottom: 1, borderColor: 'divider', px: 2, flexShrink: 0 }}>
        <Tabs value={tab} onChange={(_, v) => setTab(v)}>
          <Tab label={`Samples (${samples.length})`} />
          <Tab label={`Granules (${granules.length})`} />
        </Tabs>
      </Box>

      <Box sx={{ flex: 1, overflowY: 'auto', px: 2, py: 1.5 }}>
        {tab === 0 && (samples.length === 0 ? (
          <Typography variant="body2" color="text.secondary">
            No samples for this plot.
          </Typography>
        ) : (
          <Box>
            {samples.map((smp) => (
              <SampleItem
                key={smp.key}
                sample={smp}
                open={openSampleKey === smp.key}
                onToggle={() => setOpenSampleKey(openSampleKey === smp.key ? null : smp.key)}
              />
            ))}
          </Box>
        ))}

        {tab === 1 && (granules.length === 0 ? (
          <Typography variant="body2" color="text.secondary">
            No overlapping granules for this plot.
          </Typography>
        ) : (
          <Stack spacing={1}>
            {onSelectGranule && (
              <Typography variant="caption" color="text.secondary">
                Click a granule to show its shape of this plot and its pixels on the map.
              </Typography>
            )}
            {sortedGranules.map((g, i) => (
              <GranuleCard
                key={g.granule_id ?? i}
                ref={(el) => { if (g.granule_id) cardRefs.current[g.granule_id] = el; }}
                g={g}
                open={openGranuleIdx === i}
                selected={selectedGranuleId != null && g.granule_id === selectedGranuleId}
                onToggle={() => {
                  const closing = openGranuleIdx === i;
                  setOpenGranuleIdx(closing ? null : i);
                  if (onSelectGranule) {
                    onPreviewGranule?.(null);
                    onSelectGranule(closing && g.granule_id === selectedGranuleId ? null : g.granule_id);
                  }
                }}
                onHover={onPreviewGranule ? (on) => onPreviewGranule(on ? g.granule_id : null) : undefined}
                plotId={plotId}
              />
            ))}
          </Stack>
        ))}
      </Box>
    </Paper>
  );
}

export default PlotSidePanel;
