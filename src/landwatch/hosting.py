"""Restore only licensed demo imagery; keep each hosted visitor's records isolated."""
import os
import shutil
import tempfile
from hashlib import sha256
from pathlib import Path

import requests

from landwatch.monthly import catalog

CHUNK_BYTES = 65536


def _download_frame(url, expected_bytes, filename):
    if not url.startswith('https://'):
        raise ValueError('Unsafe imagery source URL: ' + filename)
    with requests.get(url, stream=True, timeout=(15, 45)) as response:
        response.raise_for_status()
        chunks = bytearray()
        for chunk in response.iter_content(chunk_size=CHUNK_BYTES):
            if not chunk:
                continue
            chunks.extend(chunk)
            if len(chunks) > expected_bytes:
                raise ValueError('Satellite source verification failed: ' + filename)
    return bytes(chunks)


def resolve_source_root(preferred):
    """Use preferred cache when present or writable; fall back to a temp cache if read-only."""
    frames = [frame for site in catalog()['sites'] for frame in site['frames']]
    if preferred.is_dir() and all((preferred / frame['file']).is_file() for frame in frames):
        return preferred
    try:
        preferred.mkdir(parents=True, exist_ok=True)
        probe = preferred / f'.write-test-{os.getpid()}'
        probe.write_bytes(b'')
        probe.unlink()
        return preferred
    except OSError:
        fallback = Path(tempfile.gettempdir()) / 'landwatch-monthly-source'
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def restore_sources(root, on_frame=None):
    """Reuse verified sources; download missing pinned files with bounded size/time."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for site in catalog()['sites']:
        for frame in site['frames']:
            path = root / frame['file']
            if path.exists():
                data = path.read_bytes()
            else:
                data = _download_frame(frame['url'], frame['bytes'], frame['file'])
            if len(data) != frame['bytes'] or sha256(data).hexdigest() != frame['sha256']:
                raise ValueError('Satellite source verification failed: ' + frame['file'])
            if not path.exists():
                temporary = path.with_suffix('.download')
                try:
                    temporary.write_bytes(data)
                    temporary.replace(path)
                except Exception:
                    temporary.unlink(missing_ok=True)
                    raise
            if on_frame:
                on_frame(site, frame)
    return root


def create_workspace(source_root):
    """Copy public imagery only. Never copy any local workflow database or notes."""
    source_root = Path(source_root)
    temporary = tempfile.TemporaryDirectory(prefix='landwatch-visitor-', ignore_cleanup_errors=True)
    try:
        target = Path(temporary.name) / 'source'
        target.mkdir()
        for site in catalog()['sites']:
            for frame in site['frames']:
                path = source_root / frame['file']
                data = path.read_bytes()
                if len(data) != frame['bytes'] or sha256(data).hexdigest() != frame['sha256']:
                    raise ValueError('Satellite source verification failed: ' + frame['file'])
                shutil.copyfile(path, target / frame['file'])
    except Exception:
        temporary.cleanup()
        raise
    return temporary
