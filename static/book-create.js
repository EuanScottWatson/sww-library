/** Fill editable ISBN details and load cover sources without leaving the form. */
(() => {
  const lookup = document.querySelector('[data-isbn-lookup]');
  const entry = document.querySelector('.entry-form');
  const root = document.querySelector('#new-book-search');
  if (!lookup || !entry || !root) return;
  const search = new window.BookSearch(root);
  let controller;
  let sequence = 0;
  async function start() {
    controller?.abort();
    search.cancel();
    controller = new AbortController();
    const current = ++sequence;
    const isbn = lookup.querySelector('[name="isbn"]').value.trim();
    if (!isbn) return;
    const notice = lookup.querySelector('.isbn-lookup-progress');
    notice.hidden = false;
    notice.querySelector('[data-lookup-message]').textContent = 'Looking up book details…';
    entry.querySelector('[name="isbn"]').value = isbn;
    entry.querySelector('input[type="hidden"][name="cover_url"]').value = '';
    const snapshot = new Map([...entry.elements].map(field => [field.name, field.value]));
    const timeout = window.setTimeout(() => controller.abort(), 45000);
    try {
      const response = await fetch(`${root.dataset.discoveryUrl}?${new URLSearchParams({source: 'metadata', isbn})}`, {signal: controller.signal});
      const result = await response.json();
      if (current !== sequence) return;
      if (!response.ok) throw new Error(result.error || 'Book details could not be loaded.');
      for (const [name, value] of Object.entries(result.fields)) {
        const field = entry.querySelector(`[name="${name}"]`);
        if (field && field.value === snapshot.get(name)) field.value = value ?? '';
      }
      const token = entry.querySelector('[name="lookup_token"]');
      if (token) token.value = result.token || '';
      const message = notice.querySelector('[data-lookup-message]');
      if (result.existing_book) {
        const link = document.createElement('a');
        link.href = `/books/${encodeURIComponent(result.existing_book)}/`;
        link.textContent = 'Open the existing book';
        message.replaceChildren('This ISBN is already in the household catalogue. ', link, ' to add a reading record.');
      } else {
        message.textContent = 'Book details loaded. Review them while covers arrive below.';
      }
      await search.search(new URLSearchParams({isbn, q: result.fields.title || '', author: result.fields.author || ''}));
    } catch (error) {
      if (current !== sequence) return;
      notice.querySelector('[data-lookup-message]').textContent = error.name === 'AbortError' ? 'Lookup timed out. Try again or enter the book details yourself.' : `${error.message} You can enter the details yourself.`;
      const title = entry.querySelector('[name="title"]').value;
      if (title) search.search(new URLSearchParams({isbn, q: title, author: entry.querySelector('[name="author"]').value}));
    } finally {
      window.clearTimeout(timeout);
      if (current === sequence) notice.querySelector('.loading-spinner').hidden = true;
    }
  }
  lookup.addEventListener('submit', event => {
    event.preventDefault();
    lookup.querySelector('.loading-spinner').hidden = false;
    start();
  });
  root.addEventListener('change', event => {
    if (event.target.name === 'cover_choice') entry.querySelector('input[type="hidden"][name="cover_url"]').value = event.target.value;
  });
  if (lookup.querySelector('[name="isbn"]').value && !entry.querySelector('[name="title"]').value) start();
})();
