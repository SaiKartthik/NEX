'use strict';
// Shared dates, theme controls, and navigation for every tab.
const themeButton = document.getElementById('theme-toggle');
const themeMedia = window.matchMedia('(prefers-color-scheme: dark)');
let savedTheme;
try { savedTheme = localStorage.getItem('nex-theme'); } catch (_) { savedTheme = null; }
function applyTheme() {
  const theme = savedTheme === 'dark' || savedTheme === 'light' ? savedTheme : (themeMedia.matches ? 'dark' : 'light');
  document.documentElement.dataset.theme = theme;
  themeButton.textContent = theme === 'dark' ? 'Light mode' : 'Dark mode';
  themeButton.setAttribute('aria-label', `Switch to ${theme === 'dark' ? 'light' : 'dark'} mode`);
  document.querySelector('meta[name="theme-color"]').content = getComputedStyle(document.documentElement).getPropertyValue('--sidebar-bg').trim();
  window.dispatchEvent(new CustomEvent('nex-theme-change', {detail: {theme}}));
}
themeButton.addEventListener('click', () => {
  document.documentElement.classList.add('theme-transition');
  savedTheme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  try { localStorage.setItem('nex-theme', savedTheme); } catch (_) { /* The current tab still switches. */ }
  applyTheme();
});
if (themeMedia.addEventListener) themeMedia.addEventListener('change', () => {
  if (!savedTheme) {
    document.documentElement.classList.add('theme-transition');
    applyTheme();
  }
});
applyTheme();

const sidebarToggle = document.getElementById('sidebar-toggle');
const sidebarKey = 'nex-sidebar-collapsed';

function setSidebarCollapsed(collapsed) {
  document.documentElement.classList.toggle('sidebar-collapsed', collapsed);
  const label = collapsed ? 'Expand sidebar' : 'Collapse sidebar';
  sidebarToggle.setAttribute('aria-expanded', String(!collapsed));
  sidebarToggle.setAttribute('aria-label', label);
  sidebarToggle.title = label;
}

let openInfo;

function positionInfoPopover() {
  if (!openInfo) return;
  const {popover, trigger} = openInfo;
  const {clientWidth: width, clientHeight: height} = document.documentElement;
  const anchor = trigger.getBoundingClientRect();
  if (anchor.bottom <= 0 || anchor.top >= height || anchor.right <= 0 || anchor.left >= width) {
    popover.hidePopover();
    return;
  }

  const edge = 12;
  const gap = 8;
  const below = height - anchor.bottom - gap - edge;
  const above = anchor.top - gap - edge;
  const fullHeight = popover.scrollHeight + popover.offsetHeight - popover.clientHeight;
  const placeBelow = below >= fullHeight || below >= above;
  const available = placeBelow ? below : above;
  popover.style.maxHeight = Math.max(0, available) + 'px';
  const left = Math.max(edge, Math.min(anchor.left, width - popover.offsetWidth - edge));
  const top = placeBelow ? anchor.bottom + gap : anchor.top - gap - popover.offsetHeight;
  popover.style.inset = `${top}px auto auto ${left}px`;
}

const infoSizeObserver = new ResizeObserver(positionInfoPopover);
document.addEventListener('toggle', event => {
  const popover = event.target;
  if (!popover.classList.contains('info-popover')) return;
  if (event.newState === 'open') {
    const trigger = event.source || document.querySelector(
      `[popovertarget="${CSS.escape(popover.id)}"]:not([popovertargetaction="hide"])`);
    if (!trigger) return;
    openInfo = {popover, trigger};
    infoSizeObserver.disconnect();
    positionInfoPopover();
    infoSizeObserver.observe(popover);
    infoSizeObserver.observe(trigger);
  } else if (openInfo?.popover === popover) {
    openInfo = undefined;
    infoSizeObserver.disconnect();
  }
}, true);
window.addEventListener('resize', positionInfoPopover, {passive: true});
window.addEventListener('scroll', positionInfoPopover, {capture: true, passive: true});

