"""Persist the shared Deep Research watchlist."""
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock

from common.paths import DATA

SLOTS_FILE = DATA / 'deep-research-slots.json'
LOCK = RLock()
SYMBOL = re.compile(r'[A-Z0-9][A-Z0-9&.\-]{0,29}')


def read_slots():
    try:
        with LOCK:
            slots = json.loads(SLOTS_FILE.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return [None] * 5
    if not isinstance(slots, list) or len(slots) != 5 or any(
        stock is not None and not valid_stock(stock) for stock in slots
    ):
        raise ValueError('Invalid saved stock slots.')
    return slots


def valid_stock(stock):
    return (isinstance(stock, dict) and isinstance(stock.get('symbol'), str)
            and SYMBOL.fullmatch(stock['symbol']) and isinstance(stock.get('name'), str)
            and 0 < len(stock['name'].strip()) <= 250)


def update_slot(index, expected, stock):
    if type(index) is not int or not 0 <= index < 5:
        raise ValueError('Choose a slot from 1 to 5.')
    if stock is not None and not valid_stock(stock):
        raise ValueError('Choose a valid stock.')
    with LOCK:
        slots = read_slots()
        current = slots[index]
        if (current and current['symbol']) != expected or (
            stock is not None and any(
                item and item['symbol'] == stock['symbol'] for item in slots
            )
        ):
            return False, slots
        slots[index] = None if stock is None else {'symbol': stock['symbol'], 'name': stock['name']}
        SLOTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile('w', encoding='utf-8', dir=SLOTS_FILE.parent, delete=False) as handle:
            temporary = Path(handle.name)
            try:
                json.dump(slots, handle, ensure_ascii=False, indent=2)
                handle.close()
                temporary.replace(SLOTS_FILE)
            finally:
                handle.close()
                temporary.unlink(missing_ok=True)
        return True, slots
