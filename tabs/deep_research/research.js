(() => {
  const el = id => document.getElementById('deep-' + id);
  const slots = Array(5).fill(null);
  const summaries = new Map();
  let activeSlot = 0;
  let activeRequest;
  let searchId = 0;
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
        const remove = node('button', '?', 'secondary deep-slot-remove');
        remove.type = 'button';
        remove.setAttribute('aria-label', 'Remove ' + stock.symbol);
        remove.onclick = () => {
          summaries.delete(stock.symbol);
          slots[index] = null;
          if (index === activeSlot) {
            const next = slots.findIndex(Boolean);
            if (next >= 0) activeSlot = next;
            showStock();
          }
          selection();
        };
        slot.append(remove);
      }
      el('selected').append(slot);
    });
    el('slot-status').textContent = slots.filter(Boolean).length + ' of 5 slots filled.';
    el('analyze').disabled = !slots[activeSlot] || Boolean(activeRequest);
    el('analyze').textContent = 'Refresh stock data';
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
        const days = node('ul', null, 'deep-calendar');
        days.setAttribute('aria-label', 'Daily closing movements');
        for (const day of stock.timeline) {
          const mark = node('li', null, 'deep-day');
          mark.dataset.direction = day.direction;
          mark.title = formatDateText(day.date) + ' · ' + labels[day.direction] + ' · ₹' + day.close;
          mark.setAttribute('aria-label', mark.title);
          mark.tabIndex = 0;
          days.append(mark);
        }
        card.append(node('p', 'Each square represents one saved session. Hover or focus for its date, movement and close.'), days);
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
        add.onclick = () => {
          const existing = slots.findIndex(item => item?.symbol === stock.symbol);
          const empty = slots[activeSlot] ? slots.findIndex(item => !item) : activeSlot;
          if (existing < 0 && empty < 0) {
            el('search-status').textContent = 'All five slots are filled. Remove a stock to add another.';
            return;
          }
          activeSlot = existing >= 0 ? existing : empty;
          slots[activeSlot] = stock;
          selection();
          showStock();
        };
        el('matches').append(add);
      }
    } catch {
      if (id === searchId) el('search-status').textContent = 'Stock search is temporarily unavailable. Try again shortly.';
    }
  });
  el('analyze').addEventListener('click', () => showStock(true));
  selection();
})();
