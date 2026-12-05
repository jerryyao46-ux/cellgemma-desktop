/* Apply the local appearance preference before the stylesheet paints. */
(() => {
  let theme = 'dark';
  try {
    const saved = localStorage.getItem('cellgemma.theme');
    if (saved === 'light' || saved === 'dark') theme = saved;
  } catch (_) { /* Storage is optional; dark remains the default. */ }
  document.documentElement.dataset.theme = theme;
})();
