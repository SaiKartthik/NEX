"""Deterministic entity, sector, event and sentiment rules for news headlines."""
import re
from datetime import datetime

DEFENCE_SYMBOLS = {'HAL', 'BEL', 'BDL', 'MAZDOCK', 'COCHINSHIP', 'GRSE', 'DATAPATTNS', 'MIDHANI', 'PARAS', 'ASTRAMICRO'}
AMBIGUOUS_SYMBOLS = {'IT', 'ALL', 'SUN', 'IDEA', 'PAY', 'POWER', 'INDIA', 'YES', 'FDA', 'OIL'}

SECTORS = {
    'Automobile and Auto Components': ('automaker', 'automobile', 'electric vehicle', 'vehicle sales', 'auto parts', 'SIAM'),
    'Capital Goods': ('capital goods', 'industrial machinery', 'factory automation', 'engineering equipment'),
    'Chemicals': ('specialty chemicals', 'chemical plant', 'fertiliser', 'fertilizer', 'petrochemical'),
    'Construction': ('infrastructure project', 'highway project', 'EPC contract', 'NHAI', 'construction'),
    'Construction Materials': ('cement', 'clinker', 'ready mix concrete', 'building materials'),
    'Consumer Durables': ('consumer durables', 'home appliances', 'washing machines', 'air conditioners'),
    'Consumer Services': ('consumer services', 'quick commerce', 'food delivery', 'retail chain', 'hospitality'),
    'Diversified': ('diversified conglomerate', 'diversified group'),
    'Fast Moving Consumer Goods': ('FMCG', 'consumer staples', 'packaged food', 'personal care'),
    'Financial Services': ('banking', 'bank', 'NBFC', 'RBI', 'Reserve Bank of India', 'IRDAI', 'SEBI', 'insurance', 'lender'),
    'Forest Materials': ('paper mill', 'pulp prices', 'forestry', 'wood products'),
    'Healthcare': ('healthcare', 'hospital', 'pharma', 'pharmaceutical', 'clinical trial', 'USFDA', 'FDA', 'CDSCO'),
    'Information Technology': ('information technology', 'IT services', 'software', 'cloud computing', 'cybersecurity', 'IT outsourcing'),
    'Media Entertainment & Publication': ('streaming platform', 'broadcasting', 'film studio', 'media rights', 'publishing'),
    'Metals & Mining': ('steelmaker', 'steel', 'iron ore', 'mining', 'aluminium', 'copper prices'),
    'Oil Gas & Consumable Fuels': ('crude oil', 'natural gas', 'LNG', 'OPEC', 'refinery', 'coal prices'),
    'Power': ('power generation', 'electricity generation', 'power plant', 'solar power', 'wind power', 'CERC'),
    'Realty': ('real estate', 'housing sales', 'property developer', 'RERA'),
    'Services': ('logistics', 'freight', 'airline', 'shipping', 'port operator', 'DGCA'),
    'Telecommunication': ('telecom', 'spectrum auction', '5G network', 'TRAI'),
    'Textiles': ('textiles', 'cotton yarn', 'garment exports', 'apparel manufacturing'),
    'Utilities': ('water utility', 'water supply', 'waste treatment', 'gas distribution', 'utility tariff'),
    'Defence': ('defence', 'defense', 'Ministry of Defence', 'DRDO', 'Hindustan Aeronautics', 'Bharat Electronics', 'military procurement'),
}
EVENTS = {
    'Government policy': r'new policy|government policy|cabinet approves|regulation[s]?|tariff[s]?|tax reform|budget proposal',
    'Order win': r'order win[s]?|wins? (?:an? |the )?(?:order|contract)|awarded (?:an? |the )?contract|secures? (?:an? |the )?(?:order|contract)',
    'Regulatory approval': r'(?:USFDA|FDA|CDSCO|SEBI|RBI|regulator) (?:has )?approv(?:es|ed|al)|regulatory approval|marketing authori[sz]ation|regulatory clearance',
    'Corporate results': r'quarterly results|earnings report|net profit|quarterly revenue|reports? earnings',
    'Acquisition': r'acquir(?:e[ds]?|ing)|acquisition|merger|takeover',
    'Leadership change': r'appoints?|resigns?|steps down|new CEO|leadership change',
    'Expansion': r'capacity expansion|expands?|new plant|opens? (?:an? |the )?(?:plant|factory|facility)|capex',
    'Product launch': r'launch(?:es|ed)?|unveils?|introduces? (?:an? |the )?new',
    'Commodity development': r'(?:oil|copper|coal|cotton|gas|commodity|steel) (?:prices?|supply|output)|OPEC',
    'Litigation': r'lawsuit|litigation|court ruling|file[ds]? (?:a )?suit|legal dispute',
    'Credit rating change': r'credit rating|rating agency|(?:CRISIL|ICRA|Fitch|Moody.s) (?:upgrades?|downgrades?)',
}
POSITIVE = r'beats? estimates|profit growth|profit rises|revenue grows|wins?|secures?|approv(?:es|ed|al)|upgrad(?:e[ds]?|ing)|surges?|record profit|rallies|gains?'
NEGATIVE = r'miss(?:es|ed)? estimates|profit falls|loss(?:es)?|layoffs?|reject(?:s|ed|ion)?|downgrad(?:e[ds]?|ing)|lawsuit|declines?|plunges?|warning|recall[s]?|suspends?'
EVENT_DATE = re.compile(r'\bon\s+(\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})\b', re.I)


