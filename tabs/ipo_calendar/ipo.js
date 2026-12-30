'use strict';
// Display NSE issues, feed status, and an on-demand investor review.
let ipoSnapshot = null;
let ipoTab = 'current';
let ipoLoading = false;
let ipoSelected, ipoAction, ipoOfferRequest;
const ipoEl = id => document.getElementById(id);
const ipoNumber = new Intl.NumberFormat('en-IN', {maximumFractionDigits:2});
const ipoCurrency = new Intl.NumberFormat('en-IN', {style:'currency', currency:'INR', maximumFractionDigits:2});
const ipoSource = 'https://www.nseindia.in/market-data/all-upcoming-issues-ipo';

function ipoNode(tag, text) {
  const item = document.createElement(tag);
  if (text != null) item.textContent = text;
  return item;
}

function ipoNotice(text, error = false) {
  const notice = ipoEl('ipo-notice');
  notice.textContent = formatDateText(text);
  notice.classList.toggle('error', error);
  notice.hidden = !text;
}

function ipoDate(date) {
  return formatDateText(date) || 'Not announced';
}

function ipoShares(value) {
  const raw = String(value ?? '').replaceAll(',', '').trim();
  if (!/^\d+$/.test(raw)) return null;
  const number = Number(raw);
  return Number.isSafeInteger(number) && number > 0 ? number : null;
}

function ipoUpperPrice(band) {
  const input = String(band ?? '').replace(/(?:₹|\bINR\b|\bRs\.?)/gi, '').replaceAll(',', '').trim();
  const match = /^(\d+(?:\.\d+)?)(?:\s*(?:to|[-–—])\s*(\d+(?:\.\d+)?))?$/i.exec(input);
  if (!match) return null;
  const lower = Number(match[1]), upper = Number(match[2] ?? match[1]);
  return Number.isFinite(upper) && lower > 0 && upper >= lower ? upper : null;
}

function ipoCash(value) {
  return Number.isFinite(value) ? ipoCurrency.format(value) : 'Unavailable';
}

function renderIpoStatus(data, error = '') {
  const dot = ipoEl('ipo-coverage-trigger');
  if (!dot) return;
  const warnings = data?.warnings || [];
  const complete = data?.available && !error && !warnings.length && !data.imported && !ageStale(data.fetchedAt);
  const label = complete ? 'Current NSE IPO data'
    : data?.imported && !error ? 'Imported IPO snapshot'
    : data?.available ? 'IPO data needs attention' : 'IPO data unavailable';
  dot.dataset.coverage = complete ? 'complete' : 'incomplete';
  dot.setAttribute('aria-label', label + '. Open IPO data status.');
  dot.title = label;
  ipoEl('ipo-feed-summary').textContent = formatDateText([
    label + '.', error, ...warnings,
    data?.cached ? 'Refresh is limited to once a minute.' : '',
    data?.imported ? 'Upload a new CSV to update this view.' : ''
  ].filter(Boolean).join(' '));
  dataStatus('ipo-notice', ipoSource, data?.fetchedAt,
    data?.imported ? 'Imported NSE CSV' : 'Current and upcoming issue feeds', !complete);
  ipoEl('ipo-date').textContent = data?.tradingDate ? 'Classification date ' + ipoDate(data.tradingDate) + ' · IST' : '';
}

