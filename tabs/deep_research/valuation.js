// Historical price and P/E observations are independent of today's valuation bands.
const valuationHistory = (() => {
  const get = id => document.getElementById('deep-' + id);
  const content = get('curve-content'), status = get('curve-status');
  const compare = get('compare'), period = get('curve-period');
  const ink = 'var(--link)', accent = 'var(--up-text)';
  const price = v => '₹' + v.toLocaleString('en-IN', {maximumFractionDigits:2});
  const pe = v => v == null ? '—' : v.toFixed(2) + '×';
  const pct = v => (v > 0 ? '+' : '') + v.toFixed(2) + '%';
  let symbol, series, request, selectedPeer, selectedDate, redraw;
  function element(tag, text, cls) {
    const item = document.createElement(tag);
    if (text) item.textContent = text;
    if (cls) item.className = cls;
    return item;
  }
  function vector(parent, tag, attributes, text) {
    const item = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [key,value] of Object.entries(attributes)) item.setAttribute(key, value);
    if (text) item.textContent = text;
    parent.append(item);
    return item;
  }

  function plot(figure, count, lines, day, priceLabel, select) {
    const svg = vector(figure, 'svg', {role:'img', 'aria-label':'Price and P/E by trading session'});
    const width = Math.max(180, svg.clientWidth);
    const left = 62, right = width - 54, top = 26, bottom = 226;
    const x = index => left + (right - left) * index / (count - 1);

    for (const fraction of [0, .25, .5, .75, 1]) {
      const y = bottom - (bottom - top) * fraction;
      vector(svg, 'line', {x1:left, x2:right, y1:y, y2:y, stroke:'var(--chart-grid)'});
    }
    const tickCount = Math.min(count, width >= 440 ? 5 : 2);
    for (let tick = 0; tick < tickCount; tick++) {
      const fraction = tick / (tickCount - 1);
      const index = Math.round(fraction * (count - 1));
      vector(svg, 'text', {x:x(index), y:249,
        'text-anchor':fraction === 0 ? 'start' : fraction === 1 ? 'end' : 'middle'}, day(index));
    }

    const cursor = vector(svg, 'line', {y1:top, y2:bottom, stroke:'var(--text-muted)',
      'stroke-dasharray':'2 4'});
    const scales = ['price', 'pe'].map((metric, side) => {
      const values = lines.filter(line => line.metric === metric).flatMap(line => line.values)
        .filter(Number.isFinite);
      const min = Math.min(...values), max = Math.max(...values);
      const y = value => bottom - (bottom - top) * (min === max ? .5 : (value - min) / (max - min));
      const labelX = side ? right + 6 : left - 6;
      const anchor = side ? 'start' : 'end';
      const color = side ? accent : ink;
      vector(svg, 'text', {x:labelX, y:12, 'text-anchor':anchor, class:`curve-axis-${metric}`},
        side ? 'P/E' : priceLabel);
      if (values.length) {
        const format = side ? pe : priceLabel === 'Price %' ? pct : price;
        for (const fraction of min === max ? [.5] : [0,.25,.5,.75,1]) {
          const value = min + (max - min) * fraction;
          vector(svg, 'text', {x:labelX, y:y(value)+4, 'text-anchor':anchor}, format(value));
        }
      }
      return {y, color};
    });
    const markers = lines.map(({metric, values, peer}) => {
      const {y, color} = scales[metric === 'pe' ? 1 : 0];
      let path = '', move = true;
      values.forEach((value, index) => {
        if (!Number.isFinite(value)) {
          move = true;
          return;
        }
        path += (move ? 'M' : 'L') + x(index).toFixed(2) + ',' + y(value).toFixed(2);
        move = false;
      });
      vector(svg, 'path', {d:path, fill:'none', stroke:color, 'stroke-width':2,
        'stroke-dasharray':peer ? '6 4' : 'none', 'stroke-linejoin':'round'});
      return {dot:vector(svg, 'circle', {r:4, fill:color, stroke:'var(--surface)'}), values, y};
    });
    svg.onpointermove = event => {
      const fraction = (event.clientX - svg.getBoundingClientRect().left - left) / (right - left);
      select(Math.max(0, Math.min(count - 1, Math.round(fraction * (count - 1)))));
    };
    return index => {
      cursor.setAttribute('x1', x(index));
      cursor.setAttribute('x2', x(index));
      for (const {dot, values, y} of markers) {
        const value = values[index];
        dot.style.display = Number.isFinite(value) ? '' : 'none';
        if (!Number.isFinite(value)) continue;
        dot.setAttribute('cx', x(index));
        dot.setAttribute('cy', y(value));
      }
    };
  }

  function draw() {
    content.replaceChildren();
    const all = series[symbol];
    if (!all?.length) {
      status.textContent = 'Screener price and P/E history unavailable. Refresh stock data to retry.';
      return;
    }
    const end = new Date(all.at(-1)[0]);
    const start = new Date(end);
    start.setUTCMonth(start.getUTCMonth() - Number(period.value), 1);
    const lastDay = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth()+1, 0));
    start.setUTCDate(Math.min(end.getUTCDate(), lastDay.getUTCDate()));
    const cutoff = start.toISOString().slice(0,10);
    const rows = all.filter(row => row[0] >= cutoff);
    const missing = Object.keys(series).filter(name => !series[name]);
    status.textContent = 'Screener · ' + formatDateText(rows[0][0]) + ' – ' + formatDateText(rows.at(-1)[0]) +
      ' · ' + rows.filter(row => row[2] != null).length + ' paired observations' +
      (missing.length ? ' · Unavailable: ' + missing.join(', ') : '');
    if (rows.length < 2) return;

    const names = Object.keys(series).filter(key => key !== symbol && series[key]?.length);
    if (selectedPeer && !names.includes(selectedPeer)) selectedPeer = names[0];
    if (names.length) {
      const label = element('label', 'Compare with');
      const picker = element('select');
      picker.add(new Option('Selected stock only', ''));
      names.forEach(key => picker.add(new Option(key,key)));
      picker.value = selectedPeer || '';
      label.append(picker);
      content.append(label);
      picker.onchange = () => {
        selectedPeer = picker.value;
        draw();
        content.querySelector('select').focus({preventScroll:true});
      };
    } else if (compare.hidden) {
      content.append(element('p','No comparable peer history available.'));
    }

    const peer = selectedPeer;
    let sample = rows;
    if (peer) {
      const byDay = new Map(series[peer].map(row => [row[0], row]));
      sample = rows.filter(row => byDay.has(row[0]))
        .map(row => [...row, ...byDay.get(row[0]).slice(1)]);
      if (sample.length < 2) {
        content.append(element('p', 'Fewer than two shared trading sessions in this period.'));
        return;
      }
    }

    const day = index => formatDateText(sample[index][0]);
    const lastIndex = sample.length - 1;
    const changes = values => values.map(value => (value / values[0] - 1) * 100);
    const lines = [];
    function addCompany(name, column, isPeer) {
      const prices = sample.map(row => row[column]);
      const ratios = sample.map(row => row[column + 1]);
      const priceMoves = changes(prices);
      const peMove = ratios[0] && ratios[lastIndex]
        ? pct((ratios[lastIndex] / ratios[0] - 1) * 100) : 'unavailable';
      content.append(element('p', name + ' · Price ' + pct(priceMoves[lastIndex]) + ' · P/E ' + peMove));
      lines.push({metric:'price', values:peer ? priceMoves : prices, peer:isPeer},
        {metric:'pe', values:ratios, peer:isPeer});
    }
    addCompany(symbol, 1, false);
    if (peer) addCompany(peer, 3, true);

    const readout = element('output');
    const slider = element('input');
    slider.type = 'range';
    slider.min = 0;
    slider.max = lastIndex;
    slider.setAttribute('aria-label', 'Trading session');
    const figure = element('figure', null, 'deep-curve-chart');
    const legend = element('figcaption');
    const priceLabel = peer ? 'Price %' : 'Price ₹';
    legend.append(element('span', peer ? 'Price change %' : 'Share price ₹', 'curve-axis-price'),
      element('span', 'P/E ×', 'curve-axis-pe'));
    if (peer) legend.append(element('span', symbol + ' solid · ' + peer + ' dashed · Shared sessions'));
    figure.append(legend);
    content.append(readout, slider, figure);

    function select(index) {
      slider.value = index;
      const row = sample[index];
      selectedDate = row[0];
      slider.setAttribute('aria-valuetext', day(index));
      readout.textContent = day(index) + ' · ' + symbol + ' ' + price(row[1]) + ' / ' + pe(row[2]) +
        (peer ? ' · ' + peer + ' ' + price(row[3]) + ' / ' + pe(row[4]) : '');
      updateCursor(index);
    }
    const updateCursor = plot(figure, sample.length, lines, day, priceLabel, select);
    slider.oninput = () => select(slider.valueAsNumber);
    const index = sample.findIndex(row => row[0] === selectedDate);
    select(index < 0 ? lastIndex : index);
  }

  async function load(peers) {
    request?.abort();
    const current = request = new AbortController();
    const timeout = setTimeout(() => current.abort(), 45000);
    compare.disabled = true;
    compare.textContent = peers ? 'Loading peers…' : 'Compare peers';
    try {
      const params = new URLSearchParams({symbol,peers:peers?'1':'0'});
      const response = await fetch('/api/deep-research/valuation-history?' + params,{signal:current.signal});
      if (!response.ok) throw Error();
      const data = await response.json();
      if (current !== request || data.symbol !== symbol) return;
      series = data.series;
      if (peers) selectedPeer = Object.keys(series).find(key => key !== symbol && series[key]?.length);
      compare.hidden = peers || !series[symbol];
      draw();
    } catch {
      if (request === current) status.textContent = 'History unavailable. Refresh stock data to retry.';
    } finally {
      clearTimeout(timeout);
      if (current === request) {
        compare.disabled = false;
        compare.textContent = 'Compare peers';
      }
    }
  }
  if (content) {
    compare.onclick = () => load(true);
    period.onchange = () => { if (series) draw(); };
    let width;
    new ResizeObserver(([entry]) => {
      const next = Math.round(entry.contentRect.width);
      if (!next || next === width) return;
      width = next;
      clearTimeout(redraw);
      redraw = setTimeout(() => { if (series) draw(); }, 150);
    }).observe(content);
  }
  return selected => {
    request?.abort();
    request = series = selectedPeer = selectedDate = null;
    symbol = selected;
    content.replaceChildren();
    compare.hidden = false;
    status.textContent = 'Loading price and P/E history…';
    if (symbol) load(false);
  };
})();
