"""Schedule shared public NSE snapshots and post-close reports."""
import logging
import time
from datetime import datetime, time as exchange_time

from common.config import CONFIG
from common.history_status import EXTRA_TRADING_DATES, trading_day
from tabs.opportunities.opportunities import IST

SETTINGS = CONFIG.get('nse_updates', {})
SNAPSHOT_SECONDS = max(60, int(SETTINGS.get('market_snapshot_seconds', 60)))
REPORT_SECONDS = max(300, int(SETTINGS.get('daily_report_seconds', 300)))
IPO_SECONDS = max(300, int(SETTINGS.get('ipo_seconds', 600)))
SNAPSHOT_START = SETTINGS.get('snapshot_start', exchange_time(9, 15))
SNAPSHOT_END = SETTINGS.get('snapshot_end', exchange_time(15, 45))
REPORT_START = SETTINGS.get('report_start', exchange_time(15, 30))


def in_snapshot_window(now):
    day = now.date()
    if day in EXTRA_TRADING_DATES:
        # The local calendar records the date but may lack special-session hours.
        return SNAPSHOT_START <= now.time() <= exchange_time(21)
    return trading_day(day) and SNAPSHOT_START <= now.time() <= SNAPSHOT_END


def in_report_window(now):
    return trading_day(now.date()) and now.time() >= REPORT_START


def run_snapshots(stop):
    from tabs.market_leaders import market

    while not stop.is_set():
        started = time.monotonic()
        if in_snapshot_window(datetime.now(IST)):
            market.index_quotes()
            if not stop.is_set():
                try:
                    market.gainers()
                except ValueError as error:
                    logging.info('NSE gainers refresh: %s', error)
        stop.wait(max(1, SNAPSHOT_SECONDS - (time.monotonic() - started)))


def run_reports(stop):
    from tabs.chart.index_data import INDICES, index_history
    from tabs.ipo_calendar.ipo import get_ipos
    from tabs.market_leaders import market

    next_ipo = float('-inf')
    while not stop.is_set():
        now = datetime.now(IST)
        if in_report_window(now):
            market.market_caps()
            if not stop.is_set():
                try:
                    market.highs()
                except ValueError as error:
                    logging.info('NSE 52-week report refresh: %s', error)
            for index in INDICES:
                if stop.is_set():
                    break
                try:
                    index_history(index, expected_session=now.date().isoformat())
                except OSError as error:
                    logging.info('NSE %s close refresh: %s', index, error)
        if not stop.is_set() and trading_day(now.date()) and now.time() >= SNAPSHOT_START and time.monotonic() >= next_ipo:
            next_ipo = time.monotonic() + IPO_SECONDS
            get_ipos()
        stop.wait(REPORT_SECONDS)
