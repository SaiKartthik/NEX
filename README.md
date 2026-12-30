# NEX

### Navigate. Evaluate. Execute.

NEX is a Python-powered workspace for exploring Indian equities. It brings NSE market lists, historical screening, company research, charts, sector news and a stock-by-stock Deep Research view into one responsive web app.

> **Data note:** NEX presents research inputs and historical observations. It does not provide investment advice, guaranteed predictions or buy/sell recommendations. NSE and third-party sources may be delayed, incomplete or temporarily unavailable.

## At a glance

| Area | What it does |
| --- | --- |
| **Market Overview** | Displays NSE's published daily gainers list, with search, filters and CSV export. |
| **Opportunities** | Builds a historical screen from saved daily NSE equity reports. |
| **Stock research** | Shows available company metrics, peers, sector comparisons, deal information and links to Screener summaries. |
| **Deep Research** | Lets you fill up to five stock slots and inspect one selected stock's saved one-year daily movement at a time. |
| **Charts** | Displays available NSE daily candles and supported chart indicators. |
| **Sector News** | Groups news coverage and labels events and sentiment using transparent keyword rules. It does not use generative AI. |
| **IPO Calendar** | Displays current and upcoming issues from NSE when its feeds are available. |

## Start NEX

### Windows

Double-click `start.bat`, then open [http://127.0.0.1:8765](http://127.0.0.1:8765). The launcher uses `.runtime/python/` when the portable runtime is present; otherwise it uses Python from `PATH`.

### Linux, macOS or Termux

```sh
sh launch.sh
```

The launcher installs packages from `requirements.txt` and starts the server on port `9997`. To use another port:

```sh
sh launch.sh --port 8766
```

Open [http://127.0.0.1:9997](http://127.0.0.1:9997) (or the port you selected). Stop the server with `Ctrl+C`.

### Other Python installations

Use Python 3.11 or later, install dependencies, and start the app:

```sh
python -m pip install -r requirements.txt
python app.py --port 8765
```

The current server accepts `--port`; it binds to localhost. It does not accept `--host`. For LAN or public access, place NEX behind a correctly configured reverse proxy or tunnel and protect access appropriately. NEX itself has no user accounts.

## Deep Research

1. Open **Deep Research**.
2. Search by NSE symbol or company name and choose a result to fill the selected slot.
3. Fill up to five slots. Select a filled slot to make it the only stock shown in the detail view.
4. Use **Refresh stock data** to reload its summary from saved SQLite history.

Deep Research reads the saved data for the selected stock. **Refresh stock data** reloads the stock and the current history status. Coverage can be partial while the background worker fills missing reports.

The movement view counts advances, dips and unchanged closes against the previous saved NSE session. It shows coverage, a daily pictograph grouped by month, a distribution of daily percentage changes, and monthly returns. Prices use exchange closes without split or dividend adjustments.

The `[deep_research]` section of `config.toml` controls the daily lookback (five calendar years), the monthly return window (60 months), the default interval sizing mode (`manual` or `auto`), the initial manual interval count (5), and the search window for a baseline close (14 days). Restart NEX after editing the configuration.

## Nex-Stock show

Open **Nex-Stock show** to scan the latest saved NSE EQ session. The first scan indexes the Bhavcopies in SQLite. Select a stock to inspect the technical inputs, the eight-factor score breakdown, and an estimated long paper trade plan. Unavailable inputs earn no points and reduce the displayed coverage. A score ranks setups and does not estimate the chance of profit.

The scanner uses raw exchange OHLCV, EMA, Wilder RSI/ADX/ATR, and MACD. Relative strength compares 20-session price returns against benchmarks on matching dates. The shared worker obtains recent official NSE index and delivery files and public corporate announcements. Historical sector comparisons require dated sector classifications. The planner uses the signal-day high, earlier resistance, ATR buffers, and the cost and risk assumptions in `[stock_show.portfolio]`. The browser-only paper ledger never sends orders.

The historical replay evaluates completed sessions, checks for a next-session trigger or gap rejection, and applies modeled costs and conservative stop-first handling when a daily candle could reach both the stop and target. Single-stock replays support up to five years of locally indexed reports. Market replays use the EQ universe observed in the saved reports for each date, including delisted names when those reports are available. Market replays are limited to 90 saved sessions per request. Results include a chronological development/holdout split and fixed-rule quarterly forward slices. Market results describe individual setups, so overlapping trades do not produce a portfolio drawdown. Exchange notes and verified intraday data are needed to resolve fills a daily bar cannot establish.

Daily equity and benchmark prices are stored in `Database/equity-history.sqlite3`. NEX imports both legacy equity databases at startup and leaves the originals available as backups. Supply additional official NSE Bhavcopy CSVs under `data/stock_show/raw/` for longer history. Keep their exchange filenames. Optional CSVs in `data/stock_show/` extend the analysis:

| File | Columns |
| --- | --- |
| `indices.csv` | `date,index,close` |
| `sectors.csv` | `date,symbol,sector,sector_index` |
| `delivery.csv` | `date,symbol,delivery_percent,delivery_quantity` |
| `corporate_actions.csv` | `date,symbol,price_factor,volume_factor` |
| `execution_limits.csv` | `date,symbol,reason` |
| `intraday.csv` | `symbol,timestamp,interval_minutes,open,high,low,close,volume` |
| `events.csv` | `symbol,published_at,event_date,category,summary,sentiment,relevance,source_url,verified` |
| `fundamentals.csv`, `ownership.csv`, `deals.csv` | `date,symbol,summary,source_url` |

Use `YYYY-MM-DD` for CSV dates and include a UTC offset on timestamps. Corporate-action factors are backward multipliers for sessions before the effective date. Raw quotes remain intact. Execution constraints mark sessions as uncertain for replay. Intraday rows use bar-end timestamps and a 5, 15, or 30 minute interval. Supply supplemental reports from an authorized source.

## Opportunities and saved history

Open **Opportunities** to see the default five-calendar-year screen. Choose an ending date in `DD-MM-YYYY` and select **Analyze** to run it again. Choose **Custom trading days** to screen 2 to 1,260 sessions. The custom count defaults to 21. The screen can filter by market capitalization and ranks qualifying stocks and sectors by the configured rules. A partial result uses the saved sessions inside the requested period.

One server thread checks the five-year equity history on startup and every five minutes by default. It reuses recent CSVs under `data/` and fills missing sessions from the current and legacy NSE archives. It retains a recent CSV cache and writes the daily file count to `runtime_vars.txt` alongside the separate `NSE_HISTORY_LAST_FIVE_YEARS_COMPLETE` coverage flag. Both tabs read these values and show partial results while reports are missing. The latest saved session date stays visible.

The worker interval and NSE calendar overrides are in `[history_worker]` in `config.toml`. Update `closed_dates` and `extra_trading_dates` from the applicable NSE Capital Market circulars when the schedule changes.

The decision worksheet stores a thesis, holding period, price scenarios and risks in the current browser's local storage. It is a place to record assumptions, not a forecast or shared account database.

### Retention defaults

| Data | Default policy | Cleanup behavior |
| --- | --- | --- |
| Daily NSE CSV files in `data/` | 60 days; maximum 400 files | Expired files are pruned; oldest saved files are removed when over the count limit. |
| SQLite daily sessions | Five calendar years plus a 45-day baseline buffer | Equity rows expire by trading date. |
| JSON snapshots under `Database/` | 10 days; maximum 30 files | Pruned at startup and when snapshots are saved or accessed. |

Edit the commented `config.toml` to change the Opportunities defaults, thresholds, result limits, timeouts and retention values. Restart NEX after editing. SQLite and CSV history are shared by users of the same server; worksheet content remains per browser.

## Faster public hosting

NEX serves compressed dashboard HTML and uses an ETag so a browser or shared cache can revalidate before reusing the page. The `Server-Timing: nex` response header reports application time for the document. Public first-byte time also includes the connection and any tunnel or proxy delay.

For Cloudflare, respect the origin cache headers for the dashboard and keep `/api/` uncached. Remove any rule that overrides the homepage with a fixed edge or browser TTL. Purge the homepage once after deploying this change if the old caching rule is still serving it.

Add public hostnames under `[public_hosts]` in `config.toml`. Each configured hostname serves its own canonical homepage URL, `/robots.txt`, and `/sitemap.xml`. In Google Search Console, verify the public hostname, submit its sitemap, and request indexing from URL Inspection. If Cloudflare manages `robots.txt`, check the published version for the sitemap reference and submit the sitemap URL directly in Search Console.

## Data sources and interpretation

- **Market Overview:** NSE's published top-gainers endpoint. The source list is limited to the categories and rows NSE publishes; it is not a full-market ranking. The displayed session timestamp is from the source and can be earlier than today.
- **52-week highs:** NEX fetches the latest available NSE adjusted high/low CSV. Price and volume are taken from a saved daily report when the matching date is available.
- **Stock directory:** NSE's official equity directory, cached locally. A price is shown only when the symbol is present in the saved market-leaders snapshot.
- **Company research:** Public Screener pages. Screener's own AI summaries are linked where available; NEX does not reproduce protected summaries or generate replacement text. Bulk/block-deal information is sourced separately from NSE.
- **Charts:** Daily OHLCV data from saved NSE Bhavcopy reports. Intraday timeframes are not available from this source.
- **Sector News:** `gnews` search results and the `fin-news` CNBC feed. NEX clusters similar headlines and uses keyword rules for sector/event classification and indicative sentiment. Coverage is partial; reported associations with market movement do not prove causation.
- **IPO Calendar:** NSE issue feeds. Availability and completeness depend on the upstream service.

NSE website endpoints are not a contracted developer feed. Their structure, access rules and availability can change. Check source links and timestamps before relying on a figure, and confirm data display and redistribution rights before public deployment.

## PWA and themes

NEX can be installed from a compatible browser as a Progressive Web App. Use HTTPS when installing from another device; localhost is treated as a secure context on the same device. The cached app shell can open offline, but live feeds and server-backed research still require the NEX server and a network connection. Light and dark theme preferences are saved in that browser.

## Project layout

```text
app.py                 Python HTTP server and route assembly
common/                Shared shell, navigation, styles and PWA assets
tabs/                  Feature-specific panels, scripts, styles and Python modules
data/                  Saved NSE daily CSV reports
Database/              SQLite history and cached JSON snapshots
config.toml            Commented Opportunities settings
requirements.txt       Python dependencies
launch.sh              Linux, macOS and Termux launcher
start.bat              Windows launcher
```

The browser UI uses plain HTML, CSS and JavaScript. There is no Node.js or React build step.

## Dependencies and checks

Install all Python dependencies with:

```sh
python -m pip install -r requirements.txt
```

The project test suite can be run with:

```sh
python -m unittest discover -s tests -v
```

Feed availability is external and is not guaranteed by a passing local test run. Restart the Python server after backend changes.

## Change history convention

When creating commits, use `{v1.0} Short heading` as the subject, for example:

```text
{v1.0} Document Deep Research
```
