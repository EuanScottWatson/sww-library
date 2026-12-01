/** Sort reading history rows by the selected column without reloading the page. */
(() => {
  const table = document.querySelector('.history-table');
  if (!table) return;

  const body = table.tBodies[0];
  const collator = new Intl.Collator(undefined, {numeric: true, sensitivity: 'base'});

  /** Read a sortable value from a row's cell, preferring its machine value. */
  function getValue(row, column, type) {
    const cell = row.cells[column];
    const value = cell.dataset.sortValue ?? cell.innerText.trim();
    return type === 'number' ? Number(value) : value;
  }

  table.querySelectorAll('.history-sort').forEach((button, column) => {
    button.addEventListener('click', () => {
      const heading = button.closest('th');
      const ascending = heading.getAttribute('aria-sort') !== 'ascending';
      const type = button.dataset.sortType;
      const rows = [...body.rows].filter(row => row.cells.length === table.rows[0].cells.length);

      rows.sort((left, right) => {
        // Keep active sessions first when ordering reading dates. Other columns
        // retain their normal sortable behaviour.
        if (type === 'date' && left.dataset.ongoing !== right.dataset.ongoing) {
          return left.dataset.ongoing === 'true' ? -1 : 1;
        }
        const leftValue = getValue(left, column, type);
        const rightValue = getValue(right, column, type);
        const leftEmpty = leftValue === '' || (type === 'number' && Number.isNaN(leftValue));
        const rightEmpty = rightValue === '' || (type === 'number' && Number.isNaN(rightValue));
        if (leftEmpty || rightEmpty) return leftEmpty === rightEmpty ? 0 : leftEmpty ? 1 : -1;
        const comparison = type === 'number'
          ? leftValue - rightValue
          : collator.compare(leftValue, rightValue);
        return ascending ? comparison : -comparison;
      });

      table.querySelectorAll('thead th').forEach(header => header.removeAttribute('aria-sort'));
      heading.setAttribute('aria-sort', ascending ? 'ascending' : 'descending');
      rows.forEach(row => body.appendChild(row));
    });
  });
})();
