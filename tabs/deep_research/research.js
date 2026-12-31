// Manage the shared watchlist and render the selected stock's saved NSE history.
(() => {
  const el = id => document.getElementById('deep-' + id);
  let slots = Array(5).fill(null);
  let slotsReady = false;
  let slotsRequest;
  let savingSlots = false;
  let slotMessage = 'Loading saved stock slots…';
  let activeSlot = 0;
  let activeRequest;
  let searchId = 0;
  let intervalCount = 5;
  let intervalSizing = 'manual';
  const labels = {advances:'Advances', dips:'Dips', unchanged:'Unchanged', unclassified:'Unclassified'};
  function node(tag, text, className) {
    const item = document.createElement(tag);
    if (text != null) item.textContent = text;
    if (className) item.className = className;
    return item;
  }

  function selection() {
    el('selected').replaceChildren();
    slots.forEach((stock, index) => {
      const slot = node('div', null, 'deep-slot');
      const choose = node('button', null, 'secondary deep-slot-select');
      choose.type = 'button';
      choose.disabled = !slotsReady || savingSlots;
      choose.setAttribute('aria-pressed', String(index === activeSlot));
      choose.setAttribute('aria-controls', 'deep-valuation deep-results');
      choose.append(node('strong', stock ? stock.symbol : 'Add stock'));
      choose.append(node('span', stock ? stock.name : 'Search below to fill this slot'));
      choose.onclick = () => {
        activeSlot = index;
        selection();
        showStock();
        if (!slots[index]) el('query').focus();
      };
      slot.append(choose);
      if (stock) {
        const remove = node('button', '\u{1F5D1}\uFE0E', 'secondary deep-slot-remove');
        remove.type = 'button';
        remove.disabled = savingSlots;
        remove.setAttribute('aria-label', 'Remove ' + stock.symbol);
        remove.title = 'Remove ' + stock.symbol;
        remove.onclick = () => saveSlot(index, null);
        slot.append(remove);
      }
      el('selected').append(slot);
    });
    el('slot-status').textContent = slotMessage || slots.filter(Boolean).length + ' of 5 slots filled.';
    el('search-form').querySelector('button').disabled = !slotsReady || savingSlots;
    for (const add of el('matches').querySelectorAll('button')) add.disabled = !slotsReady || savingSlots;
    el('analyze').disabled = !slots[activeSlot] || Boolean(activeRequest);
    el('analyze').textContent = 'Refresh stock data';
  }

  async function loadSlots() {
    try {
      const response = await fetch('/api/deep-research/slots', {signal: AbortSignal.timeout(10000)});
      if (!response.ok) throw Error();
      const data = await response.json();
      slots = data.slots;
      if (data.settings) {
        intervalCount = data.settings.defaultIntervals;
        intervalSizing = data.settings.defaultIntervalSizing ?? 'manual';
        el('lookback').textContent = 'Counts cover the trailing ' + data.settings.lookbackDays +
          ' calendar days through today and may be partial because of saved-history limits.';
      }
      slotsReady = true;
      slotMessage = '';
      activeSlot = Math.max(0, slots.findIndex(Boolean));
    } catch {
      slotMessage = 'Could not load saved slots. Reload the page to try again.';
      selection();
    }
  }

  async function saveSlot(index, stock) {
    if (!slotsReady || savingSlots) return;
    savingSlots = true;
    slotMessage = 'Saving stock slots…';
    selection();
    try {
      const response = await fetch('/api/deep-research/slots', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({index, expected: slots[index]?.symbol ?? null, stock}),
        signal: AbortSignal.timeout(10000)
      });
      if (!response.ok && response.status !== 409) throw Error();
      const previousSymbol = slots[activeSlot]?.symbol;
      ({slots} = await response.json());
      slotMessage = response.ok ? '' : 'The saved slots changed in another browser. Your view is up to date. Try again.';
      if (response.ok && stock) activeSlot = index;
      if (!slots[activeSlot]) activeSlot = Math.max(0, slots.findIndex(Boolean));
      if (slots[activeSlot]?.symbol !== previousSymbol) showStock();
    } catch {
      slotMessage = 'Could not confirm the slot update. Try again or reload the page.';
    } finally {
      savingSlots = false;
      selection();
    }
  }

  const formatPercent = (value, digits = 2) =>
    (value > 0 ? '+' : '') + value.toFixed(digits) + '%';
  const monthFormat = new Intl.DateTimeFormat(undefined, {
    month: 'short', year: 'numeric', timeZone: 'UTC'
  });
  const formatMonth = month => monthFormat.format(new Date(month + '-01T00:00:00Z'));

  function analysisHeading(title, help) {
    const heading = node('div', null, 'section-heading-info');
    heading.append(node('h3', title));
    if (el(help)) {
      const button = node('button', 'i', 'secondary info-trigger');
      button.type = 'button';
      button.setAttribute('aria-label', 'About ' + title.toLowerCase());
      button.setAttribute('popovertarget', 'deep-' + help);
      heading.append(button);
    }
    return heading;
  }

  function monthlyReturns(returns, timeline) {
    const section = node('section', null, 'deep-monthly');
    section.append(analysisHeading('Monthly returns', 'monthly-help'));
    const returnsByMonth = new Map(returns.map(row => [row.month, row]));

    function styleReturn(element, summary) {
      const change = summary.changePercent;
      if (!Number.isFinite(change)) return;
      element.dataset.direction = change > 0 ? 'advances' : change < 0 ? 'dips' : 'unchanged';
      element.style.setProperty('--heat', (12 + 40 * Math.min(Math.abs(change) / 15, 1)) + '%');
      if (summary.startDate && summary.endDate) {
        element.title = formatDateText(summary.startDate) + ' to ' + formatDateText(summary.endDate);
      }
    }

    if (returns.length) {
      const scroll = node('div', null, 'table-scroll deep-month-scroll');
      scroll.tabIndex = 0;
      scroll.setAttribute('role', 'region');
      scroll.setAttribute('aria-label', 'Monthly and yearly return heatmap');
      const table = node('table', null, 'deep-month-heatmap');
      const monthNames = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
      const head = table.createTHead().insertRow();
      for (const label of ['Year', ...monthNames, 'Yearly return']) {
        const th = node('th', label);
        th.scope = 'col';
        head.append(th);
      }
      const body = table.createTBody();
      const completed = monthNames.map((_, index) => returns
        .filter(row => Number(row.month.slice(5)) === index + 1 && !row.monthToDate && Number.isFinite(row.changePercent))
        .map(row => row.changePercent));
      const headingCell = (row, label) => {
        const th = node('th', label);
        th.scope = 'row';
        row.append(th);
      };
      function valueCell(row, summary, suffix = '') {
        const cell = row.insertCell();
        if (!Number.isFinite(summary?.changePercent)) {
          cell.textContent = '—';
          cell.setAttribute('aria-label', 'Unavailable');
          return;
        }
        cell.textContent = formatPercent(summary.changePercent) + suffix;
        styleReturn(cell, summary);
      }
      const averages = body.insertRow();
      headingCell(averages, 'Average monthly return');
      for (const values of completed) {
        const average = values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null;
        valueCell(averages, {changePercent: average});
      }
      valueCell(averages);
      const years = [...new Set(returns.map(row => row.month.slice(0, 4)))].sort().reverse();
      for (const year of years) {
        const row = body.insertRow();
        headingCell(row, year);
        const months = monthNames.map((_, index) => returnsByMonth.get(year + '-' + String(index + 1).padStart(2, '0')));
        for (const summary of months) valueCell(row, summary, summary?.monthToDate ? '*' : '');
        const currentMonth = months.findIndex(summary => summary?.monthToDate);
        const annual = currentMonth < 0 ? months : months.slice(0, currentMonth + 1);
        const continuous = annual.every((month, index) => Number.isFinite(month?.changePercent) &&
          (!index || annual[index - 1].endDate === month.startDate));
        if (continuous) {
          const changePercent = (annual.reduce((total, month) => total * (1 + month.changePercent / 100), 1) - 1) * 100;
          valueCell(row, {changePercent, startDate: annual[0].startDate, endDate: annual.at(-1).endDate},
            currentMonth < 0 ? '' : ' YTD');
        } else {
          valueCell(row);
        }
      }
      const foot = table.createTFoot();
      for (const [label, qualifies] of [['Positive months', value => value > 0], ['Negative months', value => value < 0]]) {
        const row = foot.insertRow();
        headingCell(row, label);
        for (const values of completed) {
          row.insertCell().textContent = values.length ? (100 * values.filter(qualifies).length / values.length).toFixed(2) + '%' : '—';
        }
        valueCell(row);
      }
      scroll.append(table);
      section.append(scroll, node('p', '* Month to date · YTD Year to date · — Unavailable'));
    }
    const daily = node('details', null, 'deep-month-daily');
    daily.append(node('summary', 'Daily movements by month'));
    const months = new Map();
    for (const row of returns) months.set(row.month, []);
    for (const day of timeline) {
      const month = day.date.slice(0, 7);
      if (!months.has(month)) months.set(month, []);
      months.get(month).push(day);
    }

    const grid = node('div', null, 'deep-calendar-months');
    for (const month of [...months.keys()].sort()) {
      const sessions = months.get(month);
      const name = formatMonth(month);
      const summary = returnsByMonth.get(month);
      const group = node('section', null, 'deep-calendar-month');
      const heading = node('div', null, 'deep-month-heading');
      heading.append(node('h4', name + (summary?.monthToDate ? ' (MTD)' : '')));
      if (summary) {
        const change = summary.changePercent;
        const badge = node('strong', change === null ? 'Unavailable' : formatPercent(change), 'deep-month-return');
        styleReturn(badge, summary);
        heading.append(badge);
      }
      group.append(heading);
      const counts = {advances: 0, dips: 0, unchanged: 0, unclassified: 0};
      const days = node('ul', null, 'deep-calendar');
      days.setAttribute('aria-label', 'Daily closing movements for ' + name);
      for (const day of sessions) {
        counts[day.direction]++;
        const mark = node('li', null, 'deep-day');
        mark.dataset.direction = day.direction;
        mark.title = [formatDateText(day.date), labels[day.direction], '\u20b9' + day.close].join(' · ');
        mark.setAttribute('aria-label', mark.title);
        mark.tabIndex = 0;
        days.append(mark);
      }
      const totals = Object.entries(counts).filter(([, count]) => count > 0)
        .map(([direction, count]) => labels[direction] + ' ' + count);
      if (sessions.length) group.append(node('p', totals.join(' · ')), days);
      else group.append(node('p', 'No saved sessions'));
      grid.append(group);
    }
    daily.append(grid);
    section.append(daily);
    return section;
  }

  function returnDistribution(timeline) {
    const section = node('section', null, 'deep-distribution');
    section.append(analysisHeading('Daily percentage changes', 'distribution-help'));
    const days = timeline.filter(day => Number.isFinite(day.changePercent))
      .sort((a, b) => a.changePercent - b.changePercent);
    if (!days.length) {
      section.append(node('p', 'No saved closing prices can be compared for this period.'));
      return section;
    }

    const lowest = days[0];
    const highest = days[days.length - 1];
    const minimum = lowest.changePercent;
    const maximum = highest.changePercent;
    const lossRange = Math.max(0, -minimum);
    const gainRange = Math.max(0, maximum);
    const flatOnly = lossRange === 0 && gainRange === 0;
    const quantile = fraction => {
      const index = (days.length - 1) * fraction;
      const lower = days[Math.floor(index)].changePercent;
      const upper = days[Math.ceil(index)].changePercent;
      return lower + (upper - lower) * (index % 1);
    };
    const q1 = quantile(0.25);
    const median = quantile(0.5);
    const q3 = quantile(0.75);
    const describe = day => formatPercent(day.changePercent) + ' on ' + formatDateText(day.date);
    section.append(node('p', 'Largest rise: ' + (maximum > 0 ? describe(highest) : 'None') +
      ' · Largest dip: ' + (minimum < 0 ? describe(lowest) : 'None')));
    section.append(node('p', days.length + ' comparable sessions'));
    section.append(node('p', 'Median daily move: ' + formatPercent(median) +
      ' · Middle 50% of days: ' + formatPercent(q1) + ' to ' + formatPercent(q3)));

    const input = node('input');
    Object.assign(input, {type: 'number', min: '2', max: '50', step: '1', value: intervalCount});
    input.disabled = flatOnly;
    const label = node('label', 'Number of intervals (2–50) ');
    label.append(input);
    const mode = node('select');
    mode.append(new Option('Manual', 'manual'), new Option('Automatic', 'auto'));
    mode.value = intervalSizing;
    mode.disabled = flatOnly;
    const modeLabel = node('label', 'Interval sizing');
    modeLabel.append(mode);
    const controls = node('div', null, 'deep-hist-controls');
    controls.append(modeLabel, label);
    const distribution = node('div');
    section.append(controls, distribution);

    function draw() {
      const automatic = mode.value === 'auto';
      const range = lossRange + gainRange;
      // Freedman–Diaconis uses the middle half of returns to limit the influence of outliers.
      const suggestedWidth = 2 * (q3 - q1) / Math.cbrt(days.length);
      const suggestedCount = suggestedWidth > 0
        ? Math.ceil(lossRange / suggestedWidth) + Math.ceil(gainRange / suggestedWidth)
        : Math.ceil(Math.log2(days.length) + 1);
      const count = automatic ? Math.min(50, Math.max(2, suggestedCount)) : intervalCount;
      input.disabled = flatOnly || automatic;
      input.value = count;

      // Find the narrowest common width that covers both tails with a bin boundary at zero.
      let lossCount = lossRange > 0 ? count : 0;
      let width = range / count;
      if (lossRange > 0 && gainRange > 0) {
        width = Infinity;
        for (let losses = 1; losses < count; losses++) {
          const candidate = Math.max(lossRange / losses, gainRange / (count - losses));
          if (candidate < width) {
            width = candidate;
            lossCount = losses;
          }
        }
      }
      const gainCount = gainRange > 0 ? count - lossCount : 0;
      const digits = width > 0 ? Math.min(12, Math.max(2, 2 - Math.floor(Math.log10(width)))) : 2;

      function bins(offset, size, direction) {
        return Array.from({length: size}, (_, index) => ({
          lower: (offset + index) * width,
          upper: (offset + index + 1) * width,
          direction, frequency: 0,
          includesUpper: direction === 'advances' && index === size - 1
        }));
      }

      const losses = bins(-lossCount, lossCount, 'dips');
      const gains = bins(0, gainCount, 'advances');
      const flat = {direction: 'unchanged', frequency: 0};
      for (const {changePercent} of days) {
        if (changePercent === 0) {
          flat.frequency++;
        } else {
          const side = changePercent < 0 ? losses : gains;
          const bin = side.find(item => changePercent < item.upper) ?? side[side.length - 1];
          bin.frequency++;
        }
      }
      const rows = [...losses, ...(flat.frequency ? [flat] : []), ...gains];
      const histogram = node('figure', null, 'deep-histogram');
      const layout = node('div', null, 'deep-hist-layout');
      const plot = node('div', null, 'deep-hist-plot');
      const yAxis = node('div', null, 'deep-hist-y-axis');
      const xAxis = node('div', null, 'deep-hist-x-axis');
      const detail = node('figcaption', 'Hover, tap or focus a bar to see its interval and frequency.');
      detail.setAttribute('aria-live', 'polite');
      layout.append(yAxis, plot, xAxis);
      histogram.append(node('p', 'Trading sessions', 'deep-hist-label'), layout,
        node('p', 'Daily percentage change', 'deep-hist-x-label'), detail);

      const maxFrequency = Math.max(...rows.map(row => row.frequency));
      const step = Math.max(1, Math.ceil(maxFrequency / 4));
      const axisMaximum = step * 4;
      const requiredExtent = width * Math.max(lossCount, gainCount) || 1;
      function roundedAxis(ticksPerSide) {
        const minimumStep = requiredExtent / ticksPerSide;
        const magnitude = 10 ** Math.floor(Math.log10(minimumStep));
        const axisStep = [1, 2, 2.5, 5, 10].map(value => value * magnitude)
          .find(value => value >= minimumStep) ?? 10 * magnitude;
        return {ticksPerSide, axisStep, extent: ticksPerSide * axisStep};
      }
      const twoTicks = roundedAxis(2);
      const threeTicks = roundedAxis(3);
      const {ticksPerSide, axisStep, extent} = threeTicks.extent < twoTicks.extent ? threeTicks : twoTicks;
      const axisDigits = Math.min(12, Math.max(0, 1 - Math.floor(Math.log10(axisStep))));
      const position = value => 50 + value / extent * 50;
      for (let tick = 4; tick >= 0; tick--) {
        yAxis.append(node('span', tick * step));
      }
      for (let tick = -ticksPerSide; tick <= ticksPerSide; tick++) {
        const tickLabel = node('span', tick === 0 ? '0%' : formatPercent(tick * axisStep, axisDigits));
        tickLabel.classList.toggle('deep-hist-minor-tick', tick !== 0 && Math.abs(tick) !== ticksPerSide);
        tickLabel.style.left = position(tick * axisStep) + '%';
        xAxis.append(tickLabel);
      }

      const table = node('table');
      const header = table.createTHead().insertRow();
      for (const title of ['Daily change', 'Frequency (days)']) {
        const heading = node('th', title);
        heading.scope = 'col';
        header.append(heading);
      }
      const body = table.createTBody();
      for (const {lower, upper, direction, frequency, includesUpper} of rows) {
        const interval = direction === 'unchanged' ? '0%'
          : (lower === 0 ? '(' : '[') + formatPercent(lower, digits) + ', ' +
            formatPercent(upper, digits) + (includesUpper ? ']' : ')');
        const row = body.insertRow();
        row.insertCell().textContent = interval;
        row.insertCell().textContent = frequency;
        const bar = node('button', null, 'deep-hist-bin');
        bar.style.setProperty('--entrance-delay', Math.min(body.rows.length - 1, 18) * 15 + 'ms');
        bar.type = 'button';
        bar.dataset.direction = direction;
        const share = (100 * frequency / days.length).toFixed(1);
        const description = `${interval}: ${frequency} ${frequency === 1 ? 'session' : 'sessions'} (${share}%)`;
        bar.setAttribute('aria-label', description);
        bar.onfocus = bar.onpointerenter = bar.onclick = () => { detail.textContent = description; };
        if (direction !== 'unchanged') {
          bar.style.left = position(lower) + '%';
          bar.style.width = (position(upper) - position(lower)) + '%';
        }
        const fill = node('span', null, 'deep-fill');
        fill.dataset.direction = direction;
        fill.style.height = (100 * frequency / axisMaximum) + '%';
        bar.append(fill);
        plot.append(bar);
      }
      const legend = node('ul', null, 'deep-hist-legend');
      for (const [direction, label] of [['dips', 'Losses'], ['advances', 'Gains'], ['unchanged', 'Unchanged at 0%']]) {
        if (direction === 'unchanged' && !flat.frequency) continue;
        const item = node('li', label);
        item.dataset.direction = direction;
        legend.append(item);
      }
      const exact = node('details');
      const scroll = node('div', null, 'table-scroll');
      scroll.append(table);
      addTableFilters(table, ['text', 'min']);
      exact.append(node('summary', 'View exact intervals and counts'), scroll);
      const sizing = flatOnly ? 'All comparable closes were unchanged.'
        : 'Bin width: ' + Number(width.toFixed(digits)) + ' percentage points.';
      clearAnalysisEntrances(distribution);
      distribution.replaceChildren(histogram, legend, node('p', sizing), exact);
      observeAnalysisEntrance(histogram);
    }

    input.addEventListener('input', () => {
      if (!input.validity.valid || !input.value) return;
      intervalCount = input.valueAsNumber;
      draw();
    });
    mode.addEventListener('change', () => {
      intervalSizing = mode.value;
      draw();
    });
    draw();
    return section;
  }

  function render(data) {
    const stock = data.stocks[0];
        const card = node('section', null, 'stock-search-panel');
        card.append(node('h2', stock.symbol + ' · ' + slots[activeSlot].name));
        card.append(node('p', stock.sessions + ' sessions with saved closes · ' + stock.tradedSessions + ' sessions with positive reported volume.'));
        card.append(node('p', stock.first ? formatDateText(stock.first) + ' to ' + formatDateText(stock.last)
          : 'No saved closes for this stock in the selected period.'));
        const bars = node('div', null, 'deep-bars');
        let visibleBars = 0;
        for (const [direction, label] of Object.entries(labels)) {
          if (!stock[direction]) continue;
          visibleBars++;
          const row = node('div', null, 'deep-bar');
          const track = node('div', null, 'deep-track');
          track.setAttribute('aria-hidden', 'true');
          const fill = node('div', null, 'deep-fill');
          fill.dataset.direction = direction;
          fill.style.width = (stock.sessions ? 100 * stock[direction] / stock.sessions : 0) + '%';
          track.append(fill);
          row.append(node('span', label), track, node('strong', stock[direction]));
          bars.append(row);
        }
        if (!visibleBars) bars.append(node('p', 'No classified daily movements are available for this period.'));
        card.append(bars);
        card.append(returnDistribution(stock.timeline));
        const months = monthlyReturns(stock.monthlyReturns ?? [], stock.timeline);
        card.append(months);
        el('results').append(card);
        observeAnalysisEntrance(bars);
        observeAnalysisEntrance(months);

    const summary = el('session-summary');
    (summary || el('status')).textContent = formatDateText(data.start) + ' to ' + formatDateText(data.end) +
      ' · ' + data.savedSessions + ' NSE sessions saved · Latest saved session ' +
      (formatDateText(data.latestSavedSession) || 'unavailable');
    if (summary) {
      summary.hidden = false;
      el('status').hidden = true;
    }
  }

  let coverageRevision = 0;
  function updateCoverage(status) {
    coverageRevision++;
    renderHistoryStatus(el('history-status'), status);
    const trigger = el('coverage-trigger');
    if (!trigger) return;
    const state = historyCoverageState(status);
    trigger.dataset.coverage = state;
    const label = 'NSE history ' + state;
    trigger.setAttribute('aria-label', label + '. Open history details.');
    trigger.title = label;
  }

  async function checkCoverage() {
    const revision = ++coverageRevision;
    const status = await fetchHistoryStatus();
    if (revision === coverageRevision) updateCoverage(status);
  }

  let valuationRequest;
  const multiple = value => value.toFixed(2) + '×';
  function drawValuation(data) {
    const summary = el('value-summary');
    const source = node('a', 'Screener');
    source.href = data.source;
    source.target = '_blank';
    source.rel = 'noopener';
    el('value-source').append(source, ' · ' + data.financialBasis +
      (data.asOf ? ' · ' + data.asOf : '') + ' · Retrieved ' + formatIstTimestamp(data.fetchedAt));
    if (data.reason) {
      summary.replaceChildren(node('strong', 'Valuation unavailable'), node('p', data.reason));
      return;
    }
    const labels = {
      below: 'Potentially undervalued relative to peers',
      above: 'Potentially overvalued relative to peers',
      within: 'Within the typical peer range'
    };
    const gap = data.difference === 0 ? 'at the peer median'
      : Math.abs(data.difference).toFixed(1) + '% ' + (data.difference < 0 ? 'below' : 'above') + ' the peer median';
    summary.replaceChildren(node('strong', labels[data.position]),
      node('p', data.symbol + ' trades at ' + multiple(data.pe) + ' earnings, ' + gap + ' of ' + multiple(data.median) + '.'),
      node('p', 'Middle 50% of ' + data.peers.length + ' peers · ' + multiple(data.low) + '–' + multiple(data.high) +
        ' · Relative comparison only. Intrinsic value may differ.'));

    const zones = node('div', null, 'valuation-zones');
    for (const [key, title, range] of [
      ['below', 'Undervalued', '< ' + multiple(data.low)],
      ['within', 'Typical range', multiple(data.low) + ' – ' + multiple(data.high)],
      ['above', 'Overvalued', '> ' + multiple(data.high)]
    ]) {
      const zone = node('div');
      zone.dataset.zone = key;
      zone.append(node('strong', title), node('span', range));
      if (key === data.position) {
        zone.setAttribute('aria-current', 'true');
        zone.append(node('b', '▲ ' + data.symbol + ' ' + multiple(data.pe)));
      }
      zones.append(zone);
    }
    const rows = [data, ...data.peers];
    const max = Math.max(...rows.map(item => item.pe));
    const bars = node('div', null, 'deep-bars deep-pe-bars');
    bars.style.setProperty('--peer-median', (100 * data.median / max) + '%');
    for (const item of rows) {
      const row = node('div', null, 'deep-bar');
      const track = node('div', null, 'deep-track');
      track.setAttribute('aria-hidden', 'true');
      const fill = node('div', null, 'deep-fill');
      fill.style.width = (100 * item.pe / max) + '%';
      track.append(fill);
      row.append(node(item === data ? 'strong' : 'span', item.symbol), track, node('strong', multiple(item.pe)));
      bars.append(row);
    }
    const details = node('details');
    details.append(node('summary', 'Current P/E by company'), bars);
    el('value-chart').append(zones, details);
  }

  // Fetch fundamentals independently so slow peer data never delays NSE history.
  async function loadValuation(symbol, refresh) {
    valuationRequest?.abort();
    if (el('curves')) valuationHistory(symbol);
    if (!el('valuation')) return;
    el('valuation').hidden = !symbol;
    el('value-chart').replaceChildren();
    el('value-source').replaceChildren();
    if (!symbol) return;
    el('value-title').textContent = symbol + ' · Peer valuation';
    const summary = el('value-summary');
    summary.textContent = 'Comparing price-to-earnings ratios…';
    const request = valuationRequest = new AbortController();
    const timer = setTimeout(() => request.abort(), 30000);
    try {
      const params = new URLSearchParams({symbol});
      if (refresh) params.set('refresh', '1');
      const response = await fetch('/api/deep-research/valuation?' + params, {signal:request.signal});
      if (!response.ok) throw Error();
      const data = await response.json();
      if (request === valuationRequest && data.symbol === symbol) drawValuation(data);
    } catch {
      if (request === valuationRequest) summary.textContent = 'Valuation unavailable. Refresh stock data to retry.';
    } finally {
      clearTimeout(timer);
    }
  }

  async function showStock(refresh = false) {
    el('monthly-help')?.hidePopover();
    el('distribution-help')?.hidePopover();
    el('status').hidden = false;
    if (el('session-summary')) el('session-summary').hidden = true;
    activeRequest?.abort();
    activeRequest = null;
    clearAnalysisEntrances(el('results'));
    el('results').replaceChildren();
    const stock = slots[activeSlot];
    loadValuation(stock?.symbol, refresh);
    if (!stock) {
      el('status').textContent = 'Search for a stock to fill the selected slot.';
      selection();
      return;
    }
    const controller = activeRequest = new AbortController();
    selection();
    el('status').textContent = 'Reading saved history for ' + stock.symbol + '…';
    const timeout = setTimeout(() => controller.abort('timeout'), 30000);
    try {
      const response = await fetch('/api/deep-research?' + new URLSearchParams({symbol:stock.symbol}),
        {signal:controller.signal});
      const data = await response.json();
      if (activeRequest !== controller) return;
      if (!response.ok) throw Error(data.error);
      updateCoverage(data.historyStatus);
      render(data);
    } catch {
      if (activeRequest !== controller) return;
      el('status').textContent = 'History for ' + stock.symbol + ' could not be read. Select Refresh stock data to retry.';
    } finally {
      clearTimeout(timeout);
      if (activeRequest === controller) {
        activeRequest = null;
        selection();
      }
    }
  }

  el('search-form').addEventListener('submit', async event => {
    event.preventDefault();
    const id = ++searchId;
    el('matches').replaceChildren();
    el('search-status').textContent = 'Searching NSE stock directory?';
    try {
      const response = await fetch('/api/stocks/search?' + new URLSearchParams({q:el('query').value.trim()}));
      const data = await response.json();
      if (id !== searchId) return;
      if (!response.ok) throw Error(data.error);
      el('search-status').textContent = data.warning || (data.results.length ? 'Choose a stock to fill a slot.' : 'No matching stocks.');
      for (const stock of data.results) {
        const add = node('button', stock.symbol + ' ? ' + stock.name, 'secondary');
        add.type = 'button';
        add.disabled = savingSlots;
        add.onclick = () => {
          const existing = slots.findIndex(item => item?.symbol === stock.symbol);
          const empty = slots[activeSlot] ? slots.findIndex(item => !item) : activeSlot;
          if (existing < 0 && empty < 0) {
            el('search-status').textContent = 'All five slots are filled. Remove a stock to add another.';
            return;
          }
          if (existing >= 0) {
            activeSlot = existing;
            showStock();
          } else {
            saveSlot(empty, {symbol: stock.symbol, name: stock.name});
          }
        };
        el('matches').append(add);
      }
    } catch {
      if (id === searchId) el('search-status').textContent = 'Stock search is temporarily unavailable. Try again shortly.';
    }
  });
  el('analyze').addEventListener('click', () => showStock(true));
  selection();
  // Other tabs do not need to read slots or start an NSE download.
  async function openDeepResearch() {
    if (location.hash.split('/')[0] !== '#deep-research') return;
    const route = location.hash;
    const symbol = stockSymbolFromHash('deep-research');
    checkCoverage();
    if (!slotsReady) {
      slotsRequest ??= loadSlots().finally(() => { slotsRequest = null; });
      await slotsRequest;
    }
    if (!slotsReady || route !== location.hash) return;
    const index = symbol ? slots.findIndex(stock => stock?.symbol === symbol) : -1;
    if (symbol && index < 0) {
      loadValuation(null);
      activeRequest?.abort();
      activeRequest = null;
      clearAnalysisEntrances(el('results'));
      el('results').replaceChildren();
      if (el('session-summary')) el('session-summary').hidden = true;
      el('status').hidden = false;
      el('status').textContent = 'Choose ' + symbol + ' below to add it to a stock slot.';
      selection();
      el('query').value = symbol;
      el('search-form').requestSubmit();
      return;
    }
    if (index >= 0) activeSlot = index;
    showStock();
  }
  window.addEventListener('hashchange', openDeepResearch);
  openDeepResearch();
})();
