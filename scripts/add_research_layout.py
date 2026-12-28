"""Add the Stock Research panel and assets to the dashboard layout."""
from pathlib import Path

root = Path(__file__).resolve().parents[1]
if (root / 'tabs/stock_research/panel.html').is_file():
    raise SystemExit('Research layout is already installed.')
path = root / 'static/index.html'
html = path.read_text(encoding='utf-8')
if 'id="research-deck"' not in html:
    html = html.replace('<script src="/ipo.js" defer></script>', '<script src="/ipo.js" defer></script><script src="/research.js" defer></script>')
    html = html.replace('</a></nav><div class="side-note">', '</a><a class="nav-item" data-deck="research" href="#research">▧ &nbsp; Stock research</a></nav><div class="side-note">')
    section = '''<section id="research-deck" hidden>
<header><span>COMPANY RESEARCH</span><span class="pill">Screener · consolidated first</span></header>
<section class="intro"><div><h1>Know the business.</h1><p>Fundamentals, industry peers and management commentary.</p></div></section>
<section class="stock-search-panel"><form id="research-form"><label>Company name, NSE symbol or Screener link<input id="research-query" type="search" placeholder="e.g. VBL, Varun Beverages, TCS" maxlength="180" required></label><button id="research-submit">Research stock</button></form><div id="research-choices"></div></section>
<div id="research-notice" role="status" aria-live="polite">Search for a company, or <a href="#research/VBL">explore Varun Beverages</a>.</div>
<div id="research-content" hidden><div class="research-title"><div><h2 id="research-name"></h2><p id="research-provenance"></p></div><div class="research-actions"><a id="research-source" target="_blank" rel="noopener">View Screener source</a><button id="research-refresh" class="secondary">Refresh research</button></div></div>
<section class="cards"><article><span>MARKET CAP · ₹ CRORE</span><h2 id="research-cap">—</h2><p id="research-basis"></p></article><article><span>NEX ANALYTICS SCORE</span><h2 id="research-score">—</h2><p id="research-coverage"></p></article><article><span>INDUSTRY</span><h2 class="date" id="research-industry">—</h2><p id="research-broad-industry"></p></article></section>
<section id="research-metrics" class="research-metrics"></section>
<section class="table-panel research-panel"><div class="table-heading"><div><h2>Stock vs sector performance</h2><p id="research-sector-note"></p></div><a id="research-sector-source" target="_blank" rel="noopener">Sector source</a></div><div class="table-scroll"><table class="research-table"><thead><tr><th>Period</th><th>Stock</th><th id="research-benchmark-name">Sector benchmark</th><th>Difference (pp)</th></tr></thead><tbody id="research-sector-rows"></tbody></table></div></section>
<section class="table-panel research-panel"><div class="table-heading"><div><h2>Performance among displayed industry peers</h2><p>Financial metrics, not share-price rankings. Median includes the selected company.</p></div></div><div class="table-scroll"><table class="research-table"><thead><tr><th>Metric</th><th>Stock</th><th>Sample median</th><th>Rank / valid sample</th></tr></thead><tbody id="research-rank-rows"></tbody></table></div></section>
<section class="table-panel research-panel"><div class="table-heading"><div><h2>Competitors & industry peers</h2><p id="research-peer-note"></p></div></div><div class="table-scroll"><table class="research-table"><thead><tr><th>Company</th><th>Price (₹)</th><th>Market cap (₹ Cr)</th><th>P/E</th><th>ROCE</th><th>Sales growth YoY</th><th>Profit growth YoY</th></tr></thead><tbody id="research-peers"></tbody></table></div></section>
<details class="research-panel research-details"><summary>How the analytics score works</summary><p id="research-score-note"></p><p id="research-score-period"></p><div class="table-scroll"><table class="research-table"><thead><tr><th>Component</th><th>Input</th><th>Points / weight</th><th>Formula</th></tr></thead><tbody id="research-score-rows"></tbody></table></div></details>
<section class="table-panel research-panel"><div class="table-heading"><div><h2>Recent bulk & block deals</h2><p>Supplementary NSE source · latest disclosed session only.</p></div><button id="research-deals-load" class="secondary">Load NSE deals</button></div><p id="research-deals-note" class="research-padding" role="status">Load to check whether the latest disclosed session contains this stock.</p><div class="table-scroll"><table class="research-table"><thead><tr><th>Type</th><th>Date</th><th>Participant</th><th>Side</th><th>Quantity</th><th>Price (₹)</th></tr></thead><tbody id="research-deals"></tbody></table></div><div class="table-footer"><a href="https://www.nseindia.in/report-detail/display-bulk-and-block-deals" target="_blank" rel="noopener">View NSE history</a></div></section>
<section class="table-panel research-panel"><div class="table-heading"><div><h2>Recent meeting transcripts & AI summaries</h2><p>Links published in Screener’s Concalls section. AI summaries open on Screener and may require sign-in or a subscription.</p></div></div><div id="research-calls"></div></section>
<footer>Figures retain Screener’s reporting basis and source dates. Refresh time is not the market-data timestamp. The score is an app calculation, not an official Screener score. Industry peers can differ substantially in size and business mix.</footer></div></section>'''
    html = html.replace('</main>', section + '</main>')
    path.write_text(html, encoding='utf-8')

path = root / 'static/app.js'
script = path.read_text(encoding='utf-8')
old = "details.append(title, meta, price); result.append(details, link); $('stock-search-results').append(result);"
new = "const researchLink=document.createElement('a');researchLink.textContent='Research stock';researchLink.href='#research/'+encodeURIComponent(stock.symbol);researchLink.className='research-link';details.append(title, meta, price); const actions=document.createElement('div');actions.className='research-actions';actions.append(researchLink,link);result.append(details,actions);$('stock-search-results').append(result);"
if old in script:
    path.write_text(script.replace(old, new), encoding='utf-8')
