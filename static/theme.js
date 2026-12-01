/** Keep the colour-mode control and page theme in sync. */
(() => {
  const root = document.documentElement;
  const button = document.getElementById('theme-toggle');
  const preference = window.matchMedia('(prefers-color-scheme: dark)');
  let storedTheme = null;

  try {
    storedTheme = localStorage.getItem('sww-library-theme');
  } catch {
    storedTheme = null;
  }

  /** Apply a colour mode and refresh charts that read theme variables. */
  function applyTheme(theme) {
    root.dataset.theme = theme;
    // Match Safari/home-screen chrome to the manually selected colour mode.
    document.querySelectorAll('meta[name="theme-color"]').forEach(meta => {
      meta.removeAttribute('media');
      meta.content = theme === 'dark' ? '#323d42' : '#f9fcfc';
    });
    if (button) {
      const nextTheme = theme === 'dark' ? 'light' : 'dark';
      const label = nextTheme === 'dark' ? 'Dark mode' : 'Light mode';
      button.setAttribute('aria-pressed', String(theme === 'dark'));
      button.setAttribute('aria-label', `Switch to ${nextTheme} mode`);
      button.querySelector('.theme-toggle-icon').textContent = theme === 'dark' ? '☀' : '☾';
      button.querySelector('.theme-toggle-label').textContent = label;
    }
    window.dispatchEvent(new Event('library-theme-change'));
  }

  applyTheme(root.dataset.theme || (preference.matches ? 'dark' : 'light'));

  if (button) {
    button.addEventListener('click', () => {
      const nextTheme = root.dataset.theme === 'dark' ? 'light' : 'dark';
      applyTheme(nextTheme);
      try {
        localStorage.setItem('sww-library-theme', nextTheme);
        storedTheme = nextTheme;
      } catch {
        storedTheme = nextTheme;
      }
    });
  }

  preference.addEventListener('change', event => {
    if (!storedTheme) applyTheme(event.matches ? 'dark' : 'light');
  });
})();
