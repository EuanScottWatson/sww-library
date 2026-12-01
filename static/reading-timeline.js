/** Scroll to recent reading dates and expose bar details to touch/keyboard users. */
(() => {
  const timeline = document.getElementById('reading-timeline');
  if (!timeline) return;
  timeline.scrollLeft = timeline.scrollWidth - timeline.clientWidth;
  const details = document.createElement('p');
  details.className = 'timeline-details notice';
  details.setAttribute('role', 'status');
  details.hidden = true;
  timeline.insertAdjacentElement('afterend', details);

  /** Read the existing UK date/duration label without changing reading data. */
  function showDetails(bar) {
    details.textContent = bar.getAttribute('title');
    details.hidden = false;
  }
  timeline.querySelectorAll('.timeline-bar').forEach(bar => {
    bar.addEventListener('click', () => showDetails(bar));
    bar.addEventListener('focus', () => showDetails(bar));
    bar.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        showDetails(bar);
      }
      if (event.key === 'Escape') details.hidden = true;
    });
  });
})();