if (sidebarToggle) {
  let collapsed = false;
  try { collapsed = localStorage.getItem(sidebarKey) === 'true'; } catch (_) { /* Storage can be disabled. */ }
  setSidebarCollapsed(collapsed);
  sidebarToggle.hidden = false;
  sidebarToggle.addEventListener('click', () => {
    const collapse = !document.documentElement.classList.contains('sidebar-collapsed');
    setSidebarCollapsed(collapse);
    try { localStorage.setItem(sidebarKey, String(collapse)); } catch (_) { /* The current tab still switches. */ }
  });
}

function ageStale(when, hours=24) { return !when || !Number.isFinite(Date.parse(when)) || Date.now()-Date.parse(when)>hours*3600000; }
const dateMonths = ['jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec'];
const istTimestamp = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Kolkata', day: '2-digit', month: '2-digit', year: 'numeric',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
});

function formatDateText(text) {
  return String(text ?? '')
    .replace(/\b(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}:\d{2})(?::\d{2}(?:\.\d+)?)?(Z|[+-]\d{2}:\d{2}))?/g,
      (match, year, month, day, time) => time ? formatIstTimestamp(match) : `${day}-${month}-${year}`)
    .replace(/\b(\d{1,2})(?:st|nd|rd|th)?[- /]([A-Za-z]{3,9})[- ,]+(\d{4})\b/g,
      (match, day, month, year) => {
        const index = dateMonths.indexOf(month.slice(0,3).toLowerCase());
        return index < 0 ? match : `${day.padStart(2,'0')}-${String(index+1).padStart(2,'0')}-${year}`;
      })
    .replace(/\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b/g,
      (_, day, month, year) => `${day.padStart(2,'0')}-${month.padStart(2,'0')}-${year}`);
}

function formatIstTimestamp(value) {
  if (!value || !Number.isFinite(Date.parse(value))) return 'Not available';
  const parts = Object.fromEntries(istTimestamp.formatToParts(new Date(value)).map(({type,value})=>[type,value]));
  return `${parts.day}-${parts.month}-${parts.year} ${parts.hour}:${parts.minute} IST`;
}

function parseDisplayDate(value) {
  const match = value.trim().match(/^(\d{2})-(\d{2})-(\d{4})$/);
  if (!match) return null;
  const [,day,month,year] = match;
  const iso = `${year}-${month}-${day}`;
  const parsed = new Date(iso + 'T00:00:00Z');
  return Number(year) > 0 && Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0,10) === iso ? iso : null;
}

function dataStatus(anchor, source, fetchedAt, detail, stale=false) {
  let box=document.getElementById(anchor+'-data-status');
  if(!box){box=document.createElement('div');box.id=anchor+'-data-status';box.className='data-status';document.getElementById(anchor).after(box);}
  const date=formatIstTimestamp(fetchedAt);
  box.replaceChildren();const label=document.createElement('span');label.textContent=`${stale?'⚠ Saved data':'Data status'} · Last successful retrieval: ${date} · ${formatDateText(detail)} · Source: `;const link=document.createElement('a');link.href=source;link.target='_blank';link.rel='noopener';link.textContent=source.includes('screener.in')?'Screener':'NSE';box.append(label,link);box.classList.toggle('stale',stale);
}

const deckTitles = {
  market: 'Market Overview',
  opportunities: 'Opportunities',
  'stock-show': 'Nex-Stock show',
  chart: 'Price chart',
  'sector-news': 'Sector News',
  ipos: 'IPO Calendar',
  research: 'Stock research',
  'deep-research': 'Deep Research'
};

function stockSymbolFromHash(deck) {
  const [view, encoded, extra] = location.hash.slice(1).split('/');
  if (view !== deck || !encoded || extra !== undefined) return null;
  try {
    const symbol = decodeURIComponent(encoded).toUpperCase();
    return /^[A-Z0-9][A-Z0-9&.\-]{0,29}$/.test(symbol) ? symbol : null;
  } catch {
    return null;
  }
}

function tableFilterNumber(text) {
  const number = text.replaceAll(',', '').replaceAll('₹', '').replaceAll('−', '-').trim()
    .match(/^([+-]?(?:\d+(?:\.\d*)?|\.\d+))/);
  return number ? Number(number[1]) : NaN;
}

