"""Resolve shared data and asset paths relative to the application root."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / 'Database'
REPORTS = ROOT / 'data'
