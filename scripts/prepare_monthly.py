"""Restore the eight pinned monthly images; do not download at app startup."""
from hashlib import sha256
from pathlib import Path

import requests

from landwatch.monthly import catalog


def main():
    root = Path('local_data/presentation/monthly/source')
    root.mkdir(exist_ok=True, parents=True)
    for site in catalog()['sites']:
        for frame in site['frames']:
            path = root / frame['file']
            if not path.exists():
                with requests.get(frame['url'], stream=True, timeout=(15, 45)) as response:
                    response.raise_for_status()
                    data = response.raw.read(frame['bytes']+1)
                if len(data) != frame['bytes'] or sha256(data).hexdigest() != frame['sha256']:
                    raise ValueError('Source checksum mismatch: '+frame['file'])
                path.write_bytes(data)
            if sha256(path.read_bytes()).hexdigest() != frame['sha256']:
                raise ValueError('Cached source checksum mismatch: '+frame['file'])
            print('Verified', frame['month'], site['label'], flush=True)


if __name__ == '__main__':
    main()
