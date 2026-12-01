/** Start independent searches while retaining usable results from faster sources. */
(() => {
  const root = document.querySelector('#identify-results');
  if (!root) return;
  const forms = [...document.querySelectorAll('[data-identify-search]')];
  const search = new window.BookSearch(root);
  const start = parameters => {
    parameters.set('book', root.dataset.bookId);
    if (!parameters.get('q')) parameters.set('q', forms[1].querySelector('[name="q"]').value);
    if (!parameters.get('author')) parameters.set('author', forms[1].querySelector('[name="author"]').value);
    search.search(parameters);
  };
  forms.forEach(form => form.addEventListener('submit', event => {
    event.preventDefault();
    const parameters = new URLSearchParams(new FormData(form));
    history.pushState(null, '', `${location.pathname}?${parameters}`);
    start(parameters);
  }));
  window.addEventListener('popstate', () => start(new URLSearchParams(location.search)));
  const parameters = new URLSearchParams(location.search);
  if (!parameters.size) parameters.set('isbn', forms[0].querySelector('[name="isbn"]').value);
  start(parameters);
  root.querySelector('[data-cover-save]').addEventListener('submit', event => {
    if (!root.querySelector('input[type="hidden"][name="cover_url"]').value) {
      event.preventDefault();
      root.querySelector('.cover-empty').hidden = false;
      root.querySelector('.cover-empty').textContent = 'Choose a loaded cover first.';
    }
  });
})();
