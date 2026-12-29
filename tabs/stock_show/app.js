(() => {
  const el = id => document.getElementById('show-' + id);
  const root = document.getElementById('stock-show-deck');
  const endpoint = '/api/stock-show';
  const money = new Intl.NumberFormat('en-IN', {style: 'currency', currency: 'INR', maximumFractionDigits: 2});
  const integer = new Intl.NumberFormat('en-IN');
  const directions = ['passed', 'failed', 'missing'];
  const portfolioKey = 'nex-stock-show-paper-v1';
  const defaults = {capital: 50000, riskPerTrade: 250, maxOpenRisk: 750, maxDeployment: 40000,
    maxAllocation: 15000, maxPositions: 3, chargesBps: 12, slippageBps: 10};
  let rules = defaults;
  let loaded = false;
  let scanRequest, detailRequest, backtestRequest;
  let columnFilters = [];
  let filterTimer;
  let latestScanDay;
  const marks = new Map();

  function node(tag, text, className) {
    const item = document.createElement(tag);
    if (text != null) item.textContent = text;
    if (className) item.className = className;
    return item;
  }
  const num = (value, places = 2) => Number.isFinite(value) ? value.toFixed(places) : 'Unavailable';
  const cash = value => Number.isFinite(value) ? money.format(value) : 'Unavailable';
  const pct = value => Number.isFinite(value) ? (value > 0 ? '+' : '') + value.toFixed(2) + '%' : 'Unavailable';
  const units = value => Number.isFinite(value) ? integer.format(value) : 'Unavailable';
  const day = value => value ? formatDateText(value) : 'Unavailable';
  function grid(entries) {
    const list = node('dl', null, 'show-grid');
    for (const [label, value] of entries) {
      const card = node('div');
      card.append(node('dt', label), node('dd', value));
      list.append(card);
    }
    return list;
  }
  function table(headers, rows, filterTypes) {
    const scroll = node('div', null, 'table-scroll');
    const data = node('table');
    const head = data.createTHead().insertRow();
    for (const label of headers) {
      const heading = node('th', label);
      heading.scope = 'col';
      head.append(heading);
    }
    const body = data.createTBody();
    for (const values of rows) {
      const row = body.insertRow();
      for (const value of values) {
        const cell = row.insertCell();
        if (value instanceof Node) cell.append(value);
        else cell.textContent = value;
      }
    }
    scroll.append(data);
    addTableFilters(data, filterTypes);
    return scroll;
  }
  async function get(url, signal) {
    const response = await fetch(url, {signal, cache: 'no-store'});
    const payload = await response.json();
    if (!response.ok) throw Error(payload.error || 'Stock Show is unavailable.');
    return payload;
  }
  async function poll(url, signal) {
    let target = url;
    while (true) {
      const result = await get(target, signal);
      if (!result.pending) return result;
      if (result.job) target = endpoint + '/backtest?' + new URLSearchParams({job: result.job});
      await new Promise(resolve => setTimeout(resolve, 1500));
      signal?.throwIfAborted();
    }
  }
  function options(select, values, label) {
    const previous = select.value;
    select.replaceChildren(new Option(label, ''), ...values.map(value => new Option(value, value)));
    if (values.includes(previous)) select.value = previous;
  }
  function status(target, message, warning = false) {
    target.textContent = message;
    target.classList.toggle('stale', warning);
  }
  function showCoverage(result) {
    const trigger = el('coverage-trigger');
    const summary = el('coverage');
    if (!result) {
      el('coverage-details')?.hidePopover();
      if (trigger) trigger.hidden = true;
      return;
    }
    const missing = result.missingDates?.length ?? 0;
    const failed = result.failedReports?.length ?? 0;
    const complete = Boolean(result.asOf && result.reportCount && Array.isArray(result.missingDates) && !missing && !failed);
    const label = complete ? 'Report coverage complete' : 'Report coverage incomplete';
    const sources = result.referenceSources?.join(', ') || 'none loaded';
    status(summary, result.asOf
      ? `First indexed report ${day(result.first)} · ${result.reportCount} daily reports · ${missing} expected report dates missing in the past year · Supplemental files: ${sources}.`
        + (failed ? ` ${failed} reports could not be indexed.` : '')
      : 'No daily NSE reports have been indexed.' + (failed ? ` ${failed} reports could not be indexed.` : ''), !complete);
    if (!trigger) {
      summary.hidden = false;
      return;
    }
    trigger.dataset.coverage = complete ? 'complete' : 'incomplete';
    trigger.setAttribute('aria-label', label + '. Open coverage details.');
    trigger.title = label;
    trigger.hidden = false;
  }
  const columnKeys = ['columnSymbol', 'columnCompany', 'columnPrice', 'minDayChange',
    'columnVolume', 'columnScore', 'columnStrategy', 'columnReward'];
  async function scan() {
    clearTimeout(filterTimer);
    scanRequest?.abort();
    const request = scanRequest = new AbortController();
    const query = new URLSearchParams(new FormData(el('filter')));
    for (const {index, input} of columnFilters) {
      if (input.value.trim()) query.set(columnKeys[index], input.value.trim());
    }
    showCoverage(null);
    el('status').hidden = false;
    status(el('status'), 'Indexing saved NSE reports and ranking stocks. First scans can take a moment.');
    let waiting = true;
    async function progress() {
      try {
        const counts = await get(endpoint + '/status', request.signal);
        if (!waiting || scanRequest !== request || !counts.savedFiles) return;
        status(el('status'), counts.indexedFiles < counts.savedFiles
          ? 'Indexing saved NSE reports: ' + counts.indexedFiles + ' of ' + counts.savedFiles + ' dates ready.'
          : 'Daily reports are indexed. Calculating and ranking stock setups…');
      } catch { /* The scan response reports any error that affects the results. */ }
    }
    const timer = setInterval(progress, 2500);
    try {
      const result = await poll(endpoint + '?' + query, request.signal);
      if (scanRequest !== request) return;
      loaded = true;
      rules = result.portfolioDefaults;
      latestScanDay = result.asOf;
      options(el('filter').elements.sector, result.sectors, 'All sectors');
      options(el('filter').elements.strategy, result.strategies, 'All strategies');
      options(el('backtest').elements.strategy, result.strategies, 'All strategies');
      showCoverage(result);
      const scanSummary = result.asOf
        ? `NSE close ${day(result.asOf)} · ${units(result.scanned)} EQ stocks with trading volume scanned.`
        : 'No daily NSE reports have been indexed. Check the background history worker.';
      const summary = el('scan-summary');
      if (summary) summary.textContent = scanSummary;
      status(el('status'), scanSummary, !result.asOf);
      el('status').hidden = Boolean(summary && result.asOf);
      const body = el('rows');
      body.replaceChildren();
      for (const stock of result.rows) {
        marks.set(stock.symbol, {price: stock.price, day: result.asOf});
        const row = body.insertRow();
        const button = node('button', stock.symbol, 'secondary');
        button.type = 'button';
        button.onclick = () => inspect(stock.symbol);
        row.insertCell().append(button);
        for (const value of [stock.name + ' · ' + (stock.sector || 'Unclassified'), cash(stock.price), pct(stock.change),
          units(stock.volume) + ' / ' + num(stock.relativeVolume),
          `${stock.score.points}/100 · ${stock.score.coverage}% coverage`,
          stock.strategies.join(', ') || 'No setup', num(stock.riskReward)]) row.insertCell().textContent = value;
        if (el('table')) {
          row.setAttribute('role', 'row');
          const headings = el('table').tHead.rows[0].cells;
          for (const [index, cell] of Array.from(row.cells).entries()) {
            cell.setAttribute('role', 'cell');
            cell.dataset.label = headings[index].textContent;
          }
        }
      }
      el('results').hidden = false;
      el('count').textContent = result.matches
        ? `Showing ${result.rows.length} of ${result.matches} matching stocks`
        : 'No matching stocks.';
      refreshMarks();
    } catch (error) {
      if (error.name !== 'AbortError' && scanRequest === request) {
        el('status').hidden = false;
        status(el('status'), error.message, true);
      }
    } finally {
      waiting = false;
      clearInterval(timer);
    }
  }
  function breakdown(model) {
    const block = node('section', null, 'show-score');
    block.append(node('h3', 'Score breakdown'), node('p', `${model.points}/100 · ${model.band} · ${model.coverage}% coverage`));
    for (const factor of model.factors) {
      const details = node('details');
      const checks = node('ul');
      details.append(node('summary', `${factor.name}: ${factor.points}/${factor.weight} · ${factor.available} evaluable points`));
      for (const rule of factor.rules) {
        const result = directions.includes(rule.state) ? rule.state : 'missing';
        checks.append(node('li', `${rule.reason} · ${result} · ${rule.points} possible points`,
          result === 'missing' ? 'risk-label' : ''));
      }
      details.append(checks);
      block.append(details);
    }
    return block;
  }
  async function inspect(symbol) {
    detailRequest?.abort();
    const request = detailRequest = new AbortController();
    const target = el('detail');
    target.hidden = false;
    target.replaceChildren(node('p', 'Loading the score for ' + symbol + '…'));
    target.scrollIntoView({block: 'start'});
    try {
      const data = await poll(endpoint + '?' + new URLSearchParams({symbol}), request.signal);
      if (detailRequest !== request) return;
      const stock = data.stock;
      const tech = stock.technical;
      marks.set(symbol, {price: stock.price, day: stock.day});
      const title = node('h2', symbol + ' · ' + stock.name);
      const links = node('div', null, 'show-actions');
      for (const [name, hash] of [['Stock Research', 'research'], ['Price Chart', 'chart']]) {
        const link = node('a', name);
        link.href = '#' + hash + '/' + encodeURIComponent(symbol);
        links.append(link);
      }
      const reportLink = node('a', 'NSE reports');
      reportLink.href = data.source;
      reportLink.target = '_blank';
      reportLink.rel = 'noopener';
      links.append(reportLink);
      const simulation = node('button', 'Use in simulation', 'secondary');
      simulation.onclick = () => {
        el('backtest').elements.scope.value = 'stock';
        el('backtest').elements.scope.dispatchEvent(new Event('change'));
        el('backtest').elements.symbol.value = symbol;
        el('backtest').scrollIntoView({block: 'center'});
        el('backtest').elements.symbol.focus({preventScroll: true});
      };
      links.append(simulation);
      target.replaceChildren(title, node('p', day(stock.day) + ' · ' + (stock.sector || 'Unclassified') +
        ' · ' + stock.sessions + ' stock sessions'), links,
        grid([['Close / previous close', cash(stock.price) + ' / ' + cash(stock.previous)],
          ['Open / high / low', [stock.open, stock.high, stock.low].map(cash).join(' / ')],
          ['Day change', pct(stock.change)], ['Daily volume', units(stock.volume)], ['20-day average volume', units(stock.averageVolume)],
          ['Relative volume', num(stock.relativeVolume)], ['Delivery percentage', pct(stock.delivery)],
          ['EMA 20 / 50 / 200', [tech.ema20, tech.ema50, tech.ema200].map(v => num(v)).join(' / ')],
          ['RSI 14', num(tech.rsi)], ['MACD / signal', num(tech.macd) + ' / ' + num(tech.macdSignal)],
          ['ADX / ATR', num(tech.adx) + ' / ' + num(tech.atr)],
          ['20-day excess vs Nifty / sector (pp)', num(stock.relativeNifty) + ' / ' + num(stock.relativeSector)],
          ['20-day Nifty / sector return', pct(stock.niftyReturn) + ' / ' + pct(stock.sectorReturn)],
          ['Distance from 20-day / 52-week high', pct(stock.distance20) + ' / ' + pct(stock.distance52)],
          ['Support / 20-day resistance', cash(stock.support) + ' / ' + cash(stock.resistance)],
          ['55-day resistance / 52-week high', cash(stock.resistance55) + ' / ' + cash(stock.high52)],
          ['Setups', stock.strategies.join(', ') || 'None']]),
        node('p', stock.adjustmentsApplied ? `${stock.adjustmentsApplied} supplied adjustments applied to indicator history. Displayed quotes are exchange prices.` :
          'Indicators use raw prices for this stock. Adjusted history is unavailable.'),
        breakdown(stock.score), planSection(stock, data.context), catalysts(data.events, data.context));
      if (stock.missingRecentCandles) title.after(node('p', stock.missingRecentCandles +
        ' expected sessions have no saved candle for this stock in the last 30 calendar days.', 'risk-label'));
      if (stock.abnormal) title.after(node('p', 'Check the source report for an abnormal price, prior-close difference, or volume move.', 'risk-label'));
      observeAnalysisEntrance(target);
      renderPortfolio();
    } catch (error) {
      if (error.name !== 'AbortError' && detailRequest === request) target.replaceChildren(node('p', error.message, 'risk-label'));
    }
  }
  function catalysts(events, context) {
    const section = node('section', null, 'show-block');
    section.append(node('h3', 'Catalysts and disclosures'));
    if (!events.length) section.append(node('p', 'No dated catalyst records are available for this stock.'));
    const list = node('ul', null, 'show-events');
    for (const event of events) {
      const item = node('li');
      const source = node('a', 'Open source');
      source.href = event.source;
      source.target = '_blank';
      source.rel = 'noopener noreferrer';
      item.append(node('strong', event.category + ' · ' + (event.verified ? 'Verified exchange source' : 'Unverified source') +
        ' · ' + event.sentiment), node('p', event.summary), node('p', 'Published ' + formatIstTimestamp(event.publishedAt) +
        (event.eventDate ? ' · Event ' + day(event.eventDate) : '') + (event.relevance ? ' · ' + event.relevance : '')), source);
      list.append(item);
    }
    for (const record of context.disclosures) {
      const item = node('li');
      const source = node('a', 'Open source');
      source.href = record.source;
      source.target = '_blank';
      source.rel = 'noopener noreferrer';
      item.append(node('strong', record.type + ' · ' + day(record.date)), node('p', record.summary), source);
      list.append(item);
    }
    section.append(list);
    return section;
  }
  function planSection(stock, context) {
    const plan = stock.plan;
    const section = node('section', null, 'show-block');
    section.append(node('h3', 'Paper trade plan'), node('p', plan.reason, plan.valid ? '' : 'risk-label'));
    if (plan.entry == null) return section;
    const confirmation = context.nextSessionConfirmation;
    section.append(grid([['Entry trigger', cash(plan.entry)], ['Maximum entry', cash(plan.maxEntry)], ['Stop', cash(plan.stop)],
      ['Target 1 / Target 2', cash(plan.target1) + ' / ' + cash(plan.target2)], ['Next major resistance', cash(plan.nextResistance)],
      ['Raw / cost-adjusted risk per share', cash(plan.riskPerShare) + ' / ' + cash(plan.effectiveRisk)],
      ['Potential reward per share', cash(plan.potentialReward)], ['Estimated net reward/risk', num(plan.riskReward)],
      ['Indicative quantity', units(plan.quantity)], ['Required capital', cash(plan.capital)],
      ['Estimated round-trip costs', cash(plan.estimatedCosts)], ['Open risk', cash(plan.openRisk)],
      ['Portfolio exposure', num(plan.exposure) + '%']]),
      node('p', confirmation
        ? `First saved next-session 15-minute close: ${cash(confirmation.close)} at ${formatIstTimestamp(confirmation.barEnd)} · ${confirmation.confirmed ? 'Price condition met' : 'Price condition not met'}.`
        : 'Next-session 15-minute confirmation is unavailable. Verify it before recording a paper fill.'),
      node('p', context.intradayIntervals.length ? 'Saved intraday resolutions: ' + context.intradayIntervals.join(', ') + ' minutes.' : 'No sourced intraday candles are saved.'));
    if (plan.valid && stock.strategies.length) {
      const form = node('form');
      const label = node('label', 'Confirmed paper fill price (₹)');
      const input = node('input');
      Object.assign(input, {type: 'number', min: '.01', step: 'any', required: true, placeholder: 'Enter observed fill'});
      const button = node('button', 'Record paper fill');
      button.type = 'submit';
      label.append(input);
      form.append(label, button);
      const note = node('p');
      note.setAttribute('role', 'status');
      form.onsubmit = event => {
        event.preventDefault();
        try {
          addPosition(stock, input.valueAsNumber);
          input.value = '';
          status(note, 'Paper position recorded.');
        } catch (error) {
          status(note, error.message, true);
        }
      };
      section.append(form, note);
    }
    return section;
  }

  function portfolio() {
    try {
      const value = JSON.parse(localStorage.getItem(portfolioKey));
      if (Array.isArray(value)) return value.filter(row => row && typeof row.symbol === 'string' &&
        Number.isFinite(row.quantity) && row.quantity > 0 && Number.isFinite(row.entry) && row.entry > 0 &&
        Number.isFinite(row.stop) && row.stop > 0 && Number.isFinite(row.costRate));
    } catch { /* An unavailable or invalid browser store starts an empty paper ledger. */ }
    return [];
  }
  function savePortfolio(rows) {
    try {
      localStorage.setItem(portfolioKey, JSON.stringify(rows));
    } catch {
      throw Error('The paper portfolio could not be saved in this browser.');
    }
    renderPortfolio();
  }
  const buyCost = item => item.quantity * item.entry * (1 + item.costRate);
  const risk = item => item.quantity * (item.entry - item.stop + (item.entry + item.stop) * item.costRate);
  const pnl = (item, exit) => item.quantity * exit * (1 - item.costRate) - buyCost(item);
  const total = (items, getValue) => items.reduce((sum, item) => sum + getValue(item), 0);
  function addPosition(stock, entry) {
    const plan = stock.plan;
    if (!plan.valid || !Number.isFinite(entry) || entry < plan.entry || entry > plan.maxEntry) {
      throw Error('The paper fill must be within the planned entry range.');
    }
    const rows = portfolio();
    const open = rows.filter(item => !item.closedAt);
    if (open.some(item => item.symbol === stock.symbol)) throw Error('Close the existing paper position before adding this symbol again.');
    if (open.length >= rules.maxPositions) throw Error('The maximum number of open paper positions has been reached.');
    const costRate = (rules.chargesBps + rules.slippageBps) / 10000;
    const perShareRisk = entry - plan.stop + (entry + plan.stop) * costRate;
    const perShareCost = entry * (1 + costRate);
    const target = Math.min(plan.target2, plan.nextResistance || plan.target2);
    const netReward = target - entry - (entry + target) * costRate;
    if (netReward / perShareRisk < rules.minRewardRisk) throw Error('Reward/risk is below the configured minimum at this fill.');
    const cashAvailable = rules.capital + total(rows.filter(item => item.closedAt), item => pnl(item, item.exit)) - total(open, buyCost);
    const quantity = Math.floor(Math.min(rules.riskPerTrade / perShareRisk,
      (rules.maxOpenRisk - total(open, risk)) / perShareRisk, rules.maxAllocation / perShareCost,
      (rules.maxDeployment - total(open, buyCost)) / perShareCost, cashAvailable / perShareCost));
    if (quantity < 1) throw Error('Available cash, deployment, or open risk limits prevent this position.');
    rows.push({id: String(Date.now()) + stock.symbol, symbol: stock.symbol, sector: stock.sector || 'Unclassified',
      entry, stop: plan.stop, target1: plan.target1, target2: target, quantity, costRate,
      openedAt: new Date().toISOString()});
    savePortfolio(rows);
  }
  async function refreshMarks() {
    const open = portfolio().filter(item => !item.closedAt && marks.get(item.symbol)?.day !== latestScanDay);
    await Promise.allSettled(open.map(async item => {
      const data = await get(endpoint + '?' + new URLSearchParams({symbol: item.symbol}));
      marks.set(item.symbol, {price: data.stock.price, day: data.stock.day});
    }));
    renderPortfolio();
  }
  function renderPortfolio() {
    const target = el('portfolio');
    const rows = portfolio();
    const open = rows.filter(item => !item.closedAt);
    const closed = rows.filter(item => item.closedAt).sort((a, b) => a.closedAt.localeCompare(b.closedAt));
    const realized = total(closed, item => pnl(item, item.exit));
    const invested = total(open, buyCost);
    const completeMarks = open.every(item => marks.has(item.symbol) && marks.get(item.symbol).day >= item.openedAt.slice(0, 10));
    const unrealized = completeMarks ? total(open, item => pnl(item, marks.get(item.symbol).price)) : null;
    let equity = rules.capital;
    let peak = equity;
    let drawdown = 0;
    for (const valuation of [...closed.map(item => pnl(item, item.exit)), unrealized ?? 0]) {
      equity += valuation;
      peak = Math.max(peak, equity);
      drawdown = Math.max(drawdown, 100 * (peak - equity) / peak);
    }
    target.replaceChildren(grid([['Available cash', cash(rules.capital + realized - invested)],
      ['Invested capital', cash(invested)], ['Open risk', cash(total(open, risk))],
      ['Unrealised P&L', cash(unrealized)], ['Realised P&L', cash(realized)],
      ['Paper equity drawdown¹', num(drawdown) + '%'], ['Positions', open.length + ' / ' + rules.maxPositions]]),
    node('p', '¹ Drawdown uses recorded exits and the latest available marks, so it does not capture moves between recorded values.'));
    if (open.length) {
      const sectors = new Map();
      for (const item of open) sectors.set(item.sector, (sectors.get(item.sector) || 0) + buyCost(item));
      target.append(grid([...sectors].map(([sector, value]) => [sector + ' exposure', cash(value) + ' · ' + num(100 * value / rules.capital) + '%'])));
      target.append(table(['Symbol', 'Qty', 'Fill', 'Stop', 'Targets', 'Last mark', 'Close position'], open.map(item => {
        const form = node('form', null, 'show-inline');
        const input = node('input', null, 'show-close-price');
        Object.assign(input, {type: 'number', min: '.01', step: 'any', placeholder: 'Exit ₹', required: true});
        input.setAttribute('aria-label', item.symbol + ' paper exit price');
        form.append(input, node('button', 'Close', 'secondary'));
        form.onsubmit = event => {
          event.preventDefault();
          try {
            const exit = input.valueAsNumber;
            if (!(exit > 0)) throw Error('Enter a valid paper exit price.');
            savePortfolio(portfolio().map(saved => saved.id === item.id && !saved.closedAt
              ? {...saved, exit, closedAt: new Date().toISOString()} : saved));
            status(el('portfolio-status'), 'Paper exit recorded.');
          } catch (error) { status(el('portfolio-status'), error.message, true); }
        };
        const mark = marks.get(item.symbol);
        return [item.symbol, units(item.quantity), cash(item.entry), cash(item.stop),
          cash(item.target1) + ' / ' + cash(item.target2), mark ? cash(mark.price) + ' · ' + day(mark.day) : 'Unavailable', form];
      }), ['text', 'min', 'min', 'min', 'text', 'min', 'none']));
    } else target.append(node('p', 'No open paper positions. Open a scored setup to record a confirmed fill.'));
    if (closed.length) {
      const details = node('details');
      details.append(node('summary', 'Paper trade journal'), table(['Symbol', 'Entry', 'Exit', 'Qty', 'Realised P&L'],
        closed.slice(-50).reverse().map(item => [item.symbol, cash(item.entry), cash(item.exit), units(item.quantity), cash(pnl(item, item.exit))]),
        ['text', 'min', 'min', 'min', 'min']));
      target.append(details);
    }
  }

  function metrics(stats) {
    return grid([['Trades', units(stats.trades)], ['Win rate', pct(stats.winRate)], ['Average return', pct(stats.averageReturn)],
      ['Average R', num(stats.averageR)], ['Profit factor', num(stats.profitFactor)], ['Maximum drawdown', pct(stats.drawdown)],
      ['Expectancy (R / trade)', num(stats.expectancy)], ['Average holding sessions', num(stats.averageHold)],
      ['Avg. adverse excursion (R)', num(stats.mae)], ['Avg. favourable excursion (R)', num(stats.mfe)]]);
  }
  function showBacktest(data) {
    const target = el('backtest-results');
    target.replaceChildren(node('h3', (data.symbol || 'NSE universe') + ' · ' + data.version), node('p', data.selection),
      node('p', `Per side: ${data.costAssumptions.chargesBps} bps charges and ${data.costAssumptions.slippageBps} bps slippage. Minimum reward/risk: ${data.costAssumptions.minRewardRisk}.`),
      node('p', 'Daily bars approximate fills. Ambiguous stop/target bars use the stop first; supplied action and execution constraints can invalidate a trade.'), metrics(data.metrics));
    const segments = [['Development through ' + day(data.splitDate), data.development],
      ['Out-of-sample after ' + day(data.splitDate), data.holdout],
      ...Object.entries(data.byBand), ...Object.entries(data.byStrategy),
      ...Object.entries(data.byRegime), ...Object.entries(data.walkForward)];
    target.append(table(['Segment', 'Trades', 'Win rate', 'Average R', 'Drawdown'],
      segments.map(([label, row]) => [label, units(row.trades), pct(row.winRate), num(row.averageR), pct(row.drawdown)]),
      ['text', 'min', 'min', 'min', 'min']));
    if (Object.keys(data.skipped).length) target.append(node('p', 'Skipped: ' +
      Object.entries(data.skipped).map(([reason, count]) => `${reason} (${count})`).join(' · ')));
    if (data.trades.length) target.append(table(['Symbol', 'Signal', 'Entry', 'Exit', 'Strategy', 'Net return', 'R', 'Exit rule'],
      data.trades.map(row => [row.symbol, day(row.signalDate), day(row.entryDate) + ' · ' + cash(row.entry),
        day(row.exitDate) + ' · ' + cash(row.exit), row.strategy, pct(row.return), num(row.r), row.reason]),
      ['text', 'text', 'text', 'text', 'text', 'min', 'min', 'text']));
  }
  async function runBacktest(event) {
    event.preventDefault();
    backtestRequest?.abort();
    const request = backtestRequest = new AbortController();
    const query = new URLSearchParams(new FormData(el('backtest')));
    for (const key of ['start', 'end']) {
      const raw = query.get(key).trim();
      if (!raw) continue;
      const iso = parseDisplayDate(raw);
      if (!iso) return status(el('backtest-status'), 'Enter dates in DD-MM-YYYY format.', true);
      query.set(key, iso);
    }
    el('backtest-results').replaceChildren();
    status(el('backtest-status'), 'Running the historical replay…');
    try {
      const data = await poll(endpoint + '/backtest?' + query, request.signal);
      if (backtestRequest !== request) return;
      status(el('backtest-status'), day(data.from) + ' to ' + day(data.to) + ' · ' + data.availableSessions +
        ' saved exchange sessions · ' + units(data.scanned) + ' symbols evaluated.');
      showBacktest(data);
    } catch (error) {
      if (error.name !== 'AbortError' && backtestRequest === request) status(el('backtest-status'), error.message, true);
    }
  }
  el('filter').addEventListener('submit', event => { event.preventDefault(); scan(); });
  if (el('table')) {
    const table = el('table');
    addTableFilters(table, ['text', 'text', 'min', 'min', 'min', 'min', 'text', 'min'], inputs => {
      columnFilters = inputs;
      clearTimeout(filterTimer);
      filterTimer = setTimeout(scan, 350);
    });
    const headings = table.tHead.rows[0].cells;
    for (const [index, cell] of Array.from(table.tHead.rows[1].cells).entries()) {
      cell.dataset.label = headings[index].textContent;
    }
  }
  el('backtest').addEventListener('submit', runBacktest);
  el('backtest').elements.scope.addEventListener('change', event => {
    const form = el('backtest').elements;
    const market = event.target.value === 'market';
    form.symbol.disabled = market;
    form.symbol.required = !market;
    form.start.placeholder = market ? 'Last 90 calendar days' : 'Last 12 months';
  });
  function open() {
    if (root.hidden) return;
    const symbol = stockSymbolFromHash('stock-show');
    if (symbol) {
      const filter = el('filter');
      filter.reset();
      filter.elements.q.value = symbol;
      scan();
    } else if (!loaded && !scanRequest) {
      scan();
    }
  }
  window.addEventListener('hashchange', open);
  open();
  renderPortfolio();
})();
