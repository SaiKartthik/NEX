# NEX

Navigate. Evaluate. Execute.

NSE gainers, IPOs and company research. Python server with plain HTML/CSS/JavaScript. No Node.js or React. Market/IPO features use Python's standard library; Screener research uses Beautiful Soup. No AI API key is needed for links to Screener's own AI summaries.

## Run

On this computer, double-click `start.bat`, then open http://127.0.0.1:8765. A portable Python runtime is in `.runtime/python/`.

Elsewhere, install Python 3.11+ and run `python app.py`. Optional: `python app.py --port 8766`. The server binds only to this computer. Stop with Ctrl+C.

To share NEX on your local network, run `python app.py --host 0.0.0.0 --port 9997` and open `http://<server-local-ip>:9997` on another device on the same network. Allow inbound TCP port 9997 on the host's private-network firewall if needed. NEX has no login, so devices that can reach the port can use the app. Personal worksheets remain in each browser. PWA installation from another device requires HTTPS.

On Linux, macOS or Termux, run `sh launch.sh`. It installs the required Python package and starts NEX at http://127.0.0.1:9997. Pass an argument to override the port (for example, `sh launch.sh --port 8766`).

To install on the same Android phone running Termux, open http://127.0.0.1:9997 in Chrome and tap **Install NEX** when offered, or use the browser's **Add to Home screen** menu. On iPhone, open the app in Safari and use **Share → Add to Home Screen**. Installation requires a secure context: localhost works on the same device; accessing another device's IP address requires HTTPS. The app shell can open offline, but live market, IPO and research requests still need the local Python server and network access. Restart `launch.sh` after installing when you want current data.

Use the **Dark mode / Light mode** button at the top of the app to switch themes. NEX follows your device's theme until you choose one; your choice is saved in that browser or installed app.

## Data

- Top gainers: NSE website's `/api/live-analysis-variations?index=gainers` endpoint. All securities, Nifty 50, Bank Nifty, Nifty Next 50 and F&O categories; up to 20 published gainers per category. This is not a full-market screener. Daily gain is calculated from last price versus previous close. Volume and traded-value units are retained from NSE. Search and filters apply to the returned list only.
- The exchange timestamp is displayed verbatim as IST. The latest session can precede today on weekends, holidays or delayed updates. No tick-by-tick or guaranteed real-time claim.
- Refresh requests are limited to once per minute. The last successful snapshot is saved under `data/`. Failed refreshes show an explicit warning and the saved snapshot, if available. Nothing is fabricated.
- Your source: https://www.nseindia.in/market-data/52-week-high-equity-market . Its direct JSON feed returned access denied during setup. This view uses the NSE CSV you download from that page. Choose the date displayed on NSE and import the file. The imported list stays in the browser tab only. It is separate from top daily gainers. CSV column mapping supports Symbol, Series, LTP, %chng and common high-price headings; missing optional fields appear as dashes.
- CSV export includes the visible rows and their source timestamp.
- Stock search: search company names or symbols across NSE's official equity directory (`EQUITY_L.csv`), cached for 24 hours. Results include company name, symbol, series, ISIN and an NSE quote link. Only stocks present in the saved gainers snapshot show a price, with its timestamp; this is not a separate live quote feed. The NSE autocomplete and quote endpoints denied requests during implementation. Search returns the first 30 matches and reports the full match count.
- Older running servers may return HTTP 404 for the new search route while already serving the updated page. The browser then searches a bundled copy of the official company directory and displays its download date. To refresh that compatibility snapshot, first run a successful search against the updated server, then run `python scripts/update_search_snapshot.py`. Restarting Python after backend updates enables the normal search API.
- Full-universe opportunity screening uses separately imported daily EQ reports, described below. The top-gainers feed remains a limited published list.

## Opportunities and decision worksheet

Open **Opportunities**, enter an ending date in DD-MM-YYYY and a trading-day count from 2 to 100, then select **Analyze**. NEX saves individual NSE daily equity CSVs under `Database/` and indexes equity rows in SQLite under `data/`. The screen shows the requested count, latest session used and download errors. Downloads run in bounded batches and reuse saved files when retried.

NSE CSVs and indexed SQLite sessions are retained for up to 30 days from when they were saved or imported, with a maximum of 100 files and 100 trading sessions respectively. Cleanup runs at server startup and during analysis, removing the oldest first. SQLite is compacted after records are removed. Other files in `Database/` are not managed. Historical trading dates can be reimported if the NSE source is available.

The generated JSON snapshots in `data/` and `data/research/` share a 30-file cap and expire 10 days after the last successful write. NEX prunes them on startup and when saving a snapshot, and discards expired files when accessed. This covers market gainers, the company directory, IPO feeds, deals, research and Opportunities reference data.

The screen compares the first and last closing prices in the selected period and filters for positive returns and at least ₹1 crore average daily traded value. A period of 21 trading days contains 20 return intervals. A weekend or holiday uses the latest available preceding session.

The decision worksheet saves your symbol, intended holding period, bear/base/bull prices, thesis and disconfirming risks in that browser's local storage. It does not automatically sync between devices or compute predictions. Prices are not adjusted for splits or dividends, and the app does not yet have a validated forecast or historical backtest. Historical prices, corporate actions, point-in-time financial statements, benchmark prices, trading costs and delisted stocks are needed before a model result should guide a purchase.

## Current & upcoming IPOs

