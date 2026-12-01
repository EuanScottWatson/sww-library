/** Draw the cumulative page chart at a size that fits its container. */
(() => {
  const dataNode = document.getElementById('cumulative-data');
  const svg = document.getElementById('cumulative-chart');
  if (!dataNode || !svg) return;

  const lines = JSON.parse(dataNode.textContent);
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const colourVariables = ['--accent', '--aqua', '--pop', '--forest', '--blue', '--warm'];
  const namespace = 'http://www.w3.org/2000/svg';
  const maximum = Math.max(1, ...lines.flatMap(line => line.values));

  const tooltip = document.createElement('div');
  tooltip.className = 'chart-tooltip';
  tooltip.setAttribute('role', 'status');
  tooltip.hidden = true;
  const wrap = svg.parentElement;
  wrap.appendChild(tooltip);
  document.addEventListener('click', event => { if (!wrap.contains(event.target)) hideMonth(); });
  let activeMonth = -1;
  let guide;

  /** Read the current chart colours from the active page theme. */
  function chartColours() {
    const styles = getComputedStyle(document.documentElement);
    return colourVariables.map(variable => styles.getPropertyValue(variable).trim());
  }

  /** Add a labelled SVG element with a fixed set of attributes. */
  function add(tag, attributes, label = '') {
    const element = document.createElementNS(namespace, tag);
    for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
    if (label) element.textContent = label;
    svg.appendChild(element);
    return element;
  }

  /** Build a compact comparison table for one calendar month. */
  function monthTable(month) {
    const heading = document.createElement('strong');
    heading.className = 'chart-tooltip-heading';
    heading.textContent = `${months[month]} across years`;
    const table = document.createElement('table');
    const header = document.createElement('tr');
    for (const label of ['Year', 'This month', 'Cumulative']) {
      const cell = document.createElement('th');
      cell.scope = 'col';
      cell.textContent = label;
      header.appendChild(cell);
    }
    const head = document.createElement('thead');
    head.appendChild(header);
    const body = document.createElement('tbody');
    [...lines].reverse().forEach(line => {
      const row = document.createElement('tr');
      for (const value of [line.year, line.monthly[month].toLocaleString(), line.values[month].toLocaleString()]) {
        const cell = document.createElement('td');
        cell.textContent = value;
        row.appendChild(cell);
      }
      body.appendChild(row);
    });
    table.append(head, body);
    tooltip.replaceChildren(heading, table);
  }

  /** Place the comparison table beside the hovered month. */
  function showMonth(event, month, xPosition) {
    if (activeMonth !== month) {
      monthTable(month);
      activeMonth = month;
    }
    tooltip.hidden = false;
    guide.setAttribute('x1', xPosition);
    guide.setAttribute('x2', xPosition);
    guide.style.visibility = 'visible';
    const bounds = wrap.getBoundingClientRect();
    const zone = event.currentTarget.getBoundingClientRect();
    const x = Number.isFinite(event.clientX) ? event.clientX : zone.left + zone.width / 2;
    const y = Number.isFinite(event.clientY) ? event.clientY : zone.top + zone.height / 2;
    tooltip.style.left = `${Math.max(8, Math.min(x - bounds.left + 12, bounds.width - tooltip.offsetWidth - 8))}px`;
    tooltip.style.top = `${Math.max(8, Math.min(y - bounds.top - tooltip.offsetHeight - 12, bounds.height - tooltip.offsetHeight - 8))}px`;
  }

  /** Hide the comparison when no month is hovered or focused. */
  function hideMonth() {
    tooltip.hidden = true;
    guide.style.visibility = 'hidden';
  }

  /** Rebuild axes and lines when the viewport changes size. */
  function draw() {
    const colours = chartColours();
    const mobile = window.matchMedia('(max-width: 650px)').matches;
    // Measure the container rather than enlarging a fixed SVG on wide screens.
    // Keep text readable and chart height proportional without filling the monitor.
    const width = Math.max(280, wrap.clientWidth);
    const height = mobile ? 240 : Math.max(300, Math.min(440, width * 0.25));
    const left = mobile ? 49 : 58;
    const right = mobile ? 12 : 24;
    const top = 16;
    const bottom = 34;
    const plotWidth = width - left - right;
    const plotHeight = height - top - bottom;

    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    svg.replaceChildren();
    tooltip.hidden = true;
    activeMonth = -1;

    for (const fraction of [0, 0.5, 1]) {
      const y = top + plotHeight * (1 - fraction);
      add('line', {x1: left, y1: y, x2: width - right, y2: y, class: 'gridline'});
      add('text', {x: 2, y: y + 4, class: 'axis-label'}, Math.round(maximum * fraction).toLocaleString());
    }

    for (const index of (mobile ? [0, 3, 6, 9, 11] : [...months.keys()])) {
      add('text', {
        x: left + index * plotWidth / 11,
        y: height - 8,
        class: 'axis-label',
        'text-anchor': 'middle'
      }, months[index]);
    }

    lines.forEach((line, index) => {
      const colour = colours[index % colours.length];
      const firstMonth = line.start_month - 1;
      const lastMonth = line.end_month - 1;
      const points = line.values.slice(firstMonth, lastMonth + 1).map((value, offset) => {
        const month = firstMonth + offset;
        const x = left + month * plotWidth / 11;
        const y = top + plotHeight * (1 - value / maximum);
        return `${x},${y}`;
      }).join(' ');
      add('polyline', {
        points,
        fill: 'none',
        stroke: colour,
        'stroke-width': mobile ? 2.5 : 3,
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round'
      });
      line.values.forEach((value, month) => {
        if (month < firstMonth || month > lastMonth) return;
        const x = left + month * plotWidth / 11;
        const y = top + plotHeight * (1 - value / maximum);
        add('circle', {
          cx: x, cy: y, r: mobile ? 5 : 4,
          fill: colour,
          stroke: getComputedStyle(document.documentElement).getPropertyValue('--surface').trim(),
          'stroke-width': 1.5,
          class: 'chart-point', 'aria-hidden': 'true'
        });
      });
    });

    guide = add('line', {
      x1: left, y1: top, x2: left, y2: top + plotHeight,
      class: 'chart-guide'
    });
    guide.style.visibility = 'hidden';
    if (!lines.length) return;
    for (let month = 0; month < 12; month += 1) {
      const x = left + month * plotWidth / 11;
      const halfStep = plotWidth / 22;
      const zone = add('rect', {
        x: month === 0 ? left : x - halfStep,
        y: top,
        width: month === 0 || month === 11 ? halfStep : halfStep * 2,
        height: plotHeight,
        fill: 'transparent', class: 'chart-month-zone', tabindex: 0,
        'aria-label': `${months[month]} page counts for every year`
      });
      zone.addEventListener('pointerenter', event => { if (event.pointerType !== 'touch') showMonth(event, month, x); });
      zone.addEventListener('pointermove', event => { if (event.pointerType !== 'touch') showMonth(event, month, x); });
      zone.addEventListener('pointerleave', event => { if (event.pointerType !== 'touch') hideMonth(); });
      zone.addEventListener('click', event => showMonth(event, month, x));
      zone.addEventListener('keydown', event => {
        if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); showMonth(event, month, x); }
        if (event.key === 'Escape') hideMonth();
      });
      zone.addEventListener('focus', event => showMonth(event, month, x));
      zone.addEventListener('blur', hideMonth);
    }
  }

  // Keep the year labels outside the plot so they cannot cover the data lines.
  const key = document.createElement('div');
  key.className = 'chart-key';
  lines.forEach((line, index) => {
    const item = document.createElement('span');
    const swatch = document.createElement('i');
    swatch.style.backgroundColor = chartColours()[index % colourVariables.length];
    item.append(swatch, document.createTextNode(line.year));
    key.appendChild(item);
  });
  svg.parentElement.insertAdjacentElement('afterend', key);

  draw();
  // Safari's collapsing toolbar changes height while scrolling; redraw only
  // when the chart width changes so a selected month's details stay visible.
  let chartWidth = wrap.clientWidth;
  window.addEventListener('resize', () => {
    if (wrap.clientWidth !== chartWidth) { chartWidth = wrap.clientWidth; draw(); }
  });
  window.addEventListener('library-theme-change', () => {
    draw();
    const colours = chartColours();
    key.querySelectorAll('i').forEach((swatch, index) => {
      swatch.style.backgroundColor = colours[index % colours.length];
    });
  });
})();
