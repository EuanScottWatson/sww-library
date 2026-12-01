/** Search independent providers and append results as each one responds. */
window.BookSearch = class {
  constructor(root) {
    this.root = root;
    this.sequence = 0;
    this.controllers = [];
    this.sources = [['publishers', 'Publishers and retailers'], ['google', 'Google Books'], ['openlibrary', 'Open Library']];
  }

  cancel() {
    this.controllers.forEach(controller => controller.abort());
    this.controllers = [];
    this.sequence += 1;
  }

  async search(parameters) {
    this.cancel();
    const sequence = this.sequence;
    this.parameters = new URLSearchParams(parameters);
    const grid = this.root.querySelector('.cover-choice-grid');
    const editions = this.root.querySelector('[data-edition-results]');
    grid.replaceChildren();
    this.root.querySelector('.cover-empty').hidden = true;
    editions?.replaceChildren();
    this.root.hidden = false;
    const selected = this.root.querySelector('[name="cover_url"]');
    if (selected) selected.value = '';
    this.root.setAttribute('aria-busy', 'true');
    const statuses = this.root.querySelector('[data-source-status]');
    statuses.replaceChildren();
    const rows = this.sources.map(([source, label]) => {
      const row = document.createElement('div');
      row.className = 'source-status';
      const spinner = document.createElement('span');
      spinner.className = 'loading-spinner';
      spinner.setAttribute('aria-hidden', 'true');
      const message = document.createElement('span');
      message.textContent = `${label}: searching…`;
      row.append(spinner, message);
      statuses.append(row);
      return {source, label, row, message, spinner};
    });
    const seen = new Set();
    await Promise.allSettled(rows.map(row => this.loadSource(row, sequence, seen)));
    if (sequence === this.sequence) {
      this.root.setAttribute('aria-busy', 'false');
      window.initializeCoverPicker(this.root);
    }
  }

  async loadSource(status, sequence, seen) {
    const controller = new AbortController();
    this.controllers.push(controller);
    status.spinner.hidden = false;
    status.row.querySelector('button')?.remove();
    status.message.textContent = `${status.label}: searching…`;
    const parameters = new URLSearchParams(this.parameters);
    parameters.set('source', status.source);
    const timer = window.setTimeout(() => controller.abort(), 120000);
    try {
      const response = await fetch(`${this.root.dataset.discoveryUrl}?${parameters}`, {signal: controller.signal});
      const result = await response.json();
      if (sequence !== this.sequence) return;
      if (!response.ok) throw new Error(result.error || `Search returned HTTP ${response.status}.`);
      const fragment = document.createElement('template');
      fragment.innerHTML = result.covers;
      fragment.content.querySelectorAll('[data-cover-url]').forEach(card => {
        if (seen.has(card.dataset.coverUrl)) card.remove();
        else seen.add(card.dataset.coverUrl);
      });
      this.root.querySelector('.cover-choice-grid').append(fragment.content);
      if (result.editions) {
        const editions = this.root.querySelector('[data-edition-results]');
        if (editions) editions.innerHTML = result.editions;
      }
      window.initializeCoverPicker(this.root);
      status.message.textContent = result.error || `${status.label}: finished`;
      if (result.error) this.retryButton(status, sequence, seen);
    } catch (error) {
      if (sequence !== this.sequence) return;
      status.message.textContent = error.name === 'AbortError' ? `${status.label}: timed out` : `${status.label}: ${error.message}`;
      this.retryButton(status, sequence, seen);
    } finally {
      window.clearTimeout(timer);
      if (sequence === this.sequence) status.spinner.hidden = true;
    }
  }

  retryButton(status, sequence, seen) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'small-action';
    button.textContent = 'Retry';
    button.addEventListener('click', () => this.loadSource(status, sequence, seen));
    status.row.append(button);
  }
};
