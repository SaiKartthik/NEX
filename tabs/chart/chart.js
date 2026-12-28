'use strict';
// Load the chart library and display saved NSE candles and technical indicators.

let chartInstance;
let candleSeries;
let volumeSeries;
let averageSeries;
let chartIndicators = {};
let chartRequest = 0;
let chartLibrary;
const chartCanvas = document.getElementById('chart-canvas');
const chartStatus = document.getElementById('chart-status');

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
  return {
    layout: {background: {type: 'solid', color: background}, textColor: text, attributionLogo: true},
    grid: {vertLines: {color: grid}, horzLines: {color: grid}},
    rightPriceScale: {borderColor: grid},
    timeScale: {borderColor: grid}
  };
}

window.addEventListener('nex-theme-change', () => {
  if (chartInstance) chartInstance.applyOptions(chartThemeOptions());
});

async function loadChart(symbol) {
  const requestId = ++chartRequest;
  const timeframe = document.getElementById('chart-timeframe').value;
  chartStatus.textContent = 'Loading locally saved NSE daily reports…';
  try {
    const query = new URLSearchParams({symbol, timeframe});
    const [response] = await Promise.all([fetch('/api/chart?' + query), loadChartLibrary()]);
    const data = await response.json();
    if (requestId !== chartRequest) return;
    if (!response.ok) throw Error(data.error || 'Chart data unavailable.');
    if (!chartInstance) {
      chartInstance = LightweightCharts.createChart(chartCanvas, {
        autoSize: true,
        // Let the page handle wheel scrolling and keep the chart zoom fixed between loads.
        handleScroll: {mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false},
        handleScale: false,
        ...chartThemeOptions()
      });
      const up = chartColor('--bullish');
      const down = chartColor('--bearish');
      candleSeries = chartInstance.addSeries(LightweightCharts.CandlestickSeries, {
        upColor: up, downColor: down,
        borderUpColor: up, borderDownColor: down,
        wickUpColor: up, wickDownColor: down
      });
      volumeSeries = chartInstance.addSeries(LightweightCharts.HistogramSeries, {priceScaleId: ''});
      volumeSeries.priceScale().applyOptions({scaleMargins: {top: 0.8, bottom: 0}});
      averageSeries = chartInstance.addSeries(LightweightCharts.LineSeries, {lineWidth: 2});
    }
    chartIndicators = data.indicators || {};
    updateAverage();
    candleSeries.setData(data.candles);
    const volumeUp = chartColor('--volume-up');
    const volumeDown = chartColor('--volume-down');
    volumeSeries.setData(data.candles.map(row => ({
      time: row.time, value: row.volume, color: row.close >= row.open ? volumeUp : volumeDown
    })));
    if (data.candles.length) chartInstance.timeScale().fitContent();
    chartStatus.textContent = data.candles.length
      ? `${symbol} · ${data.candles.length} ${timeframe} candles · Latest session ${formatDateText(data.candles.at(-1).time)} · NSE end-of-day data`
      : 'No saved OHLCV reports for this symbol. Run an Opportunities analysis to download daily reports.';
  } catch (error) {
    if (requestId === chartRequest) chartStatus.textContent = error.message;
  }
}

function updateAverage() {
  const selected = document.getElementById('chart-indicator').value;
  if (averageSeries) {
    const colors = {EMA20:'--ema-20', EMA50:'--ema-50', EMA200:'--ema-200', VWAP:'--vwap', Bollinger:'--bollinger'};
    averageSeries.applyOptions({color: chartColor(colors[selected] || '--ai-accent')});
    averageSeries.setData(chartIndicators[selected] || []);
  }
}
document.getElementById('chart-indicator').addEventListener('change', updateAverage);
document.getElementById('chart-form').addEventListener('submit', event => {
  event.preventDefault();
  loadChart(document.getElementById('chart-symbol').value.trim().toUpperCase());
});
document.getElementById('chart-timeframe').addEventListener('change', () => {
  const symbol = document.getElementById('chart-symbol').value.trim().toUpperCase();
  if (symbol) loadChart(symbol);
});
document.getElementById('chart-reset').addEventListener('click', () => chartInstance?.timeScale().fitContent());
window.addEventListener('hashchange', () => {
  const match = location.hash.match(/^#chart\/([A-Za-z0-9&.%-]+)$/);
  if (!match) return;
  try {
    const symbol = decodeURIComponent(match[1]);
    document.getElementById('chart-symbol').value = symbol;
    loadChart(symbol);
  } catch (_) { chartStatus.textContent = 'Invalid stock symbol.'; }
});
if (location.hash.startsWith('#chart/')) window.dispatchEvent(new Event('hashchange'));
