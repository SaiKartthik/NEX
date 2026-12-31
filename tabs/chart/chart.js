'use strict';
// Load the chart library and display saved NSE candles and technical indicators.

let chartInstance;
let candleSeries;
let volumeSeries;
let chartMarkers;
let chartLayers = [];
let chartValues = {};
let chartBreakouts = [];
let chartPeriod;
let chartIsIndex = false;
let chartReadoutIndex;
let chartCandles = [];
let chartRanges = {};
const defaultChartRange = '12';
const defaultChartTimeframe = 'day';
let selectedChartRange = defaultChartRange;
let chartSymbol;
let chartRequest = 0;
let chartLibrary;
const chartCanvas = document.getElementById('chart-canvas');
const chartStatus = document.getElementById('chart-status');
const chartOverlay = document.getElementById('chart-indicator');
const chartStudy = document.getElementById('chart-study');
const chartMap = document.getElementById('chart-map');
const chartMapStatus = document.getElementById('chart-map-status');
const chartReadout = document.getElementById('chart-readout');
const chartRangeBar = document.getElementById('chart-ranges');
const chartRangeReturn = document.getElementById('chart-range-return');
const chartRangeButtons = [...chartRangeBar.querySelectorAll('[data-chart-range]')];
const chartPanel = document.getElementById('price-chart-panel');
const fullscreenButton = document.getElementById('chart-fullscreen-toggle');
const fullscreenDialog = document.getElementById('chart-fullscreen-dialog');

function updateChartFullscreenButton() {
  const open = document.fullscreenElement === chartPanel || fullscreenDialog.open;
  fullscreenButton.textContent = open ? 'Exit fullscreen' : 'Fullscreen';
  fullscreenButton.setAttribute('aria-pressed', String(open));
}

fullscreenButton.addEventListener('click', async () => {
  if (document.fullscreenElement === chartPanel) {
    await document.exitFullscreen();
  } else if (fullscreenDialog.open) {
    fullscreenDialog.close();
  } else {
    if (chartPanel.requestFullscreen) {
      try {
        await chartPanel.requestFullscreen();
        return;
      } catch {
        // Browsers that deny native fullscreen can still open a viewport-sized dialog.
      }
    }
    fullscreenDialog.showModal();
    fullscreenDialog.append(chartPanel);
    updateChartFullscreenButton();
    fullscreenButton.focus({preventScroll: true});
  }
});

document.addEventListener('fullscreenchange', updateChartFullscreenButton);
fullscreenDialog.addEventListener('close', () => {
  fullscreenDialog.before(chartPanel);
  updateChartFullscreenButton();
  fullscreenButton.focus({preventScroll: true});
});

function loadChartLibrary() {
  if (window.LightweightCharts) return Promise.resolve();
  if (!chartLibrary) {
    const script = document.createElement('script');
    script.src = '/lightweight-charts.js';
    chartLibrary = new Promise((resolve, reject) => {
      script.onload = resolve;
      script.onerror = () => {
        chartLibrary = undefined;
        script.remove();
        reject(new Error('The chart could not start. Try loading it again.'));
      };
    });
    document.head.append(script);
  }
  return chartLibrary;
}

