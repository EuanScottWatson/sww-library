/** Show a page-wide scroll shortcut, respecting reduced-motion preferences. */
(() => {
  const button = document.getElementById('back-to-top');
  const top = document.getElementById('page-top');
  if (!button || !top) return;

  /** Keep the shortcut out of the tab order while near the page top. */
  function updateVisibility() {
    button.hidden = window.scrollY < 400;
  }

  button.addEventListener('click', () => {
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    // Move keyboard focus to the destination before the button hides on scroll.
    top.focus({preventScroll: true});
    window.scrollTo({top: 0, behavior: reducedMotion ? 'instant' : 'smooth'});
  });
  window.addEventListener('scroll', updateVisibility, {passive: true});
  window.addEventListener('pageshow', updateVisibility);
  updateVisibility();
})();