def terms(value):
    return re.sub(r'[\W_]+', ' ', value.casefold()).strip()


def phrase_in(phrase, normalized):
    phrase = terms(phrase)
    return bool(phrase) and f' {phrase} ' in f' {normalized} '


def entity_index(companies):
    aliases = {}
    for row in companies:
        symbol = row.get('symbol', '').upper()
        name = re.sub(r'\s+(?:limited|ltd\.?|inc\.?)$', '', row.get('name', ''), flags=re.I)
        if symbol and len(terms(name)) >= 5 and (symbol not in AMBIGUOUS_SYMBOLS or ' ' in terms(name)):
            aliases[symbol] = name
    aliases.update({'TCS': 'Tata Consultancy Services', 'HAL': 'Hindustan Aeronautics',
                    'BEL': 'Bharat Electronics', 'SUNPHARMA': 'Sun Pharma',
                    'MARUTI': 'Maruti Suzuki', 'HDFCBANK': 'HDFC Bank', 'INFY': 'Infosys'})
    return aliases


def sentiment(text):
    observed = set()
    for label, pattern in [('Positive', POSITIVE), ('Negative', NEGATIVE)]:
        for match in re.finditer(r'\b(?:' + pattern + r')\b', text, re.I):
            prefix = text[max(0, match.start()-48):match.start()]
            if re.search(r'\b(?:no|not|never|without|denies|denied|failed to)\s+(?:\w+\s+){0,2}$', prefix, re.I):
                continue
            if re.search(r'\b(?:may|could|might|potential|seeks?|awaits?|pending)\s+(?:\w+\s+){0,2}$', prefix, re.I):
                continue
            observed.add(label)
    return 'Mixed' if len(observed) > 1 else next(iter(observed), 'Neutral')


def event_date(text):
    match = EVENT_DATE.search(text)
    if match:
        for fmt in ('%Y-%m-%d', '%d %b %Y', '%d %B %Y'):
            try:
                return datetime.strptime(match[1], fmt).date().isoformat()
            except ValueError:
                continue
    return None


def classify(article, aliases, industry_by_symbol):
    text = article['title'] + '. ' + article.get('description', '')
    normalized = terms(text)
    tickers = set(re.findall(r'(?<![\w])[A-Z0-9]{3,}(?:[&.\-][A-Z0-9]+)*(?![\w])', text))
    explicit = {value.upper().rstrip('.') for value in re.findall(r'(?:\bNSE\s*:\s*|\$)([A-Z0-9][A-Z0-9&.\-]*)', text, re.I)}
    symbols = []
    for symbol, name in aliases.items():
        name_match = phrase_in(name, normalized) and terms(name) != terms(symbol)
        if name_match or symbol in explicit or (symbol in tickers and symbol not in AMBIGUOUS_SYMBOLS):
            symbols.append(symbol)
    sectors = {industry_by_symbol[s] for s in symbols if s in industry_by_symbol}
    if DEFENCE_SYMBOLS.intersection(symbols):
        sectors.add('Defence')
    keywords = []
    for sector, dictionary in SECTORS.items():
        matches = [word for word in dictionary if phrase_in(word, normalized)]
        if matches:
            sectors.add(sector)
            keywords.extend(matches)
    categories = [name for name, pattern in EVENTS.items() if re.search(r'\b(?:' + pattern + r')\b', text, re.I)]
    return dict(article, companies=sorted(symbols), sectors=sorted(sectors), topics=sorted(set(keywords)),
                categories=categories or ['Unclassified'], sentiment=sentiment(text), eventDate=event_date(text))
