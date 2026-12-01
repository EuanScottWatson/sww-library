/** Validate image choices while provider fragments arrive incrementally. */
window.initializeCoverPicker = function (root = document) {
  const update = () => {
    const images = [...root.querySelectorAll('.cover-choice img')];
    const usable = images.filter(image => image.dataset.checked === 'ready').length;
    const pending = images.filter(image => !image.dataset.checked).length;
    const count = root.querySelector('.cover-option-count');
    if (count) count.textContent = pending ? `${usable.toLocaleString('en-GB')} ready · checking ${pending.toLocaleString('en-GB')} more` : `${usable.toLocaleString('en-GB')} usable covers`;
    const empty = root.querySelector('.cover-empty');
    if (empty) empty.hidden = usable > 0 || pending > 0 || root.getAttribute?.('aria-busy') === 'true';
  };
  root.querySelectorAll('.cover-choice img').forEach(image => {
    if (image.dataset.bound) return;
    image.dataset.bound = 'true';
    const card = image.closest('.cover-choice');
    const radio = card.querySelector('input[type="radio"]');
    const check = () => {
      if (!image.complete || image.dataset.checked) return;
      if (image.naturalWidth > 1 && image.naturalHeight > 1) {
        image.dataset.checked = 'ready';
        card.classList.add('cover-image-ready');
        radio.disabled = false;
        const selected = root.querySelector('input[type="hidden"][name="cover_url"]');
        if (radio.checked && selected) selected.value = radio.value;
      } else {
        image.dataset.checked = 'failed';
        card.hidden = true;
        radio.checked = false;
        const selected = root.querySelector('input[type="hidden"][name="cover_url"]');
        if (selected?.value === radio.value) selected.value = '';
      }
      update();
    };
    radio.addEventListener('change', () => {
      const selected = root.querySelector('input[type="hidden"][name="cover_url"]');
      if (selected) selected.value = radio.value;
    });
    image.addEventListener('load', check, {once: true});
    image.addEventListener('error', check, {once: true});
    check();
  });
  update();
};
window.initializeCoverPicker();