Select **IPO Calendar** in the sidebar. The app requests NSE current-issue and upcoming-issue feeds, limits refreshes to once a minute and saves successful snapshots. IPOs are classified by their published offer dates using Indian Standard Time. Closed issues are excluded and missing dates appear separately as **Dates to confirm**. A current issue's dates include today; this does not guarantee that the bidding window is open at the moment.

The IPO table includes **Issue size (shares)** from NSE's `issueSize` field and a separate **Security type** column (for example Equity or SME). Issue size is a share count, not a rupee value. CSV imports accept Issue Size, Issue Size (Shares), Shares Offered, Offered/Reserved and Security Type headings. Missing values appear as **Not supplied**.

Live retrieval through the Python app was verified with four upcoming issues on 26 December 2026. Direct shell requests returned HTTP 403, so access can vary by client and over time. Feed failures are reported as unavailable, rather than claiming there are no IPOs. As a fallback, download a CSV from the linked NSE page and use **Import an NSE IPO CSV**. Supported fields include Company Name, Issue Start Date, Issue End Date, Price Band and Lot Size; optional missing fields are marked **Not supplied**. Imported data remains in the tab and is replaced by the next successful refresh. Saved automatic snapshots retain their retrieval time and show warnings on feed failures.

Restart the Python server after backend changes so the `/api/ipos` routes are available.

## Stock research from Screener

Select **Stock research** in the sidebar, enter an NSE symbol/company name or a Screener company link, then choose the matching company. The market search results also have a **Research stock** link. Example: http://127.0.0.1:8765/#research/VBL . Consolidated statements are requested first; a missing consolidated page falls back to standalone, labelled in the UI. Public company data is cached for 10 minutes; explicit refresh has a one-minute minimum interval. Failures retain the saved timestamp and display a warning.

Research includes market cap in ₹ crore, ratios, Screener's displayed industry peers, financial peer rankings, source-linked sector benchmarks when verified through index membership, and recent transcript/presentation/recording links. Sector comparisons use source-reported daily and one-year price changes; excess return is computed only when source quote dates match. Dividends are not included. Peer rankings use the displayed sample, including the target, not the whole industry; valid sample sizes are shown for each metric. VBL's source says no strong listed competitors were found, so its displayed peers should not be treated as close competitors.

The **analytics score** is an NEX financial-quality heuristic, not a Screener score: ROCE/30 capped at 1 ×25; ROE/25 capped at 1 ×20; three-year sales CAGR/20 capped at 1 ×20; three-year profit CAGR/20 capped at 1 ×20; and clamp(1 − debt/equity/2, 0, 1) ×15. Negative component contributions floor at zero. Debt/equity is borrowings divided by equity capital plus reserves from the latest balance-sheet column. Missing inputs are excluded and remaining weights rescaled, with coverage shown. No aggregate is shown below 60% coverage or for financial-sector industries, where this model is unsuitable. This is not a validated investment or valuation model.

**AI summaries** link directly to Screener's published Concall Summary pages, as requested; Screener may require sign-in or a subscription. The app does not access protected summary contents or generate substitute AI text. Transcript links point to their original filings. No meeting audio is downloaded.

Bulk/block deals are a supplementary **NSE** source because they are not listed on the public Screener company page. **Load NSE deals** checks only the latest session provided by NSE's large-deal snapshot, states its date and links to NSE history. No matching disclosures in that session does not mean there were no earlier deals. The historical endpoints returned service-unavailable errors during implementation; a 30-day deal history is not claimed.

On this computer dependencies are installed under `.runtime/packages`. To set up research again with portable Python, run `.runtime\python\python.exe scripts/setup_research.py`; it downloads pure-Python wheels from PyPI and checks their published checksums. With a regular Python installation use `python -m pip install -r requirements.txt`. Public website layouts can change; parse failures are reported rather than filled with invented values. Review data-use permissions before public deployment.

NSE website endpoints are not a contracted developer feed and can change or deny requests. Use a licensed provider and confirm display/redistribution rights before public deployment.

## Sector News

Install the news dependencies with `python -m pip install -r requirements-sector-news.txt` using the Python that starts NEX. Select **Sector News**, choose India or Global coverage, set a date range of up to 91 days, and optionally choose a sector or enter an NSE symbol. **Related news** in Stock Research fills in the stock symbol.

Google News RSS search through `gnews` provides dated search results. The CNBC feed through `fin-news` provides recent headlines. These feeds supply partial coverage, and some publisher links go through Google News. NEX groups similar headlines with TF-IDF cosine similarity, keeps the original source links and timestamps, and uses keyword rules to report indicative sentiment, companies, event types and an explicit event date when available.

The market comparison uses trading reports saved by Opportunities. It compares matched shares and published coverage, shows the saved sessions used, and reports Pearson correlation only with at least five matched sessions and varying observations. The comparison uses current sector membership and reports associations without attributing price moves to articles.

## Verification

Use `{v1.0} Short heading` for commit subjects. For example, `{v1.0} Update opportunity screening`.

Each folder under `tabs/` contains its panel, browser script, styles, and Python logic. The shared page shell, navigation, styles, icons, and PWA files are under `common/`. Start NEX through the root `app.py` as usual. The server assembles the dashboard and serves the same public URLs. Local history and saved feed files are stored in `data/`.

Run `.runtime\python\python.exe -m unittest discover -s tests -v` (or `python -m unittest discover -s tests -v`). Tests cover ranking, malformed responses, CSV normalization and unavailable-feed fallback. Live feed availability is checked separately.
