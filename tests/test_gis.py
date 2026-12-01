import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from shapely.geometry import Polygon, box

from landwatch.config import load_settings
from landwatch.errors import AccessBlocked, InvalidData
from landwatch.gis import (
    WGS84,
    build_aoi,
    load_reference,
    load_study_area,
    project,
    study_grid,
)


def write_reference(path, *, metadata=None):
    invalid = Polygon([(0, 0), (2, 2), (2, 0), (0, 2), (0, 0)])
    table = pa.table({
        "taluka": ["Taluk"] * 4, "village": ["Village"] * 4,
        "survey": ["001", "001", "002", "003"], "subdiv": ["0", "0", "", "01"],
        "geometry": [box(0, 0, 1, 1).wkb, box(0, 0, 1, 1).wkb, invalid.wkb, b"bad"],
    })
    pq.write_table(table.replace_schema_metadata(metadata), path)


def test_reference_parquet_audit_quarantines_missing_crs_and_ambiguous_keys(tmp_path):
    source = tmp_path / "reference.parquet"
    write_reference(source)
    parcels, audit = load_reference(source, source_ref="fixture", source_date="2024")
    assert (audit.rows, audit.unique_keys, audit.invalid_geometries) == (4, 3, 2)
    assert (audit.duplicate_key_rows, audit.excess_duplicate_rows) == (2, 1)
    assert audit.source_crs is None
    assert audit.quarantined_rows == 4
    assert parcels[0].survey == "001"
    assert parcels[0].qa_flags == ("unknown_crs", "duplicate_key")
    assert parcels[-1].qa_flags == ("unknown_crs", "invalid_geometry")


def test_geoparquet_declared_metadata_identifies_crs(tmp_path):
    path = tmp_path / "reference.parquet"
    metadata = {
        "version": "1.1.0", "primary_column": "geometry",
        "columns": {"geometry": {"encoding": "WKB"}},
    }
    write_reference(path, metadata={b"geo": json.dumps(metadata).encode()})
    _, audit = load_reference(path, source_ref="fixture", source_date="2024")
    assert audit.source_crs == WGS84
    metadata["columns"]["geometry"]["crs"] = "invalid"
    write_reference(path, metadata={b"geo": json.dumps(metadata).encode()})
    with pytest.raises(InvalidData, match="GeoParquet"):
        load_reference(path, source_ref="fixture", source_date="2024")


def test_independent_study_has_metric_grid_and_rejects_verified_mode():
    from pathlib import Path

    settings = load_settings(Path("configs/amone.yaml"))
    study = load_study_area(Path(settings.research_aoi_path))
    roi = build_aoi(study, "research")
    grid = study_grid(roi, 256, 10)
    assert roi.is_valid
    assert grid.crs == "EPSG:32643"
    assert grid.affine == (10, 0, 389460, 0, -10, 1718900)
    rect = box(73.98, 15.52, 73.99, 15.53)
    converted = project(project(rect, WGS84, grid.crs), grid.crs, WGS84)
    assert rect.bounds == pytest.approx(converted.bounds, abs=1e-8)
    with pytest.raises(AccessBlocked, match="eligible"):
        build_aoi(study, "verified")
