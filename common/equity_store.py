"""Shared daily NSE equity history and one-time import of legacy databases."""
import sqlite3
from contextlib import closing

from common.paths import DATA

DB = DATA / 'equity-history.sqlite3'
SCHEMA = """
CREATE TABLE IF NOT EXISTS daily (
 day TEXT NOT NULL, symbol TEXT NOT NULL, name TEXT, isin TEXT,
 open REAL, high REAL, low REAL, close REAL NOT NULL, previous REAL,
 volume REAL, turnover REAL, PRIMARY KEY (day,symbol)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS daily_symbol ON daily(symbol,day);
CREATE TABLE IF NOT EXISTS reports (day TEXT PRIMARY KEY, fingerprint TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS migrations (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS index_candles (
 symbol TEXT NOT NULL, day TEXT NOT NULL, open REAL NOT NULL, high REAL NOT NULL,
 low REAL NOT NULL, close REAL NOT NULL, volume REAL NOT NULL, PRIMARY KEY (symbol,day)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS index_windows (
 symbol TEXT PRIMARY KEY, window_start TEXT NOT NULL, refreshed_at REAL NOT NULL
);
CREATE VIEW IF NOT EXISTS prices AS
 SELECT day AS date, symbol, 'EQ' AS series, close, volume, turnover FROM daily;
"""


def initialize():
    """Copy legacy records atomically. Keep both original files available for recovery."""
    DB.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB, timeout=60, uri=True)) as db:
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript(SCHEMA)
        legacy = (
            ('stock', DB.parent / 'stock-show.sqlite3', (
                'INSERT OR IGNORE INTO daily SELECT * FROM stock.daily',
                'INSERT OR IGNORE INTO reports SELECT * FROM stock.reports',
            )),
            ('market', DB.parent / 'market-history.sqlite3', (
                """INSERT OR IGNORE INTO daily (day,symbol,name,isin,close,volume,turnover)
                   SELECT date,symbol,symbol,'',close,volume,turnover FROM market.prices WHERE series='EQ'""",
            )),
        )
        for name, path, statements in legacy:
            if not path.is_file() or db.execute('SELECT 1 FROM migrations WHERE name=?', (name,)).fetchone():
                continue
            db.execute(f'ATTACH DATABASE ? AS {name}', (path.resolve().as_uri() + '?mode=ro',))
            with db:
                db.execute('BEGIN IMMEDIATE')
                if not db.execute('SELECT 1 FROM migrations WHERE name=?', (name,)).fetchone():
                    for statement in statements:
                        db.execute(statement)
                    db.execute('INSERT INTO migrations VALUES (?)', (name,))
            db.execute(f'DETACH DATABASE {name}')
