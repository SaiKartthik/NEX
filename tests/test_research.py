import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tabs.stock_research import research

HTML = '''<div id="company-info" data-company-id="1"></div><div id="top"><h1>Example Ltd</h1>
<span class="font-size-12 down">-1.25%</span><div class="font-size-11">24 Dec - close price</div>
<ul id="top-ratios"><li><span class="name">Market Cap</span><span class="value">₹ <span class="number">1,41,458</span> Cr.</span></li>
<li><span class="name">ROCE</span><span class="value"><span class="number">20</span>%</span></li></ul></div>
<section id="peers"><a title="Industry" href="/market/example/">Other Beverages</a>
<ul class="dropdown-content"><li><a href="/company/CNXFMCG/">Nifty FMCG</a></li></ul>
<table class="data-table"><tr><th>Company</th><th>Market Capitalization</th><th>ROCE</th><th>Quarterly sales growth</th></tr>
<tr data-row-company-id="1"><td>Example</td><td>1,41,458</td><td>20%</td><td>33%</td></tr>
<tr data-row-company-id="2"><td><a href="/company/PEER/">Peer</a></td><td>90</td><td>3%</td><td></td></tr>
</table><p>No strong listed competitors found.</p></section>
<section id="balance-sheet"><table class="data-table"><thead><tr><th></th><th>Mar 2025</th></tr></thead>
<tr><td>Borrowings +</td><td>50</td></tr><tr><td>Equity Capital</td><td>10</td></tr><tr><td>Reserves</td><td>90</td></tr></table></section>
<table class="ranges-table"><tr><th>Compounded Sales Growth</th></tr><tr><td>3 Years:</td><td>18%</td></tr></table>
<div class="concalls"><ul><li><div>Nov 2026</div><a href="https://www.bseindia.com/document.pdf">Transcript</a><button data-url="/concalls/summary/123/">AI Summary</button></li></ul></div>'''


class ResearchTests(unittest.TestCase):
    def test_financial_units_peer_headers_and_transcript_links(self):
        data = research.parse_page(HTML, 'https://www.screener.in/company/EXAMPLE/consolidated/', 'EXAMPLE')
        self.assertEqual(data['marketCap'], 141458)
        self.assertEqual(data['peers'][0]['marketCap'], 141458)
        self.assertTrue(data['peers'][0]['isTarget'])
        self.assertEqual(data['peerComparison'][0]['rank'], 1)
        self.assertEqual(data['peerComparison'][1]['count'], 1)
        self.assertEqual(data['calls'][0]['summary'], 'https://www.screener.in/concalls/summary/123/')
        self.assertEqual(data['calls'][0]['period'], 'Nov 2026')
        self.assertEqual(data['score']['components'][-1]['value'], .5)
        self.assertEqual(data['financialBasis'], 'Consolidated')
        self.assertIsNone(data['about'])

    def test_about_preserves_full_paragraphs_without_citation_markers(self):
        intro = 'Example makes beverages.'
        details = ' '.join(['It sells drinks in India.'] * 20)
        about = ('<div class="company-profile"><div class="about"><p>'
                 f'{intro}<sup>[1]</sup></p><p>{details}</p></div>'
                 '<div class="commentary">Additional details.</div></div>')
        data = research.parse_page(HTML.replace('<div id="top">', '<div id="top">' + about), 'source', 'EXAMPLE')
        self.assertEqual(data['about'], intro + '\n\n' + details)

    def test_fresh_excerpt_cache_is_refreshed_for_full_about(self):
        profile = '<div class="company-profile"><div class="about"><p>Makes beverages.</p></div></div>'
        page = HTML.replace('<div id="top">', '<div id="top">' + profile)
        with tempfile.TemporaryDirectory() as folder, patch.object(research, 'DATA', Path(folder)), \
                patch.object(research, 'fetch_html', return_value=page) as fetch:
            path = Path(folder) / 'VBL.json'
            path.write_text(json.dumps({'symbol': 'VBL', 'companyId': '1', 'description': 'Old excerpt'}))
            data = research.research('VBL')
            self.assertEqual(data['about'], 'Makes beverages.')
            self.assertFalse(data['cached'])
            fetch.reset_mock()
            self.assertEqual(research.research('VBL')['about'], 'Makes beverages.')
            fetch.assert_not_called()

    def test_no_score_from_missing_data_or_for_banks(self):
        self.assertIsNone(research.analytics_score(None,None,None,None,None)['value'])
        self.assertEqual(research.analytics_score(None,None,None,None,None)['coverage'], 0)
        self.assertIsNone(research.analytics_score(30,25,20,20,0,'Banks')['value'])

    def test_score_caps_and_negative_growth(self):
        self.assertEqual(research.analytics_score(100,100,100,100,0)['value'], 100)
        self.assertEqual(research.analytics_score(-20,-20,-20,-20,5)['value'], 0)
        self.assertEqual(research.analytics_score(30,25,20,None,None)['coverage'], 65)

    def test_block_path_traversal_and_arbitrary_urls(self):
        for value in ('../VBL','https://example.com','VBL/','', 'x'*31):
            with self.assertRaises(ValueError):
                research.valid_symbol(value)
        self.assertEqual(research.valid_symbol('m&m'), 'M&M')

    def test_signin_page_is_not_company_data(self):
        with self.assertRaises(ValueError):
            research.parse_page('<h1>Please log in</h1>', 'source', 'EXAMPLE')

    def test_mismatched_sector_dates_do_not_produce_excess_return(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(research,'DATA',Path(folder)), patch.object(research,'fetch_html',side_effect=[HTML,HTML.replace('24 Dec','23 Dec')]):
            data=research.research('EXAMPLE')
            self.assertFalse(data['sectorPerformance']['sameDate'])
            self.assertIsNone(data['sectorPerformance']['dayExcess'])
            self.assertIsNone(data['sectorPerformance']['yearExcess'])

    def test_failed_refresh_preserves_saved_timestamp(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(research,'DATA',Path(folder)), patch.object(research,'fetch_html',side_effect=OSError('offline')):
            path=Path(folder)/'EXAMPLE.json'
            path.write_text(json.dumps({'symbol':'EXAMPLE','fetchedAt':'2026-12-24','warnings':[]}))
            import os
            modified=path.stat().st_mtime-120
            os.utime(path,(modified,modified))
            data=research.research('EXAMPLE',refresh=True)
            self.assertEqual(data['fetchedAt'],'2026-12-24')
            self.assertIn('refresh failed',data['warnings'][0])


if __name__=='__main__':
    unittest.main()
