"""Compare the official, hash-verified HighResNet and bicubic on one WorldStrat chip."""

import argparse
import importlib
import json
import sys
from pathlib import Path
from time import perf_counter
from types import ModuleType

import numpy as np
import rasterio
import torch
from kornia.geometry.transform import Resize
from scipy.signal import convolve2d
from torchvision.transforms import Compose, InterpolationMode, Normalize
from torchvision.transforms import Resize as ImageResize

from landwatch.hashing import sha256_file
from landwatch.paths import resolve_under

CHECKPOINT_SHA256 = "bf073a95a3d40e1c9e07806944de897c336b318e5328c55e96da82d94750edcd"
SOURCE_HASHES = {
    "src/modules.py": "481363651456e11171c7d71b80941b9e931bea38180e0be59705d2c7a89b2216",
    "src/datasources.py": "454a0d5b0618a2213a89c1a2f9eddb7f4265793cfe5f1013fe790363fa87585f",
    "src/transforms.py": "833ee048e4bd351e1eae636e7093a2809b21b0e1d2d302fb280de419cdef5a7a",
}


def upstream(root):
    for name, digest in SOURCE_HASHES.items():
        if sha256_file(resolve_under(root, name)) != digest:
            raise ValueError(f"Official source digest mismatch: {name}")
    if "src" in sys.modules:
        raise ValueError("Use a fresh process for the isolated WorldStrat validation")
    package = ModuleType("src")
    package.__path__ = [str(resolve_under(root, "src"))]
    sys.modules["src"] = package
    return importlib.import_module("src.modules"), importlib.import_module("src.datasources")


def checkpoint_model(path, modules, metadata=None):
    if sha256_file(path) != CHECKPOINT_SHA256:
        raise ValueError("The checkpoint differs from the verified WorldStrat release")
    allowlist = [
        modules.DoubleConv2d, modules.FusionBlock, modules.HighResNet, modules.OneHot,
        modules.PixelShuffleBlock, modules.RecursiveFusion, modules.ResidualBlock,
        torch.nn.PReLU, torch.nn.Sigmoid, torch.nn.Sequential, torch.nn.Conv2d,
        torch.nn.Dropout, torch.nn.Identity, torch.nn.PixelShuffle, Compose,
        (Resize, "kornia.geometry.transform.affwarp.Resize"),
    ]
    with torch.serialization.safe_globals(allowlist):
        checkpoint = torch.load(path, map_location="cpu", weights_only=True)
    if metadata is not None:
        parameters = checkpoint["hyper_parameters"]
        fields = ("input_size", "output_size", "chip_size", "dataset", "radiometry_depth",
                  "lr_bands", "lr_bands_to_use", "normalize_lr", "use_masks",
                  "w_mae", "w_mse", "w_ssim", "w_tv", "shift_px")
        metadata.update({key: parameters[key] for key in fields if key in parameters})
        metadata["transform"] = type(parameters.get("transform")).__name__
        metadata["transform_children"] = [
            type(item).__name__ for item in getattr(parameters.get("transform"), "transforms", [])
        ]
    model = checkpoint["hyper_parameters"]["backbone"]
    state = {key.removeprefix("backbone."): value for key, value in checkpoint["state_dict"].items()
             if key.startswith("backbone.")}
    model.load_state_dict(state, strict=True)
    if type(model) is not modules.HighResNet or (model.revisits, model.in_channels) != (8, 12):
        raise ValueError("Expected the published eight-revisit, twelve-band backbone")
    return model.eval()


def sample(root):
    record = json.loads((root / "acquisition.json").read_text())
    if record["split"] != "val":
        raise ValueError("Expected a site from the official validation split")
    files = {}
    for source in record["sources"]:
        for relative, evidence in source["files"].items():
            path = resolve_under(root, relative)
            if path.stat().st_size != evidence["bytes"] or sha256_file(path) != evidence["sha256"]:
                raise ValueError("WorldStrat sample digest mismatch")
            files[path.name] = path
    low, masks = [], []
    grids = set()
    for revisit in range(1, 9):
        stem = f"{record['site']}-{revisit}"
        with rasterio.open(files[stem + "-L2A_data.tiff"]) as raster:
            if raster.count != 12:
                raise ValueError("WorldStrat revisits must contain the official twelve bands")
            low.append(raster.read().astype(np.float32))
            grids.add((raster.crs, raster.transform, raster.shape))
        with rasterio.open(files[stem + "-CLM.tiff"]) as raster:
            masks.append(raster.read(1))
            if raster.shape != low[-1].shape[-2:]:
                raise ValueError("WorldStrat cloud-mask dimensions differ from the revisit")
    if len(grids) != 1:
        raise ValueError("The eight source revisits must share a grid")
    with rasterio.open(files[record["site"] + "_ps.tiff"]) as raster:
        high = raster.read([1, 2, 3]).astype(np.float32)
    return record, np.stack(low), np.stack(masks), high


