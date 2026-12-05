"""Create a local offline data backup using SQLite's consistent backup API."""
import json
import sqlite3
import tempfile
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from landwatch.presentation import prepare


def main():
    root = Path('local_data/presentation')
    result = prepare(root)
    output = Path('backups') / ('presentation-' + datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ') + '.zip')
    output.parent.mkdir(exist_ok=True)
    checks = {}
    with tempfile.TemporaryDirectory() as temporary:
        copied = Path(temporary) / 'inspections.sqlite3'
        source = sqlite3.connect(root / 'inspections.sqlite3')
        target = sqlite3.connect(copied)
        source.backup(target)
        source.close()
        target.close()
        with ZipFile(output, 'x', ZIP_DEFLATED) as archive:
            for path in sorted(root.rglob('*')):
                if not path.is_file() or path.name.startswith('inspections.sqlite3'):
                    continue
                name = path.relative_to(root).as_posix()
                data = path.read_bytes()
                checks[name] = sha256(data).hexdigest()
                archive.writestr(name, data)
            data = copied.read_bytes()
            checks[copied.name] = sha256(data).hexdigest()
            archive.writestr(copied.name, data)
            archive.writestr('SHA256SUMS.json', json.dumps(checks, indent=2))
        with ZipFile(output) as archive:
            for name, expected in checks.items():
                assert sha256(archive.read(name)).hexdigest() == expected
    summary = {'archive': str(output), 'sha256': sha256(output.read_bytes()).hexdigest(),
               'verified_files': len(checks), 'run_id': result['run_id']}
    output.with_suffix('.json').write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
