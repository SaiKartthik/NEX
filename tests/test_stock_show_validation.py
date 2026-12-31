import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

from tabs.stock_show import history, regimes, service, validation


class StockShowValidationTests(unittest.TestCase):
    def test_candidate_requires_complete_recent_data_and_benchmark_confirmation(self):
        score = {'points': validation.MIN_SCORE, 'coverage': validation.MIN_COVERAGE}
        stock = {'abnormal': False, 'missingRecentCandles': 0, 'sessions': 56,
                 'turnover': validation.MIN_TURNOVER, 'relativeNifty': 1, 'strategies': ['Breakout'],
                 'plan': {'valid': True, 'entry': 110, 'stop': 92}, 'score': score}
        self.assertEqual(validation.candidates(stock)['long'][2:], (110, 92))
        self.assertEqual(validation.candidates({**stock, 'missingRecentCandles': 1}), {})
        self.assertEqual(validation.candidates({**stock, 'relativeNifty': None}), {})
        below_coverage = {**score, 'coverage': validation.MIN_COVERAGE - 1}
        self.assertEqual(validation.candidates({**stock, 'score': below_coverage}), {})

    def test_bearish_candidate_requires_relative_weakness_and_support_break(self):
        score = {'points': validation.MIN_SCORE, 'coverage': validation.MIN_COVERAGE}
        stock = {'abnormal': False, 'missingRecentCandles': 0, 'sessions': 56,
                 'turnover': validation.MIN_TURNOVER, 'relativeNifty': -1, 'strategies': [],
                 'support': 110, 'price': 109, 'low': 108, 'high': 114, 'change': -1}
        with patch.object(validation.engine, 'short_watch', return_value={'score': score}):
            self.assertEqual(validation.candidates(stock)['short'][2:], (108, 114))
            self.assertEqual(validation.candidates({**stock, 'price': 111}), {})
            self.assertEqual(validation.candidates({**stock, 'relativeNifty': 1}), {})

    def test_grade_requires_sample_positive_net_return_and_benchmark_edge(self):
        with patch.object(validation, 'MIN_OBSERVATIONS', 2):
            self.assertEqual(validation.summarize([1], [0])['rating'], 'Insufficient evidence')
            self.assertEqual(validation.summarize([-1, -2], [-3, -3])['rating'], 'No measured edge')
            self.assertEqual(validation.summarize([1, 2], [2, 2])['rating'], 'No measured edge')
            self.assertEqual(validation.summarize([1, 2], [0, 1])['rating'], 'Positive historical edge')

    def test_signals_wait_for_missing_post_close_report(self):
        previous, today = date(2026, 12, 30), date(2026, 12, 31)
        before = datetime(2026, 12, 31, 10, tzinfo=history.IST)
        after = before.replace(hour=18)
        with patch.object(service, 'scheduled_days',
                          side_effect=lambda start, end: {day for day in (previous, today) if start <= day <= end}):
            self.assertTrue(service.signal_freshness(previous.isoformat(), now=before)['current'])
            self.assertFalse(service.signal_freshness(previous.isoformat(), now=after)['current'])
            self.assertTrue(service.signal_freshness(today.isoformat(), now=after)['current'])

    def test_audit_only_scores_holdout_signals_before_next_session(self):
        dates = [(date(2026, 1, 1) + timedelta(days=offset)).isoformat() for offset in range(59)]
        rows = [{'day': day, 'isin': 'same', 'open': 100, 'close': 101,
                 'high': 102, 'low': 99, 'volume': 100} for day in dates]
        seen = []

        def evaluate(context):
            seen.append(context[-1]['day'])
            return {}

        with patch.object(validation, 'candidates', return_value={'long': None}):
            result = validation.directional_audit(
                rows, evaluate, dates, split=dates[55], until=dates[-1],
                restricted={dates[-1]}, corporate_actions={},
                benchmark={dates[56]: {'trend': 'Falling'}, dates[57]: {'trend': 'Rising'}})
        self.assertEqual(seen, [dates[56]])
        self.assertEqual(result['skippedWindows'], 1)
        self.assertEqual(result['long']['signals'], 1)
        self.assertLess(result['long']['averageNetReturn'], 1)
        self.assertLess(result['long']['stressedNetReturn'], result['long']['averageNetReturn'])
        self.assertEqual(result['byRegime'][0]['regime'], 'Falling')
        self.assertEqual(result['short']['signals'], 0)

    def test_market_regime_uses_only_prior_volatility_for_baseline(self):
        days = [(date(2026, 1, 1) + timedelta(days=offset)).isoformat() for offset in range(82)]
        prices = {day: 100 + (index % 2) * .25 for index, day in enumerate(days[:-1])}
        first = regimes.benchmark_regimes(prices)
        self.assertIsNone(first[days[79]]['volatilityBaseline'])
        self.assertIsNotNone(first[days[80]]['volatilityBaseline'])
        later = regimes.benchmark_regimes({**prices, days[-1]: 92})
        self.assertEqual(later[days[80]], first[days[80]])
        self.assertEqual(later[days[81]]['trend'], 'Falling')
        self.assertTrue(later[days[81]]['elevatedVolatility'])

    def test_sector_breadth_excludes_small_groups_but_counts_unmapped_in_total(self):
        rows = [{'change': 1, 'sector': 'IT'}, {'change': -1, 'sector': 'IT'},
                {'change': 0, 'sector': 'Banks'}, {'change': 2, 'sector': None},
                {'change': None, 'sector': 'IT'}]
        with patch.object(regimes, 'MIN_SECTOR_SIZE', 2):
            data = regimes.market_context(rows, {}, '2026-12-30')
        self.assertEqual((data['advances'], data['declines'], data['flat']), (2, 1, 1))
        self.assertEqual([row['name'] for row in data['sectors']], ['IT'])
        self.assertEqual(data['sectors'][0]['advanceShare'], 50)
        self.assertNotIn('trend', data)
