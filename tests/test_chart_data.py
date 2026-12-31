import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tabs.chart import chart_data
from tabs.chart.indicators import ema, sma


class ChartDataTests(unittest.TestCase):
    def test_price_ranges_use_dated_closes_and_skip_uncovered_periods(self):
        values = [('2019-02-28', 100), ('2023-02-28', 160),
                  ('2024-01-29', 200), ('2024-02-29', 220)]
        ranges = chart_data.price_ranges([{'time': day, 'close': close} for day, close in values])
        self.assertEqual(ranges['60']['from'], '2019-02-28')
        self.assertEqual(ranges['12']['from'], '2023-02-28')
        self.assertAlmostEqual(ranges['1']['change'], 10)
        self.assertNotIn('6', ranges)
        self.assertNotIn('120', ranges)
        self.assertEqual(ranges['max']['to'], '2024-02-29')

    def test_short_ranges_use_saved_closes_across_non_trading_days(self):
        values = [('2026-12-18', 100), ('2026-12-24', 110), ('2026-12-28', 121)]
        bars = [{'time': day, 'close': close} for day, close in values]
        ranges = chart_data.price_ranges(bars)
        self.assertEqual(ranges['day']['from'], '2026-12-24')
        self.assertAlmostEqual(ranges['day']['change'], 10)
        self.assertEqual(ranges['week']['from'], '2026-12-18')
        self.assertAlmostEqual(ranges['week']['change'], 21)
        self.assertNotIn('week', chart_data.price_ranges(bars[1:]))

    def test_moving_averages_seed_and_warmup(self):
        self.assertEqual(sma([1, 2, 3, 4, 5], 3), [None, None, 2, 3, 4])
        self.assertEqual(ema([1, 2, 3, 4, 5], 3), [None, None, 2, 3, 4])
        self.assertEqual(ema([1, 2], 3), [None, None])
        with self.assertRaises(ValueError):
            sma([1], 0)

    def test_daily_and_weekly_ohlcv(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(chart_data, 'CSV_DIR', Path(folder)):
            for day, opening, high, low, close, volume in [
                ('2020-01-06', 10, 13, 9, 12, 100),
                ('2020-01-07', 12, 15, 11, 14, 200),
            ]:
                path = Path(folder) / f'BhavCopy_NSE_CM_0_0_0_{day.replace("-", "")}_F_0000.csv'
                path.write_text('TradDt,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,TtlTradgVol\n'
                                f'{day},TEST,EQ,{opening},{high},{low},{close},{volume}\n')
            daily = chart_data.candles('TEST')
            self.assertEqual(len(daily), 2)
            self.assertEqual(chart_data.candles('TEST', 'week'), [
                {'time': '2020-01-06', 'open': 10, 'high': 15, 'low': 9, 'close': 14, 'volume': 300}])
            with self.assertRaises(ValueError):
                chart_data.candles('../TEST')