function renderIpos() {
  const data = ipoSnapshot;
  for (const kind of ['current','upcoming','pending']) {
    ipoEl('ipo-count-' + kind).textContent = data?.available ? (data[kind] || []).length : '—';
  }
  document.querySelectorAll('[data-ipo-tab]').forEach(button => {
    const selected = button.dataset.ipoTab === ipoTab;
    button.classList.toggle('active', selected);
    button.setAttribute('aria-pressed', String(selected));
  });
  const rows = data?.[ipoTab] || [];
  const body = ipoEl('ipo-rows');
  body.replaceChildren();
  for (const row of rows) {
    const tr = body.insertRow();
    const cell = tr.insertCell();
    const button = ipoNode('button', row.name);
    button.type = 'button';
    button.className = 'symbol ipo-company';
    button.setAttribute('aria-label', 'Review ' + row.name);
    button.onclick = () => openIpoReview(row, button);
    const sub = ipoNode('span', [row.symbol, row.description].filter(Boolean).join(' · '));
    sub.className = 'series';
    cell.append(button, sub);
    const shares = ipoShares(row.issueSize);
    const lot = ipoShares(row.lotSize);
    const values = [
      row.status, ipoDate(row.start), ipoDate(row.end), row.priceBand || 'Not supplied',
      shares == null ? row.issueSize || 'Not supplied' : ipoNumber.format(shares),
      row.securityType || 'Not supplied', lot == null ? row.lotSize || 'Not supplied' : ipoNumber.format(lot)
    ];
    for (const value of values) tr.insertCell().textContent = value;
    if (row.status === 'Current') tr.cells[1].className = 'ipo-current';
  }
  const empty = ipoEl('ipo-empty');
  empty.hidden = rows.length > 0;
  empty.textContent = !data?.available ? 'IPO data is unavailable. Refresh or import the NSE CSV.'
    : ipoTab === 'pending' ? 'No issues with unconfirmed dates in this snapshot.'
    : 'No ' + ipoTab + ' IPOs in this snapshot.';
  ipoEl('ipo-result-count').textContent = rows.length + (rows.length === 1 ? ' issue' : ' issues') + ' in this view';
}

function ipoMetrics(target, entries) {
  target.replaceChildren(...entries.map(([label, value]) => {
    const item = ipoNode('div');
    item.append(ipoNode('dt', label), ipoNode('dd', value));
    return item;
  }));
}

function renderIpoOffer(row, terms) {
  const upper = ipoUpperPrice(row.priceBand);
  const shares = ipoShares(row.issueSize);
  const lot = terms?.marketLot ?? ipoShares(row.lotSize);
  const minimum = terms?.minimumShares;
  ipoMetrics(ipoEl('ipo-investor-metrics'), [
    ['Upper price per share', ipoCash(upper)],
    ['Estimated gross offer value', upper && shares ? '₹' + ipoNumber.format(upper * shares / 1e7) + ' crore' : 'Unavailable'],
    ['NSE subscription', Number.isFinite(row.nseBidMultiple) ? ipoNumber.format(row.nseBidMultiple) + '×' : 'Unavailable'],
    ['Market lot', lot ? ipoNumber.format(lot) + ' shares' : 'Unavailable'],
    ['Minimum bid quantity', minimum ? ipoNumber.format(minimum) + ' shares' : 'Unavailable'],
    ['Estimated minimum at upper price', upper && minimum ? ipoCash(upper * minimum) : 'Unavailable']
  ]);
}

function renderIpoFinancials() {
  if (!ipoSelected) return;
  const form = ipoEl('ipo-financial-form');
  const {priorRevenue, revenue, profit, cashflow, eps} = Object.fromEntries(
    Array.from(form.elements, field => [field.name, field.validity.valid ? field.valueAsNumber : NaN]));
  const upper = ipoUpperPrice(ipoSelected.priceBand);
  const percent = value => Number.isFinite(value) ? ipoNumber.format(value) + '%' : 'Unavailable';
  const multiple = value => Number.isFinite(value) ? ipoNumber.format(value) + '×' : 'Unavailable';
  ipoMetrics(ipoEl('ipo-financial-metrics'), [
    ['Revenue growth', priorRevenue > 0 ? percent((revenue / priorRevenue - 1) * 100) : 'Unavailable'],
    ['Net profit margin', revenue > 0 ? percent(profit / revenue * 100) : 'Unavailable'],
    ['Operating cash flow / profit', profit > 0 ? percent(cashflow / profit * 100) : 'Unavailable'],
    ['Upper-band P/E', eps > 0 && upper != null ? multiple(upper / eps) : 'Unavailable']
  ]);
}

function closeIpoReview(restoreFocus = false) {
  ipoOfferRequest?.abort();
  const review = ipoEl('ipo-investor');
  if (review) {
    review.querySelector('.info-popover:popover-open')?.hidePopover();
    review.hidden = true;
  }
  if (restoreFocus && ipoAction?.isConnected) ipoAction.focus();
  ipoSelected = ipoAction = null;
}

