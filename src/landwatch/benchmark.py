"""Read independently labelled and geographically separated OSCD benchmark sites."""

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

import numpy as np
from PIL import Image, UnidentifiedImageError
from pydantic import Field, ValidationError, model_validator
from shapely.geometry import box

from landwatch.contracts import Contract, RelativePath, Sha256
from landwatch.errors import InvalidData
from landwatch.hashing import sha256_file
from landwatch.paths import resolve_under

BANDS = ("B02", "B03", "B04", "B08")


class Site(Contract):
    name: str = Field(pattern=r"^[a-z0-9_]+$")
    split: Literal["train", "validation", "test"]
    before: tuple[RelativePath, RelativePath, RelativePath, RelativePath]
    after: tuple[RelativePath, RelativePath, RelativePath, RelativePath]
    dates: tuple[date, date]
    label: RelativePath
    preview: RelativePath
    extent_lonlat: tuple[float, float, float, float]
    checksums: dict[RelativePath, Sha256]

    @model_validator(mode="after")
    def check_inputs(self) -> "Site":
        west, south, east, north = self.extent_lonlat
        paths = set(self.before) | set(self.after) | {self.label, self.preview}
        if (
            not -180 <= west < east <= 180 or not -90 <= south < north <= 90
            or self.dates[0] >= self.dates[1] or len(paths) != 10 or set(self.checksums) != paths
            or tuple(Path(path).stem for path in self.before) != BANDS
            or tuple(Path(path).stem for path in self.after) != BANDS
        ):
            raise ValueError("Invalid dated benchmark site files or extent")
        return self


class Dataset(Contract):
    source: Literal["OSCD"] = "OSCD"
    product: Literal["Sentinel-2 L1C"] = "Sentinel-2 L1C"
    label_license: Literal["CC BY-NC-SA"] = "CC BY-NC-SA"
    sites: tuple[Site, ...] = Field(min_length=3)
    seed: int = Field(default=42, ge=0)

    @model_validator(mode="after")
    def check_split(self) -> "Dataset":
        if len({site.name for site in self.sites}) != len(self.sites):
            raise ValueError("A benchmark site must belong to one split only")
        if {site.split for site in self.sites} != {"train", "validation", "test"}:
            raise ValueError("All three geographic splits require sites")
        for index, site in enumerate(self.sites):
            extent = box(*site.extent_lonlat)
            for other in self.sites[:index]:
                if site.split != other.split and extent.intersects(box(*other.extent_lonlat)):
                    raise ValueError("Benchmark extents overlap across splits")
        return self


@dataclass(frozen=True)
class LabelledImage:
    site: Site
    before: np.ndarray
    after: np.ndarray
    valid: np.ndarray
    change: np.ndarray


def read_dataset(root: Path, manifest_path: str) -> Dataset:
    try:
        return Dataset.model_validate_json(resolve_under(root, manifest_path).read_bytes())
    except (OSError, ValidationError, ValueError) as exc:
        raise InvalidData(f"Could not verify benchmark manifest ({type(exc).__name__})") from None


def read_site(root: Path, site: Site) -> LabelledImage:
    arrays = {}
    try:
        for relative, expected in site.checksums.items():
            path = resolve_under(root, relative)
            if sha256_file(path) != expected:
                raise InvalidData(f"Benchmark file checksum mismatch for {site.name}")
            with Image.open(path) as image:
                if image.width * image.height > 4_000_000:
                    raise InvalidData(f"Benchmark raster exceeds the bounded site size: {site.name}")
                arrays[relative] = np.asarray(image.convert("RGB") if relative == site.preview else image)
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise InvalidData(f"Unreadable benchmark raster for {site.name} ({type(exc).__name__})") from None
    label = arrays[site.label]
    preview = arrays[site.preview]
    if (
        label.ndim != 2 or not np.issubdtype(label.dtype, np.unsignedinteger)
        or preview.shape != (*label.shape, 3)
    ):
        raise InvalidData(f"Unexpected label dimensions for {site.name}")
    codes = set(np.unique(label))
    if codes <= {1, 2}:
        change = label == 2
    elif codes <= {0, 1}:
        change = label == 1
    else:
        raise InvalidData(f"Unsupported OSCD label codes for {site.name}")
    black = (preview == 0).all(axis=2)
    white = (preview == 255).all(axis=2)
    if np.any((black & change) | (white & ~change)):
        raise InvalidData(f"TIFF codes disagree with the benchmark preview for {site.name}")
    for relative in (*site.before, *site.after):
        values = arrays[relative]
        if values.shape != label.shape or not np.issubdtype(values.dtype, np.unsignedinteger):
            raise InvalidData(f"Image dimensions or encoding differ from the OSCD label for {site.name}")
    before = np.stack([arrays[path] for path in site.before]).astype(np.float32) / 10000
    after = np.stack([arrays[path] for path in site.after]).astype(np.float32) / 10000
    # Some author PNGs contain anti-aliased edges. Keep only unambiguous labels.
    valid = (before > 0).all(axis=0) & (after > 0).all(axis=0) & (black | white)
    if not ((valid & change).any() and (valid & ~change).any()):
        raise InvalidData(f"Benchmark site lacks both classes on valid pixels: {site.name}")
    return LabelledImage(site, before, after, valid, change)