def compare(root, checkpoint, source_root):
    modules, versions = upstream(source_root)
    model = checkpoint_model(checkpoint, modules)
    record, low, clouds, high = sample(root)
    resize_low = ImageResize((160, 160), interpolation=InterpolationMode.BICUBIC, antialias=True)
    resize_high = ImageResize((500, 500), interpolation=InterpolationMode.BICUBIC, antialias=True)
    nearest = ImageResize((160, 160), interpolation=InterpolationMode.NEAREST)
    validity = np.isfinite(low).all(axis=1) & (low != 0).any(axis=1) & (clouds == 0)
    valid = nearest(torch.from_numpy(validity.astype(np.float32))).bool().all(dim=0)
    normalizer = Normalize(mean=versions.JIF_S2_MEAN, std=versions.JIF_S2_STD)
    optical = resize_low(normalizer(torch.from_numpy(low)))
    target = resize_high(torch.from_numpy(high) / versions.SPOT_MAX_EXPECTED_VALUE_12_BIT).clamp(0, 1)
    clear_counts = convolve2d(valid.numpy(), np.ones((50, 50), dtype=np.int16), mode="valid")
    row, column = np.unravel_index(clear_counts.argmax(), clear_counts.shape)
    support = float(clear_counts[row, column]) / 2500
    if support < 0.8:
        raise ValueError(f"No 50-pixel chip met 80% common clear support ({support:.2%})")
    size = int(500 / 160 * 50)
    y, x = int(row * 500 / 160), int(column * 500 / 160)
    optical = optical[None, :, :, row:row+50, column:column+50].contiguous()
    target = target[None, None, :, y:y+size, x:x+size]
    score_mask = torch.nn.functional.interpolate(valid[None, None, row:row+50, column:column+50].float(),
                                                  (size, size), mode="nearest")[0, 0].bool()
    baseline = modules.BicubicUpscaledBaseline((50, 50), (size, size), (50, 50), device="cpu").eval()
    torch.set_num_threads(2)
    with torch.inference_mode():
        start = perf_counter()
        enhanced = model(optical)
        enhanced_seconds = perf_counter() - start
        start = perf_counter()
        bicubic = baseline(optical.clone())
        bicubic_seconds = perf_counter() - start
        rgb = resize_low(torch.from_numpy(low[0, [3, 2, 1]]))[:, row:row+50, column:column+50]
        physical_bicubic = torch.nn.functional.interpolate(
            rgb[None], size=(size, size), mode="bicubic", align_corners=False,
        )[None].clamp(0, 1)
    results = {}
    for name, predicted, elapsed in (("highresnet", enhanced, enhanced_seconds),
                                     ("published_bicubic", bicubic, bicubic_seconds),
                                     ("reflectance_bicubic", physical_bicubic, None)):
        if not torch.isfinite(predicted).all() or predicted.shape != target.shape:
            raise ValueError("Super-resolution produced an invalid validation output")
        difference = (predicted - target)[..., score_mask]
        mse = float(difference.square().mean())
        # The official notebook also adjusts each channel with the HR target mean.
        # Keep that explicitly target-dependent diagnostic out of the primary scores.
        adjusted_mse = float((difference - difference.mean(dim=-1, keepdim=True)).square().mean())
        valid_prediction = predicted[..., score_mask]
        results[name] = {"mae": float(difference.abs().mean()), "mse": mse,
                         "psnr_db": -10 * float(np.log10(mse)) if mse else None,
                         "target_mean_adjusted_psnr_db": -10 * float(np.log10(adjusted_mse)) if adjusted_mse else None,
                         "outside_unit_range_fraction": float(((valid_prediction < 0) | (valid_prediction > 1)).float().mean()),
                         "cpu_seconds": elapsed,
                         "value_range": [float(predicted.min()), float(predicted.max())]}
    return {"site": record["site"], "checkpoint_sha256": CHECKPOINT_SHA256,
            "parameters": sum(p.numel() for p in model.parameters()),
            "input_shape": list(optical.shape), "output_shape": list(target.shape),
            "chip_origin_in_resized_lr": [int(row), int(column)], "common_clear_fraction": support,
            "score_pixels": int(score_mask.sum()), "target_bias_adjusted": False, "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--checkpoint", required=True, type=Path)
    parser.add_argument("--upstream", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.root, args.checkpoint, args.upstream), indent=2))


if __name__ == "__main__":
    main()
