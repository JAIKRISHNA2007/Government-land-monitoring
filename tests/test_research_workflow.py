from contextlib import closing
from datetime import UTC, date, datetime
from zipfile import ZipFile

import numpy as np
import pytest
from shapely import from_wkb, to_wkb
from shapely.geometry import box

from landwatch import backup, store
from landwatch.contracts import Geometry, Grid, Run
from landwatch.errors import InvalidData
from landwatch.gis import WGS84, project
from landwatch.hashing import sha256_file
from landwatch.pipeline import _scan_kind
from landwatch.policy import Approval, approval_status, research_observations

GRID = Grid(crs="EPSG:32643", affine=(10, 0, 389460, 0, -10, 1718900),
            width=3, height=3, spacing_m=10)
STAMP = datetime(2024, 2, 23, tzinfo=UTC)


def test_research_geometry_is_clipped_and_never_links_parcels():
    region = box(389465, 1718870, 389485, 1718895)
    aoi = project(region, GRID.crs, WGS84)
    scores = np.full((3, 3), np.nan, dtype=np.float32)
    scores[0, 0], scores[0, 1] = 0.8, 0.9
    observations = research_observations(scores, GRID, aoi, 0.7, "synthetic", "pair", "model")
    assert len(observations) == 1
    row = observations[0]
    assert row.area_m2 == pytest.approx(75)
    returned = project(from_wkb(bytes.fromhex(row.geometry.wkb_hex)), WGS84, GRID.crs)
    assert region.buffer(0.001).covers(returned)
    assert "parcel_id" not in row.model_dump() and row.status == "unvalidated"


def test_authorization_checks_date_activity_and_partial_geometry():
    parcel_shape = box(389460, 1718870, 389485, 1718895)
    first_half = box(389460, 1718870, 389470, 1718895)
    approval = Approval(
        parcel_id="synthetic", activity="clearing", authority_ref="fixture",
        starts=date(2024, 1, 1), ends=date(2024, 3, 1),
        geometry=Geometry(wkb_hex=to_wkb(first_half, hex=True), crs=GRID.crs),
    )
    def classify(shape, records, activity="clearing", complete=False):
        return approval_status("synthetic", shape, GRID.crs, activity, STAMP.date(), records,
                               complete_register=complete)

    assert classify(first_half, (approval,)) == "match"
    assert classify(parcel_shape, (approval,)) == "partial"
    assert classify(first_half, (), complete=False) == "unknown"
    assert classify(first_half, (approval,), activity="building", complete=True) == "no_match_on_complete_register"
    assert classify(first_half, (approval.model_copy(update={"geometry": None}),), complete=True) == "unknown"


def fake_run(root):
    run = Run(
        run_id="run-" + "a" * 64, study_area_id="synthetic", pair_id="pair-fixture",
        model_id="fixture", model_hash="b" * 64, config_hash="c" * 64, code_sha256="d" * 64,
        processing_version="fixture", as_of=STAMP, before_at=datetime(2024, 1, 24, tzinfo=UTC),
        after_at=STAMP, started_at=STAMP, finished_at=STAMP, scan_kind="full", status="abstained",
        region_pixels=9, valid_pixels=8, scored_pixels=8, registration_residual_m=0,
        threshold=0.9, validation_precision_gate=False, warnings=(),
    )
    relative = f"evidence/{run.run_id}.zip"
    file = root / relative
    file.parent.mkdir(parents=True)
    with ZipFile(file, "w") as archive:
        archive.writestr("manifest.json", "{}")
    return store.SavedRun(run=run, observations=(), evidence_path=relative,
                          evidence_sha256=sha256_file(file))


def test_rollback_scan_state_and_verified_backup_restore(tmp_path):
    root = tmp_path / "original"
    run = fake_run(root)
    with closing(store.connect(root, create=True)) as db:
        with pytest.raises(RuntimeError), store.transaction(db):
            store.write_run(db, run)
            raise RuntimeError("simulated interruption")
        assert store.read_run(db, run.run.run_id) is None
        assert store.last_full_scan(db, "synthetic", STAMP) is None
        with store.transaction(db):
            store.write_run(db, run)
        assert _scan_kind(db, "synthetic", datetime(2024, 3, 1, tzinfo=UTC), 20) == "cascade"
        assert _scan_kind(db, "synthetic", datetime(2024, 3, 15, tzinfo=UTC), 20) == "full"
    archive = tmp_path / "backup.zip"
    assert backup.backup(root, archive) == sha256_file(archive)
    target = tmp_path / "restored"
    assert backup.restore(archive, target) == 1
    assert store.list_runs(target) == (run,)
    result = tmp_path / "evidence.zip"
    assert backup.export(target, run.run.run_id, result) == sha256_file(result) == run.evidence_sha256
    with pytest.raises(InvalidData, match="existing"):
        backup.restore(archive, target)
    with pytest.raises(InvalidData, match="already exists"):
        backup.export(target, run.run.run_id, result)


def test_restore_rejects_path_traversal(tmp_path):
    archive = tmp_path / "unsafe.zip"
    with ZipFile(archive, "w") as zipped:
        zipped.writestr("backup-manifest.json", '{"schema_version":1,"checksums":{'
                         '"db/landwatch.sqlite3":"invalid","../escape":"invalid"}}')
        zipped.writestr("../escape", "bad")
        zipped.writestr("db/landwatch.sqlite3", "invalid data")
    with pytest.raises(InvalidData):
        backup.restore(archive, tmp_path / "restore")
    assert not (tmp_path / "escape").exists()
