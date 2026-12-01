/** Fetch a signed comparison after the review page appears. */
(() => {
  const form = document.querySelector('[data-metadata-search]');
  const results = document.querySelector('#metadata-preview');
  if (!form || !results) return;
  let controller;
  let sequence = 0;
  form.addEventListener('submit', async event => {
    event.preventDefault();
    controller?.abort();
    controller = new AbortController();
    const current = ++sequence;
    results.replaceChildren();
    const panel = document.createElement('div');
    panel.className = 'panel lookup-loading';
    const spinner = document.createElement('span');
    spinner.className = 'loading-spinner';
    const text = document.createElement('span');
    text.textContent = 'Loading metadata suggestions…';
    panel.append(spinner, text);
    results.append(panel);
    results.setAttribute('aria-busy', 'true');
    const parameters = new URLSearchParams(new FormData(form));
    parameters.set('lookup', '1');
    try {
      const response = await fetch(`${location.pathname}?${parameters}`, {signal: controller.signal});
      const content = await response.text();
      if (current !== sequence) return;
      if (!response.ok) throw new Error(content);
      results.innerHTML = content;
    } catch (error) {
      if (current !== sequence || error.name === 'AbortError') return;
      results.textContent = error.message;
    } finally {
      if (current === sequence) results.setAttribute('aria-busy', 'false');
    }
  });
})();
