import os
import tempfile
import time
import unittest
from pathlib import Path

from common.json_cache import CACHE_AGE, prune_json_cache, read_json_cache, write_json_cache


class JsonCacheTests(unittest.TestCase):
    def test_shared_retention_by_age_and_file_count(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            research = root / 'research'
            research.mkdir()
            now = time.time()
            for index in range(30):
                path = research / f'STOCK{index}.json'
                path.write_text('{}', encoding='utf-8')
                os.utime(path, (now-index-1, now-index-1))
            expired = root / 'companies.json'
            expired.write_text('{}', encoding='utf-8')
            os.utime(expired, (now-CACHE_AGE-1, now-CACHE_AGE-1))
            unrelated = root / 'notes.json'
            unrelated.write_text('{}', encoding='utf-8')

            write_json_cache(root / 'gainers.json', {'rows': []})
            self.assertEqual(len(list(research.glob('*.json'))), 29)
            self.assertFalse((research / 'STOCK29.json').exists())
            self.assertFalse(expired.exists())
            self.assertTrue(unrelated.exists())
            self.assertEqual(read_json_cache(root / 'gainers.json')[0], {'rows': []})
            prune_json_cache(root)
            self.assertEqual(len(list(research.glob('*.json'))), 29)

    def test_expired_file_is_unavailable_without_startup_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'gainers.json'
            path.write_text('{}', encoding='utf-8')
            expired = time.time() - CACHE_AGE - 1
            os.utime(path, (expired, expired))
            with self.assertRaises(FileNotFoundError):
                read_json_cache(path)
            self.assertFalse(path.exists())