// Apply display filters to the rows rendered by each tab, including async replacements.
function addTableFilters(table, types, onFilter) {
  const headings = table.tHead.rows[0].cells;
  const filters = table.tHead.insertRow();
  filters.className = 'column-filters';
  const inputs = types.map((type, index) => {
    const cell = filters.insertCell();
    if (type === 'none') return null;
    const input = document.createElement('input');
    const heading = headings[index];
    const numeric = type === 'min';
    input.type = numeric ? 'number' : 'search';
    if (numeric) input.step = 'any';
    input.placeholder = numeric ? 'Minimum' : 'Filter';
    input.setAttribute('aria-label', (numeric ? 'Minimum ' : 'Filter by ') + heading.textContent);
    cell.append(input);
    return {input, heading, numeric, index};
  }).filter(Boolean);
  // Paginated views filter the complete dataset before drawing the visible rows.
  if (onFilter) {
    filters.addEventListener('input', () => onFilter(inputs));
    return;
  }
  const status = document.createElement('p');
  status.className = 'column-filter-status';
  status.setAttribute('role', 'status');
  table.after(status);

  function apply() {
    const active = inputs.filter(({input}) => input.value.trim() !== '');
    let total = 0, matching = 0;
    for (const body of table.tBodies) {
      for (const row of body.rows) {
        const matches = active.every(({input, numeric, index}) => {
          const text = row.cells[index]?.textContent || '';
          return numeric ? tableFilterNumber(text) >= input.valueAsNumber
            : text.toLowerCase().includes(input.value.trim().toLowerCase());
        });
        row.hidden = !matches;
        total++;
        if (matches) matching++;
      }
    }
    status.textContent = active.length ? `${matching} of ${total} displayed rows match the filters.` : '';
  }

  filters.addEventListener('input', apply);
  const observer = new MutationObserver(() => {
    for (const {input, heading, numeric} of inputs) {
      input.setAttribute('aria-label', (numeric ? 'Minimum ' : 'Filter by ') + heading.textContent);
    }
    apply();
  });
  observer.observe(table, {subtree: true, childList: true, characterData: true});
}

for (const table of document.querySelectorAll('table[data-column-filters]')) {
  addTableFilters(table, table.dataset.columnFilters.split(' '));
}

function historyCoverageState(status) {
  if (!status || status.checking) return 'pending';
  return status.complete && status.filesComplete !== false ? 'complete' : 'incomplete';
}

function renderHistoryStatus(box, status) {
  box.hidden = false;
  box.classList.toggle('stale', !status?.complete || status.filesComplete === false);
  if (!status || status.checking) {
    box.textContent = 'The five-year history check is pending. Showing the saved data available.';
  } else if (status.complete) {
    box.textContent = 'The five-year NSE history check found all scheduled sessions.';
  } else {
    const missingDates = status.missingDates.slice(-5).map(formatDateText).join(', ');
    const more = status.missingDates.length > 5 ? ' and earlier dates' : '';
    box.textContent = `NSE history is incomplete: ${status.availableSessions} of ${status.expectedSessions} trading sessions saved. Missing: ${missingDates}${more}. Results use saved data.`;
  }
  if (Number.isInteger(status?.filesTarget)) {
    box.textContent += ` Daily NSE files saved: ${status.filesSaved} of ${status.filesTarget}.`;
  }
}

