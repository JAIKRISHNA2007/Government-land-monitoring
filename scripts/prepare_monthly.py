"""Restore and verify the eight pinned monthly images using shared hosting recovery."""
from pathlib import Path

from landwatch.hosting import restore_sources

REPO_ROOT = Path(__file__).resolve().parents[1]


def main(root=None):
    target = Path(root) if root else REPO_ROOT / 'local_data/presentation/monthly/source'
    restore_sources(
        target,
        on_frame=lambda site, frame: print('Verified', frame['month'], site['label'], flush=True),
    )
    print('Verified all eight monthly source images.', flush=True)
    return target


if __name__ == '__main__':
    main()
