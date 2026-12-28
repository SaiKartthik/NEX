"""Add the IPO Calendar panel and assets to the dashboard layout."""
from pathlib import Path

root = Path(__file__).resolve().parents[1]
if (root / 'tabs/ipo_calendar/panel.html').is_file():
    raise SystemExit('IPO layout is already installed.')
path = root / 'static/index.html'
html = path.read_text(encoding='utf-8')
if 'id="ipo-deck"' in html:
    raise SystemExit('IPO layout is already installed.')
html = html.replace('<script src="/app.js" defer></script>', '<script src="/app.js" defer></script><script src="/ipo.js" defer></script>')
html = html.replace('<div class="nav-item">▥ &nbsp; Market leaders</div>', '<nav aria-label="Research sections"><a class="nav-item selected" data-deck="market" href="#market" aria-current="page">▥ &nbsp; Market leaders</a><a class="nav-item" data-deck="ipos" href="#ipos">▤ &nbsp; Current & upcoming IPOs</a></nav>')
html = html.replace('<main>', '<main><div id="market-deck">', 1)
deck = '''</div><section id="ipo-deck" hidden>
<header><span>IPO WATCH</span><span class="pill">NSE public issues</span></header>
<section class="intro"><div><h1>Current & upcoming IPOs.</h1><p>Track public offers and their subscription windows.</p></div><button id="ipo-refresh">Refresh IPOs</button></section>
<div id="ipo-notice" role="status" aria-live="polite">Select this section to load NSE IPO data.</div>
<section class="cards" aria-label="IPO summary"><article><span>CURRENT ISSUES</span><h2 id="ipo-count-current">—</h2><p>Within their published offer dates</p></article><article><span>UPCOMING ISSUES</span><h2 id="ipo-count-upcoming">—</h2><p>Scheduled to open after today</p></article><article><span>DATES TO CONFIRM</span><h2 id="ipo-count-pending">—</h2><p id="ipo-date">Dates use Indian Standard Time</p></article></section>
<section class="table-panel"><div class="table-heading"><div><h2>IPO calendar</h2><p id="ipo-updated">No successful retrieval yet</p></div><a href="https://www.nseindia.in/market-data/all-upcoming-issues-ipo" target="_blank" rel="noopener">View NSE source</a></div>
<nav class="tabs ipo-tabs" aria-label="IPO status"><button data-ipo-tab="current" class="active" aria-pressed="true">Current</button><button data-ipo-tab="upcoming" aria-pressed="false">Upcoming</button><button data-ipo-tab="pending" aria-pressed="false">Dates to confirm</button></nav>
<div class="filters ipo-filters"><label>Search company or symbol<input id="ipo-search" type="search" placeholder="Search the IPO list"></label></div>
<div class="table-scroll"><table class="ipo-table"><thead><tr><th>Company</th><th>Status</th><th>Opens</th><th>Closes</th><th>Price band (₹)</th><th>Lot size</th></tr></thead><tbody id="ipo-rows"></tbody></table><p id="ipo-empty">Select this section to load IPOs.</p></div><div class="table-footer"><span id="ipo-result-count">No data loaded</span><span>Issue status follows offer dates · IST</span></div></section>
<details id="ipo-import-panel"><summary>Import an NSE IPO CSV</summary><p>If the feed is unavailable, download the CSV from the NSE source above. The CSV must include company names and offer dates. Missing prices or lot sizes stay marked as unavailable.</p><div class="import-controls"><label>NSE IPO CSV<input id="ipo-file" type="file" accept=".csv,text/csv"></label><button id="ipo-import">Import IPOs</button></div></details>
<footer>Current means the offer dates include today; it does not confirm that bidding is open at this moment. Closed issues are excluded. Dates and issue terms may change; confirm them on NSE. An imported file remains in this browser tab.</footer>
</section>'''
html = html.replace('</main>', deck + '</main>')
path.write_text(html, encoding='utf-8')
