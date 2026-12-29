"""Regression checks for bar alignment, initial values and breakout timing."""
import unittest
from datetime import date, timedelta
from math import sqrt

from tabs.chart.studies import chart_studies


def sample(count=60, step=1):
    rows = []
    for i in range(count):
        close = 200 + step * i
        rows.append(dict(time=(date(2024, 1, 1) + timedelta(days=i)).isoformat(),
                         open=close, high=close + .5, low=close - .5, close=close, volume=100))
    return rows


class ChartStudiesTests(unittest.TestCase):
    def test_warmup_and_alignment(self):
        first = dict(rsi=14, atr=13, adx=27, plusDI=14, minusDI=14,
                     macd=25, signal=33, histogram=33, dcHigh=19, bbLow=19,
                     supertrend=9, nexHigh=20, nexLow=20, relativeVolume=20)
        for count in (0, 1, 14, 18, 20, 27, 33, 50):
            result = chart_studies(sample(count), 'day')
            self.assertTrue(all(len(v) == count for v in result['studies'].values()))
            for key, start in first.items():
                indices = [i for i, x in enumerate(result['studies'][key]) if x is not None]
                self.assertEqual(indices, list(range(start, count)), key)
            self.assertEqual(len(result['indicators']['EMA20']), max(0, count - 19))

    def test_linear_closes_and_gap_range(self):
        values = chart_studies(sample(), 'day')['studies']
        self.assertAlmostEqual(values['bbHigh'][19], 209.5 + 2 * sqrt(33.25))
        self.assertAlmostEqual(values['bbLow'][19], 209.5 - 2 * sqrt(33.25))
        self.assertEqual(values['dcHigh'][19], 219.5)
        self.assertEqual(values['dcMid'][19], 209.5)
        self.assertEqual(values['nexHigh'][20], 219.5)
        self.assertEqual(values['dcHigh'][20], 220.5)
        self.assertAlmostEqual(values['atr'][13], (1 + 13 * 1.5) / 14)
        self.assertAlmostEqual(values['supertrend'][9], 209 + 3 * 1.45)
        self.assertFalse(values['rising'][9])
        self.assertTrue(values['rising'][-1])
        self.assertEqual(values['rsi'][-1], 100)
        self.assertAlmostEqual(values['adx'][27], 100)
        self.assertAlmostEqual(values['plusDI'][14], 100 / values['atr'][14])
        self.assertEqual(values['minusDI'][14], 0)
        self.assertAlmostEqual(values['macd'][25], 7)
        self.assertAlmostEqual(values['signal'][33], 7)
        self.assertAlmostEqual(values['histogram'][33], 0)

    def test_no_volume_or_movement(self):
        bars = sample(step=0)
        for bar in bars:
            bar.update(high=200, low=200, volume=0)
        result = chart_studies(bars, 'day')
        for key in ('adx', 'atr', 'plusDI', 'minusDI', 'histogram'):
            self.assertEqual(result['studies'][key][-1], 0)
        self.assertEqual(result['studies']['rsi'][-1], 50)
        self.assertIsNone(result['studies']['relativeVolume'][-1])
        self.assertEqual(result['breakouts'], [])

    def test_breakout_threshold_direction_and_repeat_suppression(self):
        for step, direction in [(1, 'up'), (-1, 'down')]:
            bars = sample(step=step)
            bars[49]['volume'] = 150
            bars[50]['volume'] = 200
            bars[52]['volume'] = 250
            result = chart_studies(bars, 'day')
            self.assertEqual(result['studies']['relativeVolume'][49], 1.5)
            self.assertEqual(result['breakouts'], [{'index': i, 'direction': direction} for i in (49, 52)])

    def test_all_three_conditions_are_required(self):
        bars = sample(50)
        bars[-1]['volume'] = 149
        self.assertEqual(chart_studies(bars, 'day')['breakouts'], [])
        bars[-1]['volume'] = 150
        bars[-2]['high'] = bars[-1]['close']  # Touching the boundary is insufficient.
        self.assertEqual(chart_studies(bars, 'day')['breakouts'], [])
        bars[-1].update(low=220, close=220)  # Below the range but EMA20 is still higher.
        self.assertEqual(chart_studies(bars, 'day')['breakouts'], [])

    def test_no_lookahead_and_provisional_aggregates(self):
        bars = sample()
        bars[49]['volume'] = 200
        short = chart_studies(bars[:50], 'day')
        full = chart_studies(bars, 'day')
        for key, values in short['studies'].items():
            self.assertEqual(values, full['studies'][key][:50], key)
        self.assertEqual(short['breakouts'], [{'index': 49, 'direction': 'up'}])
        for timeframe in ('week', 'month'):
            self.assertEqual(chart_studies(bars[:50], timeframe)['breakouts'], [])
            self.assertEqual(chart_studies(bars[:51], timeframe)['breakouts'], short['breakouts'])
