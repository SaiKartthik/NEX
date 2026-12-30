"""Retention for NEX's generated JSON snapshots."""

import json
import re
import threading
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from common.paths import DATA

CACHE_AGE = 10 * 24 * 60 * 60
CACHE_LIMIT = 30
ROOT_FILES = (
    'companies.json', 'gainers.json', 'index-quotes.json', 'market-overview-caps.json',
    'ipo-current.json', 'ipo-upcoming.json',
    'chart-nifty50.json', 'chart-banknifty.json',
    'nse-deals.json', 'opportunities-caps.json', 'opportunities-sectors.json', '52-week-highs.json',
)
RESEARCH_FILE = re.compile(r'[A-Z0-9][A-Z0-9&.\-]{0,29}\.json\Z')
LOCK = threading.RLock()


def prune_json_cache(root=DATA):
    """Expire snapshots and retain the 30 most recently written files."""
    cutoff = time.time() - CACHE_AGE
    with LOCK:
        research = root / 'research'
        candidates = [root / name for name in ROOT_FILES]
        if not research.is_symlink():
            candidates.extend(path for path in research.glob('*.json') if RESEARCH_FILE.fullmatch(path.name))
        remaining = []
        for path in candidates:
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                modified = path.stat().st_mtime
                if modified <= cutoff:
                    path.unlink()
                else:
                    remaining.append((modified, path))
            except FileNotFoundError:
                continue
        for _, path in sorted(remaining, reverse=True)[CACHE_LIMIT:]:
            path.unlink(missing_ok=True)


def read_json_cache(path):
    with LOCK:
        modified = path.stat().st_mtime
        if time.time() - modified >= CACHE_AGE:
            path.unlink(missing_ok=True)
            raise FileNotFoundError(f'Expired cache: {path.name}')
        return json.loads(path.read_text(encoding='utf-8')), modified


def write_json_cache(path, payload):
    root = path.parent.parent if path.parent.name == 'research' else path.parent
    with LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            try:
                json.dump(payload, handle, allow_nan=False)
                handle.close()
                temporary.replace(path)
            finally:
                handle.close()
                temporary.unlink(missing_ok=True)
        prune_json_cache(root)
