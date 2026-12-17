import React, { useState, useRef, useMemo } from 'react';
import {
  Box, Stack, Button, CircularProgress, Alert,
  Typography, Divider, Paper, ToggleButtonGroup, ToggleButton,
  Tooltip, IconButton, Drawer, useMediaQuery, useTheme,
} from '@mui/material';
import {
  Search as SearchIcon,
  NavigateBefore as PrevIcon,
  NavigateNext as NextIcon,
  Download as DownloadIcon,
  GraphicEq as SpectraIcon,
  RestartAlt as ResetIcon,
  ChevronLeft as CollapseIcon,
  ChevronRight as ExpandIcon,
  FilterList as FilterIcon,
} from '@mui/icons-material';

import Navbar from '../components/Navbar';
import MapView from '../components/MapView';
import LinkedFilterPanel from '../components/LinkedFilterPanel';
import { PlotDetailsPane } from '../components/PlotSidePanel';
import LinkedDataTable from '../components/LinkedDataTable';
import CitationsPanel from '../components/CitationsPanel';
import SpectraJobStatus from '../components/SpectraJobStatus';
import StagingToggle from '../components/StagingToggle';
import SpectraControls from '../components/SpectraControls';

import { useLinkedQuery } from '../hooks/useLinkedQuery';
import { useSpectraExtraction } from '../hooks/useSpectraExtraction';

