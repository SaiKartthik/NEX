// Request sector news analysis and render the timeline, summaries, and market comparison.
(() => {
  const el = id => document.getElementById('news-' + id);
  const make = (tag, value, className) => {
    const item = document.createElement(tag);
    if (value != null) item.textContent = value;
    if (className) item.className = className;
    return item;
  };
  const pct = value => value == null ? 'Unavailable' : value.toFixed(2) + '%';
  const count = new Intl.NumberFormat('en-IN');
  let activeRequest;
  let filtersLoaded = false;
  let engineReady = false;
  const today = new Date(Date.now() + 330 * 60_000);
  el('end').value = formatDateText(today.toISOString().slice(0, 10));
  today.setUTCDate(today.getUTCDate() - 6);
  el('start').value = formatDateText(today.toISOString().slice(0, 10));

  function applyStockLink() {
    const sectorMatch = /^#sector-news\/sector\/([^/]+)$/.exec(location.hash);
    if (sectorMatch) {
      activeRequest?.abort();
      if (!filtersLoaded) return;
      let sector;
      try {
        sector = decodeURIComponent(sectorMatch[1]);
      } catch {
        el('status').textContent = 'Choose a sector to search for news.';
        return;
      }
      if (![...el('sector').options].some(option => option.value === sector)) {
        el('status').textContent = 'This sector is unavailable. Choose a sector from the list.';
        return;
      }
      el('sector').value = sector;
      el('symbol').value = '';
      el('results').hidden = true;
      if (engineReady) analyze();
      return;
    }
    const match = /^#sector-news\/([A-Za-z0-9%&.\-]+)$/.exec(location.hash);
    if (!match) return;
    try {
      el('symbol').value = decodeURIComponent(match[1]);
      activeRequest?.abort();
      el('sector').value = '';
      el('results').hidden = true;
      el('status').textContent = 'Select Analyze news to look up coverage for this stock.';
    } catch {
      el('status').textContent = 'Enter an NSE symbol to look up stock news.';
    }
  }

  function list(id, items) {
    el(id).replaceChildren(...(items.length ? items : ['No matches']).map(value => make('li', value)));
  }

  function timelineEvent(event) {
    const card = make('article', null, 'stock-search-panel news-event');
    const sentiment = make('span', event.sentiment, 'news-sentiment');
    sentiment.dataset.sentiment = event.sentiment.toLowerCase();
    card.append(make('h3', event.title), sentiment);
    card.append(make('p', `First published ${formatIstTimestamp(event.publishedAt)} · Event date ${event.eventDate ? formatDateText(event.eventDate) : 'not stated'}`));
    card.append(make('p', [...event.categories, ...event.sectors, ...event.companies].join(' · ')));
    const sources = make('details');
    sources.append(make('summary', `${event.sources.length} source articles`));
    const links = make('ul');
    for (const source of event.sources) {
      const entry = make('li');
      const link = make('a', source.title);
      link.href = source.url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      entry.append(link, make('span', ` · ${source.publisher} · ${formatIstTimestamp(source.publishedAt)}${source.redirect ? ' · via Google News' : ''}`));
      links.append(entry);
    }
    sources.append(links);
    card.append(sources);
    return card;
  }

  function render(data) {
    const { summary, market, timeline, feeds, warnings, updatedAt } = data;
    el('summary').textContent = summary.period;
    el('feeds').textContent = feeds.map(feed => feed.provider + ' · ' + (feed.fetched == null ? 'Unavailable' : feed.fetched + ' items fetched')).join(' | ');
    list('sentiment', Object.entries(summary.sentiment).map(([label, total]) => `${label} · ${total}`));
    for (const group of ['categories', 'companies', 'topics']) {
      list(group, summary[group].map(item => `${item.name}${item.symbol && item.symbol !== item.name ? ' (' + item.symbol + ')' : ''} · ${item.count}`));
    }
    el('timeline').replaceChildren(...(timeline.length ? timeline.map(timelineEvent) : [make('p', 'No matching dated coverage.')]));
    el('market-note').textContent = market.note;
    const marketEmpty = el('market-empty');
    marketEmpty.replaceChildren();
    marketEmpty.hidden = Boolean(market.observations.length);
    if (!market.observations.length) {
      const link = make('a', 'Opportunities');
      link.href = '#opportunities';
      marketEmpty.append('No saved NSE sessions match these articles. Analyze the relevant trading dates in ', link, '.');
    }
    const rows = market.observations.map(row => {
      const entry = make('tr');
      entry.append(...[`${formatDateText(row.date)} (vs ${formatDateText(row.previousDate)})`, row.events,
        pct(row.return), pct(row.breadth), pct(row.volumeChange), row.constituents].map(value => make('td', value)));
      const stocks = make('td');
      for (const stock of row.stocks) {
        const volume = stock.volume == null ? 'volume unavailable' : `${count.format(stock.volume)} shares`;
        stocks.append(make('div', `${stock.symbol} · ${pct(stock.return)} · ${volume}`));
      }
      if (!row.stocks.length) stocks.textContent = 'No matched mentions';
      entry.append(stocks);
      return entry;
    });
    el('market-rows').replaceChildren(...rows);
    const metrics = { return: 'Equal-weight return', breadth: 'Advancing stocks', volumeChange: 'Volume change' };
    list('correlations', market.correlations.length ? market.correlations.map(item =>
      `Indicative sentiment vs ${metrics[item.metric] || item.metric} · Pearson r = ${item.r} · ${item.sessions} sessions`) :
      ['Correlation requires at least five matched sessions with varying sentiment and market values.']);
    el('status').textContent = [`Last checked ${formatIstTimestamp(updatedAt)}`, ...warnings.map(formatDateText)].join(' · ');
    el('status').classList.toggle('stale', Boolean(warnings.length));
    el('results').hidden = false;
    observeAnalysisEntrance(el('results').querySelector('.news-distributions'));
  }

  async function analyze(event) {
    event?.preventDefault();
    activeRequest?.abort();
    const start = parseDisplayDate(el('start').value.trim());
    const end = parseDisplayDate(el('end').value.trim());
    if (!start || !end || start > end) {
      el('status').textContent = 'Enter valid dates in DD-MM-YYYY order, with From on or before To.';
      return;
    }
    const query = new URLSearchParams({ start, end, sector: el('sector').value,
      symbol: el('symbol').value.trim(), region: el('region').value });
    el('load').disabled = true;
    el('results').hidden = true;
    el('status').classList.remove('stale');
    el('status').textContent = 'Checking available feeds and saved NSE sessions…';
    const controller = activeRequest = new AbortController();
    const timeout = setTimeout(() => controller.abort('timeout'), 50_000);
    try {
      const response = await fetch('/api/sector-news?' + query, { signal: controller.signal });
      const data = await response.json();
      if (activeRequest !== controller || controller.signal.aborted) return;
      if (data.setupRequired) {
        engineReady = false;
        el('status').textContent = data.message;
        el('status').classList.add('stale');
        el('load').disabled = true;
        return;
      }
      if (!response.ok) throw new Error(data.error || 'Sector news is temporarily unavailable.');
      render(data);
    } catch (error) {
      if (controller.signal.aborted && controller.signal.reason !== 'timeout') return;
      el('status').classList.add('stale');
      el('status').textContent = controller.signal.aborted ? 'The feeds took too long. Try again shortly.' : error.message;
    } finally {
      clearTimeout(timeout);
      if (activeRequest === controller) {
        activeRequest = null;
        el('load').disabled = !engineReady;
      }
    }
  }

  let filtersRequest;
  function openSectorNews() {
    if (location.hash.split('/')[0] !== '#sector-news') return;
    if (filtersLoaded) {
      applyStockLink();
      return;
    }
    if (filtersRequest) return;
    filtersRequest = fetch('/api/sector-news/sectors').then(response => {
      if (!response.ok) throw new Error('Sector filters are temporarily unavailable.');
      return response.json();
    }).then(data => {
      for (const sector of data.sectors) el('sector').add(new Option(sector, sector));
      filtersLoaded = true;
      engineReady = data.ready !== false;
      el('load').disabled = !engineReady;
      el('status').textContent = engineReady ? 'Choose a period to analyze available news.' : data.message;
      el('status').classList.toggle('stale', !engineReady);
      if (location.hash.split('/')[0] === '#sector-news') applyStockLink();
    }).catch(() => {
      el('status').textContent = 'Sector filters are unavailable. Reopen Sector News to retry.';
      el('status').classList.add('stale');
      el('load').disabled = true;
    }).finally(() => { filtersRequest = null; });
  }
  el('form').addEventListener('submit', analyze);
  window.addEventListener('hashchange', openSectorNews);
  openSectorNews();
})();
