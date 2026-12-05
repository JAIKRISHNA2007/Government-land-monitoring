"""Create a local offline data backup with consistent snapshots of every SQLite DB."""
import json
import sqlite3
import tempfile
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def main():
    root = Path('local_data/presentation')
    output = Path('backups') / ('presentation-' + datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ') + '.zip')
    output.parent.mkdir(exist_ok=True)
    checks = {}
    with tempfile.TemporaryDirectory() as temporary:
        with ZipFile(output, 'x', ZIP_DEFLATED) as archive:
            for index, path in enumerate(sorted(root.rglob('*'))):
                if not path.is_file() or path.name.endswith(('-wal', '-shm', '-journal', '.tmp')):
                    continue
                name = path.relative_to(root).as_posix()
                if path.suffix == '.sqlite3':
                    copied = Path(temporary) / f'{index}.sqlite3'
                    source = sqlite3.connect(path)
                    target = sqlite3.connect(copied)
                    try:
                        source.backup(target)
                    finally:
                        source.close()
                        target.close()
                    data = copied.read_bytes()
                else:
                    data = path.read_bytes()
                checks[name] = sha256(data).hexdigest()
                archive.writestr(name, data)
            archive.writestr('SHA256SUMS.json', json.dumps(checks, indent=2))
        with ZipFile(output) as archive:
            for name, expected in checks.items():
                assert sha256(archive.read(name)).hexdigest() == expected
    summary = {'archive': str(output), 'sha256': sha256(output.read_bytes()).hexdigest(),
               'verified_files': len(checks), 'sqlite_backups': [n for n in checks if n.endswith('.sqlite3')]}
    output.with_suffix('.json').write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