async function openIpoReview(row, action) {
  if (!ipoEl('ipo-investor')) return;
  closeIpoReview();
  ipoSelected = row;
  ipoAction = action;
  ipoEl('ipo-investor-title').textContent = row.name;
  ipoEl('ipo-investor-context').textContent = [
    row.symbol, row.description, row.securityType, ipoDate(row.start) + ' to ' + ipoDate(row.end)
  ].filter(Boolean).join(' · ');
  ipoEl('ipo-financial-form').reset();
  ipoEl('ipo-financial-review').open = false;
  renderIpoFinancials();
  renderIpoOffer(row);
  const note = ipoEl('ipo-offer-status');
  note.textContent = '';
  ipoEl('ipo-investor').hidden = false;
  ipoEl('ipo-investor-title').focus({preventScroll:true});
  ipoEl('ipo-investor').scrollIntoView({block:'start'});
  if (!row.symbol || !row.start || !row.end || row.status !== 'Current') return;
  const request = ipoOfferRequest = new AbortController();
  note.textContent = 'Checking minimum bid quantities on NSE ASBA…';
  try {
    const query = new URLSearchParams({symbol:row.symbol, start:row.start, end:row.end});
    const response = await fetch('/api/ipos/offer?' + query, {signal:request.signal});
    if (!response.ok) throw new Error('Offer terms unavailable');
    const data = await response.json();
    if (request.signal.aborted || ipoSelected !== row) return;
    renderIpoOffer(row, data.terms);
    note.textContent = data.terms ? 'Bid quantities from NSE ASBA.'
      : 'Bid quantities could not be verified. Check the NSE ASBA form.';
  } catch {
    if (!request.signal.aborted) note.textContent = 'NSE ASBA is unavailable. Check the published offer document.';
  }
}

async function loadIpos() {
  if (ipoLoading) return;
  ipoLoading = true;
  ipoEl('ipo-refresh').disabled = true;
  ipoNotice('Fetching current and upcoming IPOs from NSE…');
  try {
    const response = await fetch('/api/ipos');
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'IPO feed unavailable.');
    const firstLoad = !ipoSnapshot;
    ipoSnapshot = data;
    if (firstLoad && !data.current?.length && data.upcoming?.length) ipoTab = 'upcoming';
    closeIpoReview();
    renderIpos();
    renderIpoStatus(data);
    ipoNotice(data.available ? '' : 'IPO data is unavailable. Refresh or import an NSE CSV.', !data.available);
  } catch (error) {
    renderIpos();
    renderIpoStatus(ipoSnapshot, error.message);
    ipoNotice(ipoSnapshot?.available ? '' : 'IPO data could not load. Try refreshing.', true);
  } finally {
    ipoLoading = false;
    ipoEl('ipo-refresh').disabled = false;
  }
}

function loadIpoDeck() {
  if (location.hash === '#ipos' && !ipoSnapshot && !ipoLoading) loadIpos();
}
window.addEventListener('hashchange', loadIpoDeck);
ipoEl('ipo-refresh').addEventListener('click', loadIpos);
ipoEl('ipo-investor-close')?.addEventListener('click', () => closeIpoReview(true));
ipoEl('ipo-financial-form')?.addEventListener('input', renderIpoFinancials);
ipoEl('ipo-financial-form')?.addEventListener('submit', event => event.preventDefault());
document.querySelectorAll('[data-ipo-tab]').forEach(button => button.addEventListener('click', () => {
  ipoTab = button.dataset.ipoTab;
  closeIpoReview();
  renderIpos();
}));
ipoEl('ipo-import').addEventListener('click', async () => {
  const file = ipoEl('ipo-file').files[0];
  if (!file) return ipoNotice('Choose the IPO CSV downloaded from NSE.', true);
  if (file.size > 1500000) return ipoNotice('Choose a CSV smaller than 1.5 MB.', true);
  ipoEl('ipo-import').disabled = true;
  try {
    const response = await fetch('/api/import-ipos', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({csv:await file.text()})
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Import failed.');
    ipoSnapshot = data;
    closeIpoReview();
    renderIpos();
    renderIpoStatus(data);
    ipoNotice('');
    ipoEl('ipo-import-panel').open = false;
  } catch (error) {
    ipoNotice(error.message, true);
  } finally {
    ipoEl('ipo-import').disabled = false;
  }
});
loadIpoDeck();