async function fetchHistoryStatus() {
  try {
    const response = await fetch('/api/history/status', {cache:'no-store', signal:AbortSignal.timeout(10000)});
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

// Play the entrance once and track visibility for the chart's repeating pulse.
const analysisEntranceObserver = 'IntersectionObserver' in window
  ? new IntersectionObserver(entries => {
    for (const entry of entries) {
      const element = entry.target;
      if (!element.isConnected) {
        analysisEntranceObserver.unobserve(element);
        continue;
      }
      element.classList.toggle('analysis-in-view', entry.isIntersecting);
      if (entry.isIntersecting) {
        element.classList.remove('analysis-entrance-pending');
        element.classList.add('analysis-entrance-play');
        if (!element.matches('.deep-histogram, .deep-bars')) {
          analysisEntranceObserver.unobserve(element);
        }
      }
    }
  }, {rootMargin: '0px 0px -5% 0px'}) : null;

function observeAnalysisEntrance(element) {
  if (!element || !analysisEntranceObserver || !matchMedia('(prefers-reduced-motion: no-preference)').matches ||
      element.classList.contains('analysis-entrance-play')) return;
  element.classList.add('analysis-entrance-pending');
  analysisEntranceObserver.observe(element);
}

function clearAnalysisEntrances(container) {
  for (const element of container.querySelectorAll('.analysis-entrance-pending, .analysis-entrance-play')) {
    analysisEntranceObserver?.unobserve(element);
    element.classList.remove('analysis-entrance-pending', 'analysis-entrance-play', 'analysis-in-view');
  }
}

const deckStyles = {
  opportunities: '/opportunities.css',
  'stock-show': '/stock-show.css',
  chart: '/chart.css',
  'sector-news': '/sector-news.css',
  ipos: '/ipo.css',
  research: '/research.css',
  'deep-research': '/deep-research.css'
};
const requestedDeckStyles = new Set();

function loadDeckStyles(deck) {
  const href = deckStyles[deck];
  if (!href || requestedDeckStyles.has(href)) return;
  requestedDeckStyles.add(href);
  const stylesheet = document.createElement('link');
  stylesheet.rel = 'stylesheet';
  stylesheet.href = href;
  // A nonmatching stylesheet can download without holding up the shared UI.
  stylesheet.media = 'print';
  stylesheet.addEventListener('load', () => { stylesheet.media = 'all'; }, {once: true});
  stylesheet.addEventListener('error', () => {
    requestedDeckStyles.delete(href);
    stylesheet.remove();
  }, {once: true});
  document.head.append(stylesheet);
}

function showDeck() {
  const requested = location.hash.slice(1).split('/')[0];
  const deck = Object.hasOwn(deckTitles, requested) ? requested : 'market';
  const workspace = document.getElementById('opportunities-workspace');
  const inWorkspace = deck === 'opportunities' || deck === 'sector-news';
  if (workspace) {
    const help = document.getElementById('opportunities-view-help');
    const news = deck === 'sector-news';
    help.setAttribute('popovertarget', news ? 'news-help' : 'opportunities-help');
    help.setAttribute('aria-label', news ? 'About Sector News' : 'How to use Opportunities');
    help.textContent = news ? 'i' : '?';
    const coverage = document.getElementById('opportunities-coverage-trigger');
    if (coverage) coverage.hidden = deck !== 'opportunities';
    for (const link of workspace.querySelectorAll('[data-workspace-view]')) {
      if (link.dataset.workspaceView === deck) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    }
    workspace.hidden = !inWorkspace;
  }
  loadDeckStyles(deck);
  for (const tab of document.querySelectorAll('[data-deck]')) {
    const active = tab.dataset.deck === (workspace && inWorkspace ? 'opportunities' : deck);
    tab.classList.toggle('selected', active);
    if (active) tab.setAttribute('aria-current', 'page');
    else tab.removeAttribute('aria-current');
  }
  for (const key of Object.keys(deckTitles)) {
    const panel = document.getElementById(key === 'ipos' ? 'ipo-deck' : key + '-deck');
    if (key !== deck) {
      for (const popover of panel.querySelectorAll('.info-popover')) {
        if (popover.hidePopover && popover.matches(':popover-open')) popover.hidePopover();
      }
    }
    panel.hidden = key !== deck;
  }
  if (workspace && inWorkspace && (deck === 'sector-news' || !location.hash.includes('/'))) {
    workspace.scrollIntoView({block:'start'});
  }
  const appName = document.querySelector('meta[name="application-name"]')?.content || 'NEX';
  const title = deck === 'market' ? 'NSE Stock Research and Market Dashboard'
    : workspace && inWorkspace ? 'Opportunities & News' : deckTitles[deck];
  document.title = appName + ' · ' + title;
}
window.addEventListener('hashchange', showDeck);
showDeck();