function chartColor(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function chartThemeOptions() {
  const background = chartColor('--surface');
  const text = chartColor('--text-primary');
  const grid = chartColor('--border');
  const gridLines = chartColor('--chart-grid') || grid;
  return {
    layout: {background: {type: 'solid', color: background}, textColor: text,
      fontFamily: chartColor('--site-font'), attributionLogo: true},
    grid: {vertLines: {color: gridLines}, horzLines: {color: gridLines}},
    rightPriceScale: {borderColor: grid},
    timeScale: {borderColor: grid, rightOffset: 4}
  };
}

window.addEventListener('nex-theme-change', () => {
  if (!chartInstance) return;
  const range = chartInstance.timeScale().getVisibleLogicalRange();
  chartInstance.applyOptions(chartThemeOptions());
  candleSeries.applyOptions(candleColors());
  updateVolume();
  drawStudies();
  if (range) chartInstance.timeScale().setVisibleLogicalRange(range);
});

function candleColors() {
  const up = chartColor('--bullish');
  const down = chartColor('--bearish');
  return {upColor: up, downColor: down, borderUpColor: up, borderDownColor: down,
    wickUpColor: up, wickDownColor: down};
}

function updateVolume() {
  const up = chartColor('--volume-up');
  const down = chartColor('--volume-down');
  volumeSeries.setData(chartCandles.map(row => ({
    time: row.time, value: row.volume, color: row.close >= row.open ? up : down
  })));
}

async function loadChart(symbol, timeframe = defaultChartTimeframe) {
  chartSymbol = symbol;
  const requestId = ++chartRequest;
  chartStatus.textContent = `Loading NSE candles for ${symbol}…`;
  chartCanvas.hidden = chartMapStatus.hidden = chartReadout.hidden = chartRangeBar.hidden = true;
  try {
    const query = new URLSearchParams({symbol, timeframe});
    const [response] = await Promise.all([fetch('/api/chart?' + query), loadChartLibrary(),
      document.fonts?.load('400 12px Geist').catch(() => [])]);
    const data = await response.json();
    if (requestId !== chartRequest) return;
    if (!response.ok) throw Error(data.error || 'Chart data unavailable.');
    chartCanvas.hidden = false;
    if (!chartInstance) {
      const theme = chartThemeOptions();
      chartInstance = LightweightCharts.createChart(chartCanvas, {
        autoSize: true,
        // The wheel zooms at the pointer. Drag the plot to pan across sessions.
        handleScroll: {mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false},
        handleScale: {
          mouseWheel: true,
          pinch: true,
          axisPressedMouseMove: {time: true, price: true},
          axisDoubleClickReset: {time: true, price: true}
        },
        ...theme,
        timeScale: {...theme.timeScale, minBarSpacing: 0.1}
      });
      candleSeries = chartInstance.addSeries(LightweightCharts.CandlestickSeries, candleColors());
      volumeSeries = chartInstance.addSeries(LightweightCharts.HistogramSeries, {priceScaleId: ''});
      volumeSeries.priceScale().applyOptions({scaleMargins: {top: 0.8, bottom: 0}});
      chartMarkers = LightweightCharts.createSeriesMarkers(candleSeries, []);
      chartInstance.subscribeCrosshairMove(event => {
        const i = event.logical;
        readChartBar(Number.isInteger(i) && chartCandles[i] ? i : chartCandles.length - 1);
      });
    }
    chartCandles = data.candles;
    chartRanges = data.ranges || {};
    chartPeriod = timeframe;
    chartIsIndex = Boolean(data.isIndex);
    chartBreakouts = data.breakouts || [];
    chartValues = data.studies || {};
    // Moving averages arrive as dated points for compatibility with earlier NEX clients.
    for (const [key, points] of Object.entries(data.indicators || {})) {
      const byDate = new Map(points.map(point => [point.time, point.value]));
      chartValues[key] = chartCandles.map(row => byDate.get(row.time));
    }
    chartMarkers.setMarkers([]);
    candleSeries.setData(chartCandles);
    updateVolume();
    drawStudies();
    if (data.candles.length) resetChartView(selectedChartRange);
    chartStatus.textContent = data.candles.length
      ? `${data.label || symbol} · ${data.candles.length} ${timeframe} candles · ${timeframe === 'day' ? 'Latest session' : 'Latest provisional bar starts'} ${formatDateText(data.candles.at(-1).time)} · ${data.source || 'NSE end-of-day data'}${data.stale ? ' · Showing saved data because refresh failed' : ''}`
      : 'No saved price history for this symbol yet. Check the spelling or try again after the background history check.';
  } catch (error) {
    if (requestId !== chartRequest) return;
    chartStatus.textContent = error.message;
    chartCanvas.hidden = true;
    // Do not leave another stock's signals under a failed request.
    if (chartInstance && chartMarkers) {
      chartCandles = [];
      chartBreakouts = [];
      chartValues = {};
      drawStudies();
      candleSeries.setData([]);
      volumeSeries.setData([]);
    }
  }
}

// Descriptors drive the lines and the crosshair legend, including their warm-up periods.
const chartStudies = {
  bollinger: [['bbHigh', 'BB upper', '--ema-20', 20], ['SMA20', 'Basis', '--ema-50', 20], ['bbLow', 'BB lower', '--ema-20', 20]],
  donchian: [['dcHigh', 'Channel high', '--ema-20', 20], ['dcMid', 'Midpoint', '--ema-50', 20], ['dcLow', 'Channel low', '--ema-20', 20]],
  supertrend: [['supertrend', 'Supertrend', '--ema-20', 10]],
  rsi: [['rsi', 'RSI', '--ema-20', 15]],
  macd: [['histogram', 'Histogram', '--text-muted', 34], ['macd', 'MACD', '--ema-20', 26], ['signal', 'Signal', '--ema-50', 34]],
  adx: [['adx', 'ADX', '--ema-20', 28], ['plusDI', '+DI', '--bullish', 15], ['minusDI', '−DI', '--bearish', 15]],
  atr: [['atr', 'ATR', '--ema-20', 14]],
  nex: [['nexHigh', 'Prior high', '--up-text', 21], ['nexLow', 'Prior low', '--down-text', 21]]
};

function addChartLayer([key, name, token, required], pane, dashed = false) {
  const histogram = key === 'histogram';
  const color = chartColor(token);
  const values = chartValues[key] || [];
  const layer = {key, name, color, required, dashed, pane};
  chartLayers.push(layer);
  if (!values.some(Number.isFinite)) return;
  const series = chartInstance.addSeries(histogram ? LightweightCharts.HistogramSeries : LightweightCharts.LineSeries, {
    color, lineWidth: dashed ? 1 : 2, lineStyle: dashed ? LightweightCharts.LineStyle.Dashed : LightweightCharts.LineStyle.Solid,
    priceLineVisible: false, lastValueVisible: false, crosshairMarkerRadius: 3
  }, pane);
  layer.series = series;
  const up = chartColor('--bullish'), down = chartColor('--bearish');
  const positive = chartColor('--volume-up'), negative = chartColor('--volume-down');
  const data = [];
  values.forEach((value, i) => {
    if (!Number.isFinite(value)) return;
    const point = {time: chartCandles[i].time, value};
    if (histogram) point.color = value >= 0 ? positive : negative;
    if (key === 'supertrend') point.color = chartValues.rising[i] ? up : down;
    data.push(point);
  });
  series.setData(data);
  if (key === 'rsi') {
    // Include both thresholds even when recent RSI is confined to a narrow range.
    series.applyOptions({autoscaleInfoProvider: () => ({priceRange: {minValue: 0, maxValue: 100}})});
    for (const price of [30, 70]) {
      series.createPriceLine({price, color: chartColor('--text-muted'), lineWidth: 1,
        lineStyle: LightweightCharts.LineStyle.Dashed, axisLabelVisible: true});
    }
  }
}

function drawStudies() {
  if (!chartInstance) return;
  for (const layer of chartLayers) {
    if (layer.series) chartInstance.removeSeries(layer.series);
  }
  chartLayers = [];
  chartReadoutIndex = undefined;
  const mapOn = chartMap.getAttribute('aria-pressed') === 'true';
  const count = chartCandles.length;
  chartMapStatus.hidden = !mapOn || !count || chartCanvas.hidden;
  chartReadout.hidden = !count || chartCanvas.hidden;
  chartMarkers.setMarkers([]);
  chartCanvas.classList.remove('with-study');
  if (!count) return;

  const selection = chartOverlay.value;
  if (selection) {
    const tokens = {EMA20: '--ema-20', EMA50: '--ema-50', EMA200: '--ema-200'};
    const lines = chartStudies[selection] || [[selection, selection, tokens[selection] || '--ai-accent', Number(selection.slice(3))]];
    lines.forEach(line => addChartLayer(line, 0));
  }
  if (mapOn) {
    chartStudies.nex.forEach(line => addChartLayer(line, 0, true));
    chartMarkers.setMarkers(chartBreakouts.map(({index, direction}) => {
      const up = direction === 'up';
      return {time: chartCandles[index].time, position: up ? 'belowBar' : 'aboveBar', size: 1.6,
        shape: up ? 'arrowUp' : 'arrowDown', color: chartColor(up ? '--up-text' : '--down-text')};
    }));
    const last = chartBreakouts.at(-1);
    const confirmed = count - (chartPeriod === 'day' ? 0 : 1);
    let summary = 'No qualifying moves';
    if (confirmed < 50) summary = 'Arrows need 50 completed bars';
    else if (last) {
      const direction = last.direction === 'up' ? '↑ breakout' : '↓ breakdown';
      summary = `Last ${direction} · ${formatDateText(chartCandles[last.index].time)}`;
    }
    chartMapStatus.textContent = 'NEX · ' + summary;
  }
  for (const line of chartStudies[chartStudy.value] || []) addChartLayer(line, 1);
  const lower = chartInstance.panes()[1];
  if (lower) {
    chartCanvas.classList.add('with-study');
    // Absolute heights drift when the library recreates a pane during a resize.
    chartInstance.panes()[0].setStretchFactor(720);
    lower.setStretchFactor(280);
  }
  readChartBar(count - 1);
}

const chartNumber = new Intl.NumberFormat('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const chartVolume = new Intl.NumberFormat('en-IN');
function readChartBar(index) {
  const bar = chartCandles[index];
  if (!bar || chartReadoutIndex === index) return;
  chartReadoutIndex = index;
  const rows = [document.createElement('div'), document.createElement('div'), document.createElement('div')];
  function field(row, label, value, color, dashed) {
    const item = document.createElement('span');
    if (color) {
      item.className = dashed ? 'study-key dashed' : 'study-key';
      item.style.setProperty('--key', color);
    }
    const caption = document.createElement('b');
    caption.textContent = label;
    item.append(caption, ' ' + value);
    rows[row].append(item);
  }
  field(0, chartPeriod === 'day' ? 'Session' : 'From', formatDateText(bar.time));
  for (const key of ['open', 'high', 'low', 'close']) field(0, key[0].toUpperCase(), chartNumber.format(bar[key]));
  field(0, chartIsIndex ? 'Index traded qty' : 'Vol', chartVolume.format(bar.volume));
  for (const {key, name, required, pane, color, dashed} of chartLayers) {
    const value = chartValues[key]?.[index];
    let label = name, swatch = color;
    if (key === 'supertrend' && Number.isFinite(value)) {
      const rising = chartValues.rising[index];
      label += rising ? ' ↑' : ' ↓';
      swatch = chartColor(rising ? '--bullish' : '--bearish');
    }
    const missing = chartCandles.length < required ? `needs ${required} bars` : '—';
    field(1 + pane, label, Number.isFinite(value) ? chartNumber.format(value) : missing, swatch, dashed);
  }
  if (chartMap.getAttribute('aria-pressed') === 'true') {
    const ratio = chartValues.relativeVolume?.[index];
    field(1, 'Relative vol', Number.isFinite(ratio) ? chartNumber.format(ratio) + '×' : '—');
    const fast = chartValues.EMA20?.[index], slow = chartValues.EMA50?.[index];
    const relation = fast > slow ? '>' : fast < slow ? '<' : '=';
    field(1, 'EMA', Number.isFinite(slow) ? `20 ${relation} 50` : '—');
    const event = chartBreakouts.find(move => move.index === index);
    const provisional = chartPeriod !== 'day' && index === chartCandles.length - 1;
    const marker = event ? (event.direction === 'up' ? '↑ Breakout' : '↓ Breakdown') : '—';
    field(1, 'NEX', provisional ? 'Provisional' : marker);
  }
  chartReadout.replaceChildren(...rows.filter(row => row.childElementCount));
}

function changeChartStudies() {
  if (!chartInstance) return;
  const range = chartInstance.timeScale().getVisibleLogicalRange();
  drawStudies();
  if (range) chartInstance.timeScale().setVisibleLogicalRange(range);
}
chartOverlay.addEventListener('change', changeChartStudies);
chartStudy.addEventListener('change', changeChartStudies);
chartMap.addEventListener('click', () => {
  chartMap.setAttribute('aria-pressed', String(chartMap.getAttribute('aria-pressed') !== 'true'));
  changeChartStudies();
});

function openChart(symbol) {
  if (!symbol) return;
  selectedChartRange = defaultChartRange;
  document.getElementById('chart-symbol').value = symbol;
  loadChart(symbol);
}

document.getElementById('chart-form').addEventListener('submit', event => {
  event.preventDefault();
  openChart(document.getElementById('chart-symbol').value.trim().toUpperCase());
});
function showChartRange(key) {
  const range = chartRanges[key] ? key : 'max';
  const summary = chartRanges[range];
  chartRangeBar.hidden = !summary;
  for (const button of chartRangeButtons) {
    const value = button.dataset.chartRange;
    button.disabled = !chartRanges[value];
    button.title = button.disabled ? 'Saved history does not cover this period' : '';
    button.setAttribute('aria-pressed', String(Boolean(summary) && value === range));
  }
  selectedChartRange = range;
  const timeScale = chartInstance.timeScale();
  if (!summary || range === 'max') {
    timeScale.fitContent();
  } else {
    // The one-session return uses the previous close, while the plot starts at today's candle.
    const startDate = range === 'day' ? summary.to : summary.from;
    const start = chartCandles.findLastIndex(bar => bar.time <= startDate);
    timeScale.setVisibleLogicalRange({from: Math.max(0, start) - 0.5, to: chartCandles.length});
  }
  if (!summary) return;
  const amount = document.createElement('strong');
  const percentage = new Intl.NumberFormat('en-IN', {style: 'percent', maximumFractionDigits: 2, signDisplay: 'exceptZero'});
  amount.textContent = percentage.format(summary.change / 100);
  if (summary.change) amount.className = summary.change > 0 ? 'positive' : 'negative';
  const dates = `${formatDateText(summary.from)} to ${formatDateText(summary.to)}`;
  chartRangeReturn.replaceChildren(amount, dates);
  chartRangeReturn.title = 'Unadjusted price change between saved closing prices';
}

function resetChartView(range = selectedChartRange) {
  if (!chartInstance) return;
  candleSeries.priceScale().applyOptions({autoScale: true});
  chartLayers.find(layer => layer.pane === 1 && layer.series)?.series.priceScale().applyOptions({autoScale: true});
  showChartRange(range);
}

document.getElementById('chart-reset').addEventListener('click', () => resetChartView());
for (const button of chartRangeButtons) {
  button.addEventListener('click', () => {
    const range = button.dataset.chartRange;
    const timeframe = range === 'max' ? 'month' : ['36', '60'].includes(range) ? 'week' : defaultChartTimeframe;
    if (timeframe === chartPeriod) {
      showChartRange(range);
    } else {
      selectedChartRange = range;
      loadChart(chartSymbol, timeframe);
    }
  });
}
for (const button of document.querySelectorAll('[data-chart-index]')) {
  button.addEventListener('click', () => openChart(button.dataset.chartIndex));
}
window.addEventListener('hashchange', () => {
  if (location.hash === '#chart') {
    if (chartPeriod === defaultChartTimeframe && !chartCanvas.hidden) {
      resetChartView(defaultChartRange);
    } else {
      openChart(chartSymbol);
    }
    return;
  }
  const match = location.hash.match(/^#chart\/([A-Za-z0-9&.%-]+)$/);
  if (!match) return;
  try {
    openChart(decodeURIComponent(match[1]));
  } catch (_) { chartStatus.textContent = 'Invalid stock symbol.'; }
});
if (location.hash.startsWith('#chart/')) window.dispatchEvent(new Event('hashchange'));
