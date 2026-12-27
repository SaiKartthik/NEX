import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tabs.chart import chart_data
from tabs.chart.indicators import ema, sma


class ChartDataTests(unittest.TestCase):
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
