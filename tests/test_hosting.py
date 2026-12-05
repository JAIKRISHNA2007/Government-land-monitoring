"""Offline unit and AppTest checks for hosted imagery recovery and workspace isolation."""
import importlib.util
from hashlib import sha256
from pathlib import Path

import pytest
import requests
from streamlit.testing.v1 import AppTest

from landwatch import hosting, monthly
from landwatch import presentation_ui as ui


def _synthetic_catalog(payloads):
    frames = []
    for index, (name, data) in enumerate(payloads.items(), start=5):
        frames.append({
            'file': name,
            'month': f'2019-0{index}',
            'bytes': len(data),
            'sha256': sha256(data).hexdigest(),
            'url': f'https://example.invalid/{name}',
        })
    return {
        'sites': [{'site': 'SYNTH', 'label': 'Synthetic site', 'frames': frames}],
        'pairs': [{'id': 'SYNTH_PAIR', 'site': 'SYNTH', 'dates': ['2019-05', '2019-06']}],
    }


class _FakeResponse:
    def __init__(self, chunks):
        self._chunks = chunks

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size=65536):
        yield from self._chunks


def test_restore_sources_downloads_verifies_and_caches(tmp_path, monkeypatch):
    payloads = {'a.tif': b'alpha-' * 20, 'b.tif': b'beta-' * 25}
    cat = _synthetic_catalog(payloads)
    monkeypatch.setattr(hosting, 'catalog', lambda: cat)

    calls = []

    def fake_get(url, stream=True, timeout=None):
        calls.append(url)
        name = url.rsplit('/', 1)[-1]
        data = payloads[name]
        return _FakeResponse([data[:17], b'', data[17:]])

    monkeypatch.setattr(hosting.requests, 'get', fake_get)
    seen = []
    result = hosting.restore_sources(tmp_path, on_frame=lambda s, f: seen.append(f['file']))
    assert result == tmp_path
    assert seen == ['a.tif', 'b.tif']
    assert len(calls) == 2
    assert not list(tmp_path.glob('*.download'))
    for name, data in payloads.items():
        assert (tmp_path / name).read_bytes() == data

    # Second call must reuse cached verified files without any HTTP requests.
    monkeypatch.setattr(
        hosting.requests,
        'get',
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError('Unexpected HTTP download')),
    )
    hosting.restore_sources(tmp_path)


def test_restore_sources_rejects_corrupt_oversized_or_unsafe(tmp_path, monkeypatch):
    data = b'valid-image-bytes'
    cat = _synthetic_catalog({'good.tif': data})
    monkeypatch.setattr(hosting, 'catalog', lambda: cat)

    # Corrupt stream fails checksum and leaves no cached file.
    monkeypatch.setattr(hosting.requests, 'get', lambda *a, **k: _FakeResponse([b'wrong-image-bytes']))
    with pytest.raises(ValueError, match='verification failed'):
        hosting.restore_sources(tmp_path)
    assert not (tmp_path / 'good.tif').exists()
    assert not (tmp_path / 'good.download').exists()

    # Oversized stream aborts early.
    monkeypatch.setattr(hosting.requests, 'get', lambda *a, **k: _FakeResponse([data + b'extra']))
    with pytest.raises(ValueError, match='verification failed'):
        hosting.restore_sources(tmp_path)

    # Non-HTTPS URL rejected.
    insecure = _synthetic_catalog({'good.tif': data})
    insecure['sites'][0]['frames'][0]['url'] = 'http://example.invalid/good.tif'
    monkeypatch.setattr(hosting, 'catalog', lambda: insecure)
    with pytest.raises(ValueError, match='Unsafe'):
        hosting.restore_sources(tmp_path)

    # Corrupt existing cached file fails closed.
    monkeypatch.setattr(hosting, 'catalog', lambda: cat)
    (tmp_path / 'good.tif').write_bytes(b'corrupted')
    with pytest.raises(ValueError, match='verification failed'):
        hosting.restore_sources(tmp_path)


def test_resolve_source_root_handles_cached_and_readonly(tmp_path, monkeypatch):
    data = b'cached-tif'
    cat = _synthetic_catalog({'one.tif': data})
    monkeypatch.setattr(hosting, 'catalog', lambda: cat)

    cached = tmp_path / 'cached'
    cached.mkdir()
    (cached / 'one.tif').write_bytes(data)
    assert hosting.resolve_source_root(cached) == cached

    readonly = tmp_path / 'readonly'
    readonly.mkdir()
    orig_write = Path.write_bytes

    def fail_readonly_write(self, content):
        if self.parent == readonly:
            raise PermissionError('read-only mount')
        return orig_write(self, content)

    monkeypatch.setattr(Path, 'write_bytes', fail_readonly_write)
    fallback = hosting.resolve_source_root(readonly)
    assert fallback != readonly
    assert fallback.name == 'landwatch-monthly-source'


