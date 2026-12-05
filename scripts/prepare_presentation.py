"""Recover two pinned SpaceNet images; never train or fetch at application startup."""
import json
from hashlib import sha256
from pathlib import Path

import requests


def main():
    root = Path('local_data/presentation/source')
    root.mkdir(parents=True, exist_ok=True)
    site = json.loads(Path('docs/reviews/m5/cohort.json').read_text())[-1]
    sources = [r for r in site['original_sources'] if '_06_' in r['file'] and r['file'].endswith('.tif')]
    for row in sources:
        path = root / row['file']
        if not path.exists():
            with requests.get(row['url'], stream=True, timeout=(15, 45)) as response:
                response.raise_for_status()
                data = response.raw.read(row['bytes'] + 1)
            if len(data) != row['bytes'] or sha256(data).hexdigest() != row['sha256']:
                raise ValueError('Source checksum mismatch')
            path.write_bytes(data)
        if sha256(path.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError(f'Cached source checksum mismatch: {path.name}')
        print(f'Verified {path.name}', flush=True)
    (root.parent / 'sources.json').write_text(json.dumps(sources, indent=2), encoding='utf-8')
    from landwatch.presentation import prepare
    result = prepare(root.parent)
    print(json.dumps({k: result[k] for k in ('run_id', 'count', 'area_km2')}, indent=2))


if __name__ == '__main__':
    main()
