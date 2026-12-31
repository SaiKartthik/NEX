'use strict';
// Render cached institutional flows when their Market Overview view is visible.
(() => {
  const el = id => document.getElementById('market-' + id);
  const panel = el('flows-panel');
  const marketDeck = el('deck');
  const visible = () => !panel.hidden && !marketDeck.hidden && !document.hidden;
  const num = value => Number.isFinite(value) ? value.toFixed(2) : 'Unavailable';

  function status(message, warning = false) {
    const target = el('flow-status');
    target.textContent = message;
    target.classList.toggle('error', warning);
  }

  function grid(entries) {
    const list = document.createElement('dl');
    list.className = 'market-flow-grid';
    for (const [label, value] of entries) {
      const card = document.createElement('div');
      const term = document.createElement('dt');
      const definition = document.createElement('dd');
      term.textContent = label;
      definition.textContent = value;
      card.append(term, definition);
      list.append(card);
    }
    return list;
  }

  const flowHost = el('flow-chart');
  const flowReading = el('flow-reading');
  const flowAverage = el('flow-average');
  const flowAmount = new Intl.NumberFormat('en-IN', {maximumFractionDigits: 2, signDisplay: 'exceptZero'});
  const flowGroups = [
    {key: 'fii', name: 'FII / FPI', color: '--ema-20'},
    {key: 'dii', name: 'DII', color: '--ema-50'}
  ];
  let flowData, flowChart, flowPending = false;
  let flowRefreshFailed = false;
  let flowSeries = [];
  let flowAverageSeries;
  let plottedFlows = new Map();

  function showFlowReading(date) {
    const row = plottedFlows.get(date) || Array.from(plottedFlows.values()).at(-1);
    if (!row) return;
    const source = row.source === 'nse' ? 'NSE' : 'NSE, compiled by ChartMine';
    const figures = flowGroups.map(({key, name}) =>
      `${name} ${flowAmount.format(row[key])} cr net (session buy ${num(row[key + '_buy'])}, sell ${num(row[key + '_sell'])})`);
    if (flowAverageSeries) figures.push(`FII/DII average ${flowAmount.format(row.average)} cr`);
    flowReading.textContent = [formatDateText(row.date), ...figures, source].join(' · ');
  }

  function applyFlowTheme() {
    if (!flowChart) return;
    flowChart.applyOptions(chartThemeOptions());
    flowGroups.forEach(({color}, index) => flowSeries[index].applyOptions({color: chartColor(color)}));
    flowAverageSeries?.applyOptions({color: chartColor('--text-muted')});
  }

  function drawFlowAverage() {
    if (!flowChart) return;
    if (flowAverage?.checked && el('flow-view').value === 'cumulative' && plottedFlows.size) {
      flowAverageSeries ??= flowChart.addSeries(LightweightCharts.LineSeries, {
        title: 'FII/DII avg',
        color: chartColor('--text-muted'),
        lineWidth: 2,
        lineStyle: LightweightCharts.LineStyle.Dashed,
        priceLineVisible: false,
        lastValueVisible: false
      });
      flowAverageSeries.setData(Array.from(plottedFlows.values(), row => ({time: row.date, value: row.average})));
    } else if (flowAverageSeries) {
      flowChart.removeSeries(flowAverageSeries);
      flowAverageSeries = undefined;
    }
  }

  async function drawFlows() {
    const cumulative = el('flow-view').value === 'cumulative';
    if (flowAverage) el('flow-average-option').hidden = !cumulative;
    if (!flowData?.rows.length || !visible()) return;
    const {rows, asOf} = flowData;
    const latest = rows.at(-1);
    const days = Number(el('flow-period').value);
    const cutoff = new Date(asOf + 'T00:00:00Z');
    cutoff.setUTCDate(cutoff.getUTCDate() - days + 1);
    const start = cutoff.toISOString().slice(0, 10);
    const selected = days ? rows.filter(row => row.date >= start) : rows;
    const cards = flowGroups.flatMap(({key, name}) => [
      [name + ' net · latest', flowAmount.format(latest[key + '_net']) + ' cr'],
      [name + ' net · selected period', flowAmount.format(selected.reduce((total, row) => total + row[key + '_net'], 0)) + ' cr']
    ]);
    el('flow-summary').replaceChildren(grid(cards));
    try {
      await loadChartLibrary();
      if (!visible()) return;
      flowHost.hidden = false;
      flowReading.hidden = false;
      if (!flowChart) {
        flowChart = LightweightCharts.createChart(flowHost, {
          ...chartThemeOptions(), autoSize: true,
          handleScroll: {mouseWheel: false, vertTouchDrag: false},
          handleScale: {mouseWheel: false}
        });
        flowSeries = flowGroups.map(({name, color}) => flowChart.addSeries(LightweightCharts.LineSeries, {
          title: name, color: chartColor(color), lineWidth: 2, priceLineVisible: false,
          lastValueVisible: false, pointMarkersVisible: true, pointMarkersRadius: 2
        }));
        flowSeries[0].createPriceLine({price: 0, color: chartColor('--text-muted'), lineWidth: 1,
          axisLabelVisible: false});
        flowChart.subscribeCrosshairMove(event => showFlowReading(event.time));
      }
      const totals = {fii: 0, dii: 0};
      plottedFlows = new Map(selected.map(row => {
        const point = {...row};
        for (const {key} of flowGroups) {
          totals[key] += row[key + '_net'];
          point[key] = cumulative ? totals[key] : row[key + '_net'];
        }
        point.average = (point.fii + point.dii) / 2;
        return [row.date, point];
      }));
      flowGroups.forEach(({key}, index) => {
        flowSeries[index].setData(Array.from(plottedFlows.values(), row => ({time: row.date, value: row[key]})));
      });
      drawFlowAverage();
      flowChart.timeScale().fitContent();
      showFlowReading(asOf);
      const awaiting = flowData.tradingDay && asOf < flowData.today ? ' · Today’s report is not yet saved' : '';
      const checked = flowData.updates.nse ? ' · NSE checked ' + formatDateText(flowData.updates.nse) : '';
      const saved = flowRefreshFailed ? ' · Refresh unavailable. Showing the last loaded data.' : '';
      status(`Through ${formatDateText(asOf)} · ${selected.length} recorded sessions · ₹ crore · Provisional${awaiting}${checked}${saved}`, flowRefreshFailed);
    } catch {
      status('The flows chart could not load. Select Refresh data to retry.', true);
    }
  }

  async function loadFlows() {
    if (!visible() || flowPending || !flowHost) return;
    flowPending = true;
    if (!flowData) status('Checking for saved institutional flows…');
    try {
      const response = await fetch('/api/market-flows', {signal: AbortSignal.timeout(15000)});
      if (!response.ok || !response.headers.get('content-type')?.includes('application/json')) throw Error();
      const next = await response.json();
      if (!Array.isArray(next.rows)) throw Error();
      if (!visible()) return;
      if (!next.rows.length && flowData?.rows.length) throw Error();
      const changed = !flowData || JSON.stringify(next) !== JSON.stringify(flowData);
      flowRefreshFailed = false;
      flowData = next;
      if (!next.rows.length) {
        status('No institutional sessions saved yet. NEX checks its data sources in the background.');
      } else if (changed || !flowChart || el('flow-status').classList.contains('error')) {
        await drawFlows();
      }
    } catch {
      flowRefreshFailed = true;
      status(flowData?.rows.length
        ? 'Could not refresh institutional flows. Showing the last loaded data.'
        : 'Institutional flows are temporarily unavailable. Select Refresh data to retry.', true);
    } finally {
      flowPending = false;
    }
  }
  el('flow-period')?.addEventListener('change', drawFlows);
  el('flow-view')?.addEventListener('change', drawFlows);
  flowAverage?.addEventListener('change', () => {
    drawFlowAverage();
    showFlowReading(flowData?.asOf);
  });
  window.addEventListener('nex-theme-change', applyFlowTheme);
  document.querySelector('[data-view="flows"]').addEventListener('click', loadFlows);
  document.getElementById('refresh').addEventListener('click', loadFlows);
  window.addEventListener('hashchange', loadFlows);
  document.addEventListener('visibilitychange', loadFlows);
  setInterval(loadFlows, 30000);
})();