def test_create_workspace_isolates_imagery_from_local_records(tmp_path, monkeypatch):
    payloads = {'a.tif': b'frame-a', 'b.tif': b'frame-b'}
    cat = _synthetic_catalog(payloads)
    monkeypatch.setattr(hosting, 'catalog', lambda: cat)

    local_root = tmp_path / 'monthly'
    source_root = local_root / 'source'
    source_root.mkdir(parents=True)
    for name, data in payloads.items():
        (source_root / name).write_bytes(data)
    # Local records that must NEVER leak into hosted visitor workspaces.
    (local_root / 'workflow.sqlite3').write_text('private-local-db', encoding='utf-8')
    (source_root / 'extra.sqlite3').write_text('must-not-copy', encoding='utf-8')

    workspace = hosting.create_workspace(source_root)
    try:
        ws_path = Path(workspace.name)
        assert sorted(p.name for p in (ws_path / 'source').iterdir()) == ['a.tif', 'b.tif']
        assert not (ws_path / 'workflow.sqlite3').exists()
        assert not (ws_path / 'source' / 'extra.sqlite3').exists()
    finally:
        workspace.cleanup()

    (source_root / 'a.tif').write_bytes(b'tampered')
    with pytest.raises(ValueError, match='verification failed'):
        hosting.create_workspace(source_root)


def test_prepare_monthly_script_uses_shared_recovery(tmp_path, monkeypatch):
    script_path = Path(__file__).resolve().parents[1] / 'scripts/prepare_monthly.py'
    spec = importlib.util.spec_from_file_location('prepare_monthly', script_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    called = []

    def fake_restore(root, on_frame=None):
        called.append(root)
        if on_frame:
            on_frame({'label': 'Synthetic'}, {'month': '2019-05'})
        return root

    monkeypatch.setattr(module, 'restore_sources', fake_restore)
    assert module.main(tmp_path) == tmp_path
    assert called == [tmp_path]


def test_monitoring_failure_does_not_show_success_message(tmp_path, monkeypatch):
    app = AppTest.from_string(
        f'from pathlib import Path\nfrom landwatch.presentation_ui import main\nmain(Path({str(tmp_path)!r}), hosted=True)',
        default_timeout=30,
    ).run()
    assert not app.exception
    next(b for b in app.button if b.label == 'Run monthly monitoring').click().run()
    assert not app.exception
    assert not app.success
    assert app.error and 'could not complete any comparisons' in app.error[0].value
    assert not any(b.label == 'Open Panchayat inbox' for b in app.button)

    # Partial failure shows warning, not success.
    monkeypatch.setattr(
        monthly,
        'run_monitoring',
        lambda *a, **k: [
            {'pair_id': 'L15-1203E-1203N_4815_3378_13_2019-05_2019-06', 'status': 'Completed',
             'count': 0, 'overlap_count': 0, 'seconds': 0.1, 'error': ''},
            {'pair_id': 'L15-1203E-1203N_4815_3378_13_2019-06_2019-07', 'status': 'Unavailable',
             'count': 0, 'overlap_count': 0, 'seconds': 0.1, 'error': 'missing'},
        ],
    )
    app2 = AppTest.from_string(
        f'from pathlib import Path\nfrom landwatch.presentation_ui import main\nmain(Path({str(tmp_path)!r}), hosted=True)',
        default_timeout=30,
    ).run()
    next(b for b in app2.button if b.label == 'Run monthly monitoring').click().run()
    assert not app2.exception
    assert not app2.success
    assert app2.warning and 'Some comparisons could not finish' in app2.warning[0].value


def test_streamlit_app_handles_download_failure_gracefully(monkeypatch):
    app_path = Path(__file__).resolve().parents[1] / 'streamlit_app.py'
    monkeypatch.setattr(
        hosting,
        'restore_sources',
        lambda *a, **k: (_ for _ in ()).throw(requests.ConnectionError('network unreachable')),
    )
    app = AppTest.from_file(str(app_path), default_timeout=30)
    app.run()
    assert not app.exception
    assert app.error and 'could not be loaded' in app.error[0].value
    assert any(b.label == 'Retry loading imagery' for b in app.button)
    assert ui.PAGES == ['Monitoring', 'Panchayat review']
