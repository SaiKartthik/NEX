(() => {
  const el = id => document.getElementById('deep-' + id);
  let slots = Array(5).fill(null);
  let slotsReady = false;
  let savingSlots = false;
  let slotMessage = 'Loading saved stock slots…';
  const summaries = new Map();
  let activeSlot = 0;
  let activeRequest;
  let searchId = 0;
  let intervalCount = 10;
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
      choose.setAttribute('aria-controls', 'deep-results');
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
      ({slots} = await response.json());
      slotsReady = true;
      slotMessage = '';
      activeSlot = Math.max(0, slots.findIndex(Boolean));
      showStock();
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
      for (const symbol of summaries.keys()) {
        if (!slots.some(item => item?.symbol === symbol)) summaries.delete(symbol);
      }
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

  function dailyCalendar(timeline) {
    const section = node('section', null, 'deep-daily-calendar');
    section.append(node('h3', 'Daily movements by month'));
    section.append(node('p', 'Each square represents a saved session. Hover or focus for its date, movement and close.'));
    const months = new Map();
    for (const day of timeline) {
      const month = day.date.slice(0, 7);
      if (!months.has(month)) months.set(month, []);
      months.get(month).push(day);
    }

    const grid = node('div', null, 'deep-calendar-months');
    for (const [month, sessions] of months) {
      const name = formatMonth(month);
      const group = node('section', null, 'deep-calendar-month');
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
      group.append(node('h4', name), node('p', totals.join(' · ')), days);
      grid.append(group);
    }
    section.append(grid);
    return section;
  }

  function monthlyHeatmap(months) {
    const section = node('section', null, 'deep-monthly');
    section.append(node('h3', 'Monthly returns'));
    const heatmap = node('ul', null, 'deep-heatmap');
    const scale = Math.max(1, ...months.map(month => Math.abs(month.changePercent ?? 0)));
    for (const month of months) {
      const cell = node('li');
      const name = formatMonth(month.month);
      const change = month.changePercent;
      cell.append(node('span', name + (month.monthToDate ? ' (MTD)' : '')));
      cell.append(node('strong', change === null ? 'Unavailable' : formatPercent(change)));
      if (change !== null) {
        cell.dataset.direction = change > 0 ? 'advances' : change < 0 ? 'dips' : 'unchanged';
        cell.style.setProperty('--heat', (12 + 31 * Math.abs(change) / scale) + '%');
        cell.title = formatDateText(month.startDate) + ' to ' + formatDateText(month.endDate);
      }
      heatmap.append(cell);
    }
    section.append(heatmap, node('p', 'Each month compares its last saved NSE session with the previous month’s last saved session. Returns need both closes. MTD means month to date.'));
    return section;
  }

  function returnDistribution(timeline) {
    const section = node('section', null, 'deep-distribution');
    section.append(node('h3', 'Daily percentage changes'));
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
    const describe = day => formatPercent(day.changePercent) + ' on ' + formatDateText(day.date);
    section.append(node('p', 'Largest rise: ' + (maximum > 0 ? describe(highest) : 'None') +
      ' · Largest dip: ' + (minimum < 0 ? describe(lowest) : 'None')));
    section.append(node('p', days.length + ' comparable sessions. Changes use the previous saved NSE session’s close.'));

    const input = node('input');
    Object.assign(input, {type: 'number', min: '2', max: '50', step: '1', value: intervalCount});
    input.disabled = minimum === 0 && maximum === 0;
    const label = node('label', 'Number of intervals (2–50) ');
    label.append(input);
    const distribution = node('div');
    section.append(label, distribution);

    function draw() {
      const lossCount = minimum >= 0 ? 0 : maximum <= 0 ? intervalCount
        : Math.max(1, Math.min(intervalCount - 1,
          Math.round(intervalCount * (-minimum / (maximum - minimum)))));
      const gainCount = maximum > 0 ? intervalCount - lossCount : 0;

      function bins(start, end, count, direction) {
        const width = (end - start) / count;
        return Array.from({length: count}, (_, index) => ({
          lower: index === 0 ? start : start + width * index,
          upper: index === count - 1 ? end : start + width * (index + 1),
          direction, frequency: 0,
          includesUpper: direction === 'advances' && index === count - 1,
          digits: Math.min(12, Math.max(2, 1 - Math.floor(Math.log10(width))))
        }));
      }

      const losses = bins(minimum, 0, lossCount, 'dips');
      const gains = bins(0, maximum, gainCount, 'advances');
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
      const table = node('table');
      const header = table.createTHead().insertRow();
      for (const title of ['Daily change', 'Frequency (days)']) {
        const heading = node('th', title);
        heading.scope = 'col';
        header.append(heading);
      }
      const body = table.createTBody();
      const axisHeading = node('th');
      axisHeading.scope = 'col';
      const axis = node('div', null, 'deep-frequency-axis');
      axis.append(node('span', 'Losses'), node('span', '0%'), node('span', 'Gains'));
      axisHeading.append(axis);
      header.append(axisHeading);
      const maxFrequency = Math.max(...rows.map(row => row.frequency));
      for (const {lower, upper, direction, frequency, includesUpper, digits} of rows) {
        const row = body.insertRow();
        row.insertCell().textContent = direction === 'unchanged' ? '0%'
          : (lower === 0 ? '(' : '[') + formatPercent(lower, digits) + ', ' +
            formatPercent(upper, digits) + (includesUpper ? ']' : ')');
        row.insertCell().textContent = frequency;
        const meter = node('div', null, 'deep-track deep-diverging');
        meter.setAttribute('aria-hidden', 'true');
        const fill = node('div', null, 'deep-fill');
        fill.dataset.direction = direction;
        if (direction !== 'unchanged') fill.style.width = (50 * frequency / maxFrequency) + '%';
        meter.append(fill);
        row.insertCell().append(meter);
      }
      distribution.replaceChildren(table, node('p', 'Bar length shows the number of days. Brackets include an endpoint. Parentheses exclude it. Unchanged days are counted at 0%.'));
    }

    input.addEventListener('input', () => {
      if (!input.validity.valid || !input.value) return;
      intervalCount = input.valueAsNumber;
      draw();
    });
    draw();
    return section;
  }

  function render(data) {
    const stock = data.stocks[0];
    el('results').replaceChildren();
        const card = node('section', null, 'stock-search-panel');
        card.append(node('h2', stock.symbol + ' · ' + slots[activeSlot].name));
        card.append(node('p', stock.sessions + ' sessions with saved closes · ' + stock.tradedSessions + ' sessions with positive reported volume.'));
        card.append(node('p', stock.first ? formatDateText(stock.first) + ' to ' + formatDateText(stock.last) : 'No saved closes in this period. Analyze this period in Opportunities to save history.'));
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
        if (stock.timeline.length) card.append(dailyCalendar(stock.timeline));
        card.append(returnDistribution(stock.timeline));
        if (stock.monthlyReturns) card.append(monthlyHeatmap(stock.monthlyReturns));
        el('results').append(card);

    el('status').textContent = formatDateText(data.start) + ' to ' + formatDateText(data.end) +
      ' ? ' + data.savedSessions + ' NSE sessions saved ? Latest saved session ' +
      (formatDateText(data.latestSavedSession) || 'unavailable');
  }

  async function showStock(refresh = false) {
    activeRequest?.abort();
    activeRequest = null;
    el('results').replaceChildren();
    const stock = slots[activeSlot];
    if (!stock) {
      el('status').textContent = 'Search for a stock to fill the selected slot.';
      selection();
      return;
    }
    if (!refresh && summaries.has(stock.symbol)) {
      render(summaries.get(stock.symbol));
      selection();
      return;
    }
    const controller = activeRequest = new AbortController();
    selection();
    el('status').textContent = 'Reading saved history for ' + stock.symbol + '?';
    const timeout = setTimeout(() => controller.abort('timeout'), 30000);
    try {
      const response = await fetch('/api/deep-research?' + new URLSearchParams({symbol:stock.symbol}),
        {signal:controller.signal});
      const data = await response.json();
      if (activeRequest !== controller) return;
      if (!response.ok) throw Error(data.error);
      summaries.set(stock.symbol, data);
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
  loadSlots();
})();
