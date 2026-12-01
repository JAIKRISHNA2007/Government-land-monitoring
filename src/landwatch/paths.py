"""Portable data paths and the prototype's on-disk directory layout."""

from pathlib import Path, PureWindowsPath

from landwatch.errors import InvalidData

DATA_DIRECTORIES = (
    "raw", "aligned", "vectors", "labels", "models", "evidence", "manifests", "cache", "db",
)


def relative_path(value: str) -> str:
    parts = value.split("/")
    if any(
        not part
        or part in {".", ".."}
        or part.endswith((" ", "."))
        or PureWindowsPath(part).is_reserved()
        or any(char in '<>:"\\|?*' or ord(char) < 32 for char in part)
        for part in parts
    ):
        raise ValueError("Use a safe portable relative path")
    return value


def resolve_under(root: Path, value: str) -> Path:
    base = root.resolve()
    target = base.joinpath(relative_path(value)).resolve()
    if not target.is_relative_to(base):
        raise InvalidData("Data path resolves outside its configured root")
    return target


def initialize_data_root(root: Path) -> None:
    """Create the standard directories after checking for escaping symlinks."""
    directories = [resolve_under(root, directory) for directory in DATA_DIRECTORIES]
    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)
