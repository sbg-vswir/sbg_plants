import React, { useEffect, useRef, useState } from 'react';
import { Box, Typography } from '@mui/material';

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform);

// Nearest ancestor that scrolls vertically (the page's scroll container).
function scrollParent(el) {
  let node = el?.parentElement;
  while (node) {
    const { overflowY } = getComputedStyle(node);
    if ((overflowY === 'auto' || overflowY === 'scroll') && node.scrollHeight > node.clientHeight) return node;
    node = node.parentElement;
  }
  return document.scrollingElement || document.documentElement;
}

/**
 * CtrlScrollBox — a scrollable box that doesn't trap the mouse wheel.
 * Plain vertical wheel scrolls the page; Ctrl/⌘ + wheel scrolls the box
 * (a short hint says so). Horizontal scrolling inside the box is untouched.
 * Takes the same sx as a Box; put the overflow / maxHeight on it as usual.
 */
export default function CtrlScrollBox({ sx, children }) {
  const ref = useRef(null);
  const [hint, setHint] = useState(false);
  const timer = useRef(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const onWheel = (e) => {
      if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;   // sideways: let the box handle it
      e.preventDefault();
      if (e.ctrlKey || e.metaKey) {
        el.scrollTop += e.deltaY;                              // Ctrl/⌘: scroll the box (not browser zoom)
      } else {
        scrollParent(el).scrollTop += e.deltaY;                // plain: scroll the page
        if (el.scrollHeight > el.clientHeight) {
          setHint(true);
          clearTimeout(timer.current);
          timer.current = setTimeout(() => setHint(false), 1200);
        }
      }
    };
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => { el.removeEventListener('wheel', onWheel); clearTimeout(timer.current); };
  }, []);

  return (
    <Box sx={{ position: 'relative' }}>
      <Box ref={ref} sx={sx}>{children}</Box>
      <Box sx={{
        position: 'absolute', inset: 0, zIndex: 3, pointerEvents: 'none',
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        bgcolor: 'rgba(0,0,0,0.25)', opacity: hint ? 1 : 0, transition: 'opacity 0.25s',
      }}>
        <Typography sx={{ color: '#fff', fontWeight: 500, textShadow: '0 1px 3px rgba(0,0,0,0.6)' }}>
          Use {isMac ? '⌘' : 'Ctrl'} + scroll to scroll the table
        </Typography>
      </Box>
    </Box>
  );
}
