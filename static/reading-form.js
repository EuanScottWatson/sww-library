/** Keep reading dates, completed pages, and rating availability in sync with status. */
(() => {
  document.querySelectorAll('[data-reading-form]').forEach(form => {
    const status = form.querySelector('[name="status"]');
    const started = form.querySelector('[name="started_on"]');
    const finished = form.querySelector('[name="finished_on"]');
    const currentPage = form.querySelector('[name="current_page"]');
    const ratingField = form.querySelector('.rating-field');
    if (!status || !started) return;
    let previousStatus = status.value;

    /** Use the browser's local calendar date for new reading activity. */
    function today() {
      const now = new Date();
      const day = String(now.getDate()).padStart(2, '0');
      const month = String(now.getMonth() + 1).padStart(2, '0');
      const year = now.getFullYear();
      return `${day}/${month}/${year}`;
    }

    /** Only completed or abandoned books can receive a rating. */
    function updateRatingAvailability() {
      if (ratingField) ratingField.hidden = !['read', 'dnf'].includes(status.value);
    }

    status.addEventListener('change', () => {
      if (status.value === 'reading' && !started.value) started.value = today();
      if (status.value === 'read' && previousStatus !== 'read') {
        if (!started.value) started.value = today();
        if (finished) finished.value = today();
        const total = Number(form.dataset.totalPages || form.querySelector('[name="page_count"]')?.value);
        if (currentPage && total > 0) currentPage.value = String(total);
      }
      previousStatus = status.value;
      updateRatingAvailability();
    });
    updateRatingAvailability();
  });

  document.querySelectorAll('[data-rating-picker]').forEach(picker => {
    const field = picker.closest('.rating-field');
    const input = field.querySelector('[name="rating"]');
    const stars = picker.querySelector('.rating-stars');
    const choices = [];

    /** Fill each star to match the stored ten point rating. */
    function update() {
      const value = input.value === '' ? 0 : Number(input.value);
      const valid = Number.isInteger(value) && value >= 1 && value <= 10;
      field.querySelectorAll('.rating-star').forEach((star, index) => {
        const filled = valid ? Math.max(0, Math.min(2, value - index * 2)) : 0;
        star.querySelector('.rating-star-fill').style.width = `${filled * 50}%`;
      });
      choices.forEach(choice => choice.setAttribute('aria-pressed', String(valid && Number(choice.dataset.value) === value)));
    }

    for (let starNumber = 1; starNumber <= 5; starNumber += 1) {
      const star = document.createElement('span');
      star.className = 'rating-star';
      const outline = document.createElement('span');
      outline.className = 'rating-star-outline';
      outline.textContent = '★';
      const fill = document.createElement('span');
      fill.className = 'rating-star-fill';
      fill.textContent = '★';
      star.append(outline, fill);

      for (const half of [true, false]) {
        const value = starNumber * 2 - (half ? 1 : 0);
        const button = document.createElement('button');
        button.type = 'button';
        button.className = half ? 'rating-star-half' : 'rating-star-whole';
        button.dataset.value = String(value);
        button.setAttribute('aria-label', `${value / 2} out of 5 stars`);
        button.addEventListener('click', () => {
          input.value = input.value === String(value) ? '' : String(value);
          update();
        });
        star.appendChild(button);
        choices.push(button);
      }
      stars.appendChild(star);
    }

    input.addEventListener('input', update);
    update();
  });
})();
