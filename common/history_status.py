"""Maintain one background download and coverage status for both history tabs."""
import logging
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from tempfile import NamedTemporaryFile
from pathlib import Path

from common.config import CONFIG
from common.paths import ROOT
from tabs.opportunities import opportunities

STATUS_FILE = ROOT / 'runtime_vars.txt'
SETTINGS = CONFIG.get('history_worker', {})
CLOSED_DATES = set(SETTINGS.get('closed_dates', []))
EXTRA_TRADING_DATES = set(SETTINGS.get('extra_trading_dates', []))
COMPLETE_KEY = 'NSE_HISTORY_LAST_FIVE_YEARS_COMPLETE'


def trading_day(day):
    return day in EXTRA_TRADING_DATES or (day.weekday() < 5 and day not in CLOSED_DATES)


def analysis_start(end, sessions):
    """Bound a partial Opportunities result to the selected trading window."""
    for offset in range(end.toordinal()):
        day = end - timedelta(days=offset)
        if trading_day(day):
            sessions -= 1
            if not sessions:
                return day
    return date.min


def target_report_days(end):
    """Use trading dates for the CSV target and keep the calendar-day check separate."""
    target = SETTINGS.get('trading_reports_target', 365)
    if type(target) is not int or not 1 <= target <= opportunities.MAX_CSV_FILES:
        raise ValueError('history_worker.trading_reports_target must fit within opportunities.retention.csv_files')
    start = analysis_start(end, target)
    return {day for offset in range((end - start).days + 1)
            if trading_day(day := end - timedelta(days=offset))}


def scheduled_days(start, end):
    """Use dated benchmark sessions where the archive covers the calendar."""
    days = {day for offset in range((end - start).days + 1)
            if trading_day(day := end - timedelta(days=offset))}
    if not opportunities.DB.is_file():
        return days
    uri = opportunities.DB.resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute('BEGIN')
        window = db.execute("SELECT window_start FROM index_windows WHERE symbol='NIFTY50'").fetchone()
        if not window:
            return days
        first = max(start, date.fromisoformat(window[0]))
        last = db.execute("SELECT MAX(day) FROM index_candles WHERE symbol='NIFTY50'").fetchone()[0]
        if not last:
            return days
        last = min(end, date.fromisoformat(last))
        benchmark = {date.fromisoformat(row[0]) for row in db.execute(
            "SELECT day FROM index_candles WHERE symbol='NIFTY50' AND day BETWEEN ? AND ?",
            (first.isoformat(), last.isoformat()))}
    return {day for day in days if not first <= day <= last} | benchmark | {
        day for day in EXTRA_TRADING_DATES if start <= day <= end}


def coverage(end):
    start = opportunities.historical_start(end)
    expected = {day.isoformat() for day in scheduled_days(start, end)}
    with closing(sqlite3.connect(opportunities.DB.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        saved = {row[0] for row in db.execute(
            'SELECT DISTINCT date FROM prices WHERE date BETWEEN ? AND ? AND series = ?',
            (start.isoformat(), end.isoformat(), 'EQ'))}
    missing = sorted(expected - saved)
    target_days = target_report_days(end)
    missing_csv = sorted(day.isoformat() for day in target_days
                         if not (opportunities.CSV_DIR / opportunities.report_filename(day)).is_file())
    return {
        COMPLETE_KEY: int(not missing),
        'WINDOW_END': end.isoformat(),
        'EXPECTED_SESSIONS': len(expected),
        'SAVED_SESSIONS': len(expected & saved),
        'LATEST_SAVED_SESSION': max(saved, default=''),
        'MISSING_SESSION_DATES': ','.join(missing),
        'NSE_DAILY_REPORT_TARGET_COMPLETE': int(not missing_csv),
        'DAILY_REPORT_FILES_TARGET': len(target_days),
        'DAILY_REPORT_FILES_SAVED': len(target_days) - len(missing_csv),
        'MISSING_DAILY_REPORT_FILE_DATES': ','.join(missing_csv),
        'CHECKED_AT_IST': datetime.now(opportunities.IST).isoformat(timespec='seconds'),
    }


def write_status(values):
    """Publish the flag and its evidence together so readers see one snapshot."""
    with NamedTemporaryFile('w', encoding='utf-8', dir=STATUS_FILE.parent, delete=False) as file:
        path = Path(file.name)
        try:
            for key, value in values.items():
                file.write(f'{key}={value}\n')
            file.close()
            path.replace(STATUS_FILE)
        finally:
            file.close()
            path.unlink(missing_ok=True)


def read_status():
    try:
        values = dict(line.split('=', 1) for line in STATUS_FILE.read_text(encoding='utf-8').splitlines())
        if values['WINDOW_END'] != datetime.now(opportunities.IST).date().isoformat():
            raise ValueError('Old history status')
        return {
            'complete': values[COMPLETE_KEY] == '1',
            'availableSessions': int(values['SAVED_SESSIONS']),
            'expectedSessions': int(values['EXPECTED_SESSIONS']),
            'missingDates': list(filter(None, values['MISSING_SESSION_DATES'].split(','))),
            'filesTarget': int(values['DAILY_REPORT_FILES_TARGET']),
            'filesSaved': int(values['DAILY_REPORT_FILES_SAVED']),
            'filesComplete': values['NSE_DAILY_REPORT_TARGET_COMPLETE'] == '1',
            'latestSavedSession': values['LATEST_SAVED_SESSION'] or None,
            'checkedAt': values['CHECKED_AT_IST'],
        }
    except (OSError, KeyError, ValueError):
        return {'complete': False, 'checking': True, 'missingDates': []}


def initialize():
    # WAL lets the worker commit new reports while requests hold read snapshots.
    opportunities.DB.parent.mkdir(parents=True, exist_ok=True)
    from common.equity_store import initialize as initialize_equities
    initialize_equities()
    write_status(coverage(datetime.now(opportunities.IST).date()))


def run(stop):
    """Periodically fill missing scheduled reports without making browsers wait."""
    from tabs.deep_research.research import history_period, research_setting
    from tabs.stock_show.sources import refresh as refresh_stock_show
    from tabs.stock_show.service import capture_daily_scores

    interval_seconds = max(1, int(SETTINGS.get('check_interval_seconds', 300)))
    while not stop.is_set():
        try:
            start, end, month_starts = history_period()
            padding = research_setting('baseline_padding_days', 14, 1, 31)
            target_days = target_report_days(end)
            earliest = min(min(target_days), opportunities.historical_start(end), month_starts[0],
                           start - timedelta(days=padding))
            days = scheduled_days(earliest, end) | target_days
            opportunities.prune_sqlite_history()
            write_status(coverage(end))
            _, warning, _ = opportunities.sync_history(end, None, start=earliest, scheduled_days=days,
                                                       required_csv_days=target_days)
            if warning:
                logging.warning('NSE history worker: %s', warning)
            write_status(coverage(end))
            refresh_stock_show(stop)
            if not stop.is_set():
                try:
                    capture_daily_scores()
                except (OSError, sqlite3.Error, ValueError):
                    logging.exception('NEX could not record daily stock scores')
        except (OSError, sqlite3.Error, ValueError):
            logging.exception('NSE history worker could not update coverage')
            try:
                write_status({COMPLETE_KEY: 0})
            except OSError:
                logging.exception('Could not write runtime_vars.txt')
        stop.wait(interval_seconds)
