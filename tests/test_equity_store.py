import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from common import equity_store


class EquityStoreTests(unittest.TestCase):
    def test_migration_keeps_full_candles_and_close_only_history(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            stock = root / 'stock-show.sqlite3'
            market = root / 'market-history.sqlite3'
            target = root / 'equity-history.sqlite3'
            with closing(sqlite3.connect(stock)) as db, db:
                db.executescript(equity_store.SCHEMA)
                db.execute("INSERT INTO daily VALUES ('2022-01-03','ABC','ABC Ltd','ISIN',10,12,9,11,10,100,1100)")
                db.execute("INSERT INTO reports VALUES ('2022-01-03','original')")
            with closing(sqlite3.connect(market)) as db, db:
                db.execute('CREATE TABLE prices(date, symbol, series, close, volume, turnover)')
                db.executemany('INSERT INTO prices VALUES (?,?,?,?,?,?)', [
                    ('2022-01-03', 'ABC', 'EQ', 11, 100, 1100),
                    ('2022-01-04', 'ABC', 'EQ', 12, 150, 1800),
                ])
            with patch.object(equity_store, 'DB', target):
                equity_store.initialize()
                equity_store.initialize()
            with closing(sqlite3.connect(target)) as db:
                self.assertEqual(db.execute('SELECT day, open, close FROM daily ORDER BY day').fetchall(),
                                 [('2022-01-03', 10, 11), ('2022-01-04', None, 12)])
                self.assertEqual(db.execute('SELECT * FROM reports').fetchall(), [('2022-01-03', 'original')])
            self.assertTrue(stock.is_file())
            self.assertTrue(market.is_file())
