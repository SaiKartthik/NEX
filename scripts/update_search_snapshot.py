"""Bundle the downloaded official directory for compatibility with older servers."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
directory = json.loads((root / 'Database/companies.json').read_text(encoding='utf-8'))
if not directory.get('rows') or not directory.get('fetchedAt'):
    raise ValueError('Fetch a valid NSE directory with stock search before bundling it.')
path = root / 'tabs/market_leaders/app.js'
source = path.read_text(encoding='utf-8')
marker = '\n// NSE DIRECTORY SNAPSHOT\n'
source = source.split(marker)[0]
source += marker + 'const NSE_DIRECTORY_SNAPSHOT = ' + json.dumps(directory, ensure_ascii=True, separators=(',', ':')) + ';\n'
path.write_text(source, encoding='utf-8')
print(f"Bundled {len(directory['rows'])} NSE equities for search compatibility.")