function LinkedQueryPage() {
  const q = useLinkedQuery();
  // granule_id -> granule row, for date labels on the map.
  const granuleInfo = useMemo(
    () => Object.fromEntries((q.granules || []).map(g => [g.granule_id, g])),
    [q.granules],
  );
  const clearDrawnRef = useRef(null);
  // Shared by the map and the Granules tab: previews a granule's shape of the selected plot.
  const granulePreviewRef = useRef(null);
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));

  const [mobileFilterOpen, setMobileFilterOpen] = useState(false);
  const [extractDisabled, setExtractDisabled] = useState(false);
  const [downloadLoading, setDownloadLoading] = useState(false);

  const spectra = useSpectraExtraction(
    q.getPixelRanges,
    q.setError,
    setExtractDisabled,
  );

  const handleDownloadCSV = async () => {
    setDownloadLoading(true);
    try {
      const rows = await q.getMergedDownloadData();
      if (!rows.length) { q.setError('No data to download'); return; }
      const cols = Object.keys(rows[0]);
      const lines = [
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
      const blob = new Blob(['\uFEFF' + lines], { type: 'text/csv;charset=utf-8;' });
      const url  = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'linked_query.csv';
      document.body.appendChild(link);
      link.click();
      URL.revokeObjectURL(url);
      document.body.removeChild(link);
    } catch (err) {
      q.setError(err.message ?? 'Download failed');
    } finally {
      setDownloadLoading(false);
    }
  };

  const hasResults = q.totalPlots > 0 || q.traits.length > 0 || q.granules.length > 0;
  const hasPrev    = q.offset > 0;
  const hasNext    = q.totalPlots > q.offset + q.limit;

  const resetAll = () => { q.handleReset(); spectra.reset(); setExtractDisabled(false); clearDrawnRef?.current?.(); };

  const filterProps = {
    campaignName: q.campaignName,
    setCampaignName: q.setCampaignName,
    traitFilters: q.traitFilters,
    setTraitFilters: q.setTraitFilters,
    granuleFilters: q.granuleFilters,
    setGranuleFilters: q.setGranuleFilters,
    geojsonContent: q.geojsonContent,
    setGeojsonContent: q.setUploadedGeojson,
    clearDrawnRef,
  };

  // Desktop: filters in a bar across the top of the page.
  const filterBar = (
    <Paper elevation={1} sx={{ px: 2.5, py: 2 }}>
      <Box sx={{ mb: 1.5, '&:empty': { display: 'none' } }}>
        <StagingToggle onToggle={resetAll} />
      </Box>
      <Box sx={{ pt: 0.5 }}>
        <LinkedFilterPanel {...filterProps} layout="bar" />
      </Box>
      <Stack direction="row" spacing={1.5} alignItems="center" sx={{ mt: 2 }}>
        <Button
          variant="contained"
          startIcon={q.loading ? <CircularProgress size={16} color="inherit" /> : <SearchIcon />}
          onClick={q.handleApply}
          disabled={q.loading}
        >
          Apply
        </Button>
        <Button variant="contained" color="secondary" startIcon={<ResetIcon />} onClick={resetAll} disabled={q.loading}>
          Reset
        </Button>
        {hasResults && (
          <Typography variant="body2" color="text.secondary" sx={{ whiteSpace: 'nowrap' }}>
            {q.totalPlots} plots matched
          </Typography>
        )}
      </Stack>
    </Paper>
  );

  // Mobile: the original vertical panel, in a drawer.
  const filterContent = (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2, px: 2, pb: 2, pt: isMobile ? 2 : 0, flex: 1, overflowY: 'auto' }}>
      <StagingToggle onToggle={resetAll} />
      <LinkedFilterPanel {...filterProps} />
      <Divider />
      <Button
        variant="contained"
        startIcon={q.loading ? <CircularProgress size={16} color="inherit" /> : <SearchIcon />}
        onClick={() => { q.handleApply(); if (isMobile) setMobileFilterOpen(false); }}
        disabled={q.loading}
        fullWidth
      >
        Apply
      </Button>
      <Button
        variant="contained"
        color="secondary"
        startIcon={<ResetIcon />}
        onClick={resetAll}
        disabled={q.loading}
        fullWidth
      >
        Reset
      </Button>
      {hasResults && (
        <Typography variant="body2" color="text.secondary">
          {q.totalPlots} plots matched
        </Typography>
      )}
    </Box>
  );

  const MAP_HEIGHT = 520;

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100vh' }}>
      <Navbar />

      {/* Mobile — filter drawer */}
      {isMobile && (
        <Drawer
          anchor="left"
          open={mobileFilterOpen}
          onClose={() => setMobileFilterOpen(false)}
          PaperProps={{ sx: { width: 300, mt: '56px', height: 'calc(100% - 56px)' } }}
        >
          {filterContent}
        </Drawer>
      )}

      <Box sx={{ flex: 1, overflowY: 'auto', mt: '56px' }}>
        <Box sx={{ maxWidth: { xl: 1920 }, mx: 'auto', p: { xs: 1, sm: 2 }, display: 'flex', flexDirection: 'column', gap: 2, minWidth: 0 }}>

          {/* Filters — bar on desktop, drawer button on mobile */}
          {isMobile ? (
            <Button
              variant="outlined"
              startIcon={<FilterIcon />}
              onClick={() => setMobileFilterOpen(true)}
              size="small"
              sx={{ alignSelf: 'flex-start' }}
            >
              Filters{hasResults ? ` · ${q.totalPlots} plots` : ''}
            </Button>
          ) : filterBar}

          {q.error && (
            <Alert severity="error" onClose={() => q.setError(null)}>{q.error}</Alert>
          )}
          {Object.entries(spectra.sensorStatuses ?? {}).some(([, s]) => s.error) && (
            <Alert severity="error">
              {Object.entries(spectra.sensorStatuses)
                .filter(([, s]) => s.error)
                .map(([key, s]) => `${key}: ${s.error}`)
                .join(' | ')}
            </Alert>
          )}

          {q.loading && (
            <Box sx={{ display: 'flex', justifyContent: 'center', pt: 4 }}>
              <CircularProgress />
            </Box>
          )}

          {!q.loading && q.hasQueried && q.totalPlots === 0 && (
            <Alert severity="info">No plots matched your filters.</Alert>
          )}

          {/* Map + plot details, side by side on desktop */}
          <Box sx={{ display: 'flex', flexDirection: { xs: 'column', md: 'row' }, gap: 2, alignItems: 'stretch' }}>
            <Box sx={{ flex: { md: '1 1 60%' }, minWidth: 0 }}>
              <MapView
                mapData={q.mapData}
                filterData={q.filterMapData}
                center={[39.5, -106]}
                zoom={6}
                onFeatureClick={q.setSelectedPlotId}
                selectedPlotId={q.selectedPlotId}
                selectedGranuleId={q.selectedGranuleId}
                onGranuleSelect={q.setSelectedGranuleId}
                granuleInfo={granuleInfo}
                granulePreviewRef={granulePreviewRef}
                footprints={q.footprints}
                onShapeDrawn={q.setDrawnGeojson}
                clearDrawnRef={clearDrawnRef}
                drawnShape={q.geojsonContent && q.geojsonIsDrawn ? q.geojsonContent : null}
                height={isMobile ? 280 : MAP_HEIGHT}
              />
            </Box>
            {isMobile ? (
              q.selectedPlotId && (
                <PlotDetailsPane
                  plotId={q.selectedPlotId}
                  plotName={q.selectedPlotName}
                  traits={q.selectedTraits}
                  granules={q.selectedGranules}
                  selectedGranuleId={q.selectedGranuleId}
                  onSelectGranule={q.setSelectedGranuleId}
                  onPreviewGranule={(gid) => granulePreviewRef.current?.(gid)}
                  onClose={() => q.setSelectedPlotId(null)}
                  height={420}
                />
              )
            ) : q.selectedPlotId && (
              // Only shown once a plot is clicked; until then (and after the X
              // closes it) the map takes the full width. The pane fills the
              // row's height (set by the map) and scrolls inside.
              <Box sx={{ flex: '0 0 38%', minWidth: 0, position: 'relative' }}>
                <Box sx={{ position: 'absolute', inset: 0 }}>
                  <PlotDetailsPane
                    plotId={q.selectedPlotId}
                    plotName={q.selectedPlotName}
                    traits={q.selectedTraits}
                    granules={q.selectedGranules}
                    selectedGranuleId={q.selectedGranuleId}
                    onSelectGranule={q.setSelectedGranuleId}
                    onPreviewGranule={(gid) => granulePreviewRef.current?.(gid)}
                    onClose={() => q.setSelectedPlotId(null)}
                    height="100%"
                  />
                </Box>
              </Box>
            )}
          </Box>

          {hasResults && (
            <SpectraControls
              q={q}
              spectra={spectra}
              hasPrev={hasPrev}
              hasNext={hasNext}
              extractDisabled={extractDisabled}
              downloadLoading={downloadLoading}
              onDownloadCSV={handleDownloadCSV}
              isMobile={isMobile}
            />
          )}

          <SpectraJobStatus
            jobsBySensor={spectra.jobsBySensor ?? {}}
            sensorStatuses={spectra.sensorStatuses ?? {}}
          />

          {hasResults && (
            <LinkedDataTable
              traits={q.traits}
              granules={q.granules}
              totalTraits={q.totalTraits}
              totalGranules={q.totalGranules}
            />
          )}

          {hasResults && <CitationsPanel citations={q.citations} />}
        </Box>
      </Box>
    </Box>
  );
}

export default LinkedQueryPage;
