"""Install pure-Python research dependencies into the project's private runtime."""
import hashlib
import io
import json
from pathlib import Path
import urllib.request
import zipfile

target = Path(__file__).resolve().parents[1] / '.runtime/packages'
target.mkdir(parents=True, exist_ok=True)
for name in ('beautifulsoup4', 'soupsieve', 'typing_extensions'):
    with urllib.request.urlopen(f'https://pypi.org/pypi/{name}/json', timeout=25) as response:
        metadata = json.load(response)
    wheel = next(item for item in metadata['urls'] if item['filename'].endswith('py3-none-any.whl'))
    with urllib.request.urlopen(wheel['url'], timeout=30) as response:
        payload = response.read()
    if hashlib.sha256(payload).hexdigest() != wheel['digests']['sha256']:
        raise ValueError('Package checksum mismatch')
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        archive.extractall(target)
    print(name, metadata['info']['version'])
