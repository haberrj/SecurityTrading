// Load before CSS so the first painted frame uses the saved palette.
try {
  const theme = localStorage.getItem('theme');
  if (['light', 'dark'].includes(theme)) document.documentElement.dataset.theme = theme;
} catch {}
