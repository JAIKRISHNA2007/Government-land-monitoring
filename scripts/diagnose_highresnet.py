"""Check published WorldStrat preprocessing and input-only radiometry controls."""

import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np
import torch
from acquire_highresnet_stacks import BAND_ORDER
from scipy.signal import convolve2d
from torch.nn.functional import interpolate
from torchvision.transforms import InterpolationMode, Normalize, Resize
from validate_highresnet import CHECKPOINT_SHA256, checkpoint_model, sample, upstream

from landwatch.hashing import sha256_file

REVIEWED_SOURCE_HASHES = {
    "Inference.ipynb": "61a1825cbaffd6c2223454f8af8662185437096b31d71ecbc02f01a64704e6e5",
    "src/datasets.py": "d978763156bc56c791f4683c2d773d6b3452b18b50014d9d84cbcd8c4e434982",
    "src/lightning_modules.py": "0fd965f72c1ab1d5f35bfb8833bfc673844e5513b09b1ad63655a2fc34f4ef2c",
    "src/train.py": "c1bd144f289a0c66da1057b5c1b4a657182fae5e795e9d260f2eb9206099c716",
}


def spread(values, mask):
    samples = values[..., mask]
    return {"range_per_rgb_band": torch.stack([samples.amin(dim=-1), samples.amax(dim=-1)], dim=-1).tolist(),
            "mean_per_rgb_band": samples.mean(dim=-1).tolist(),
            "outside_unit_range_fraction": float(((samples < 0) | (samples > 1)).float().mean())}


def anchors(optical_rgb, output, clear, mask):
    median = optical_rgb.median(dim=0).values
    first = interpolate(optical_rgb[:1], output.shape[-2:], mode="bicubic", align_corners=False)[0]
    composite = interpolate(median[None], output.shape[-2:], mode="bicubic", align_corners=False)[0]
    offset = median[:, clear].mean(dim=-1) - output[:, mask].mean(dim=-1)
    return output + offset[:, None, None], first, composite, median, offset


def diagnose(root, checkpoint, source, minimum_support=0.8):
    for name, digest in REVIEWED_SOURCE_HASHES.items():
        if sha256_file(source / name) != digest:
            raise ValueError(f"WorldStrat review source hash differs for {name}")
    modules, versions = upstream(source)
    metadata = {}
    model = checkpoint_model(checkpoint, modules, metadata)
    record, low, clouds, high = sample(root)
    valid = np.isfinite(low).all(axis=1) & (low != 0).any(axis=1) & (clouds == 0)
    valid = Resize((160, 160), interpolation=InterpolationMode.NEAREST)(torch.as_tensor(valid)).all(dim=0)
    counts = convolve2d(valid.numpy(), np.ones((50, 50), dtype=np.int16), mode="valid")
    row, col = map(int, np.unravel_index(counts.argmax(), counts.shape))
    support = float(counts[row, col]) / 2500
    if support < minimum_support:
        raise ValueError(f"No qualified 50-pixel chip; best clear support was {support:.2%}")
    window = (..., slice(row, row + 50), slice(col, col + 50))
    clear = valid[window]
    hr_size = (156, 156)
    mask = interpolate(clear[None, None].float(), hr_size, mode="nearest")[0, 0].bool()
    bands = versions.S2_ALL_12BANDS["true_color_zero_index"]
    normalizer = Normalize(versions.JIF_S2_MEAN, versions.JIF_S2_STD)
    report = {}
    torch.set_num_threads(2)
    with torch.inference_mode():
        for label, mode in (("publisher_bilinear", InterpolationMode.BILINEAR),
                            ("bicubic_preprocessing_sensitivity", InterpolationMode.BICUBIC)):
            to_lr = Resize((160, 160), mode, antialias=True)
            to_hr = Resize((500, 500), mode, antialias=True)
            raw = torch.as_tensor(low)
            inputs = to_lr(normalizer(raw))[window][None].contiguous()
            optical_rgb = to_lr(raw[:, bands])[window]
            x, y = int(col * 500 / 160), int(row * 500 / 160)
            truth = to_hr(torch.as_tensor(high.astype(np.int32)) / versions.SPOT_MAX_EXPECTED_VALUE_12_BIT)
            truth = truth.clamp(0, 1)[:, y:y+156, x:x+156]
            start = perf_counter()
            output = model(inputs)[0, 0]
            seconds = perf_counter() - start
            # Fix a single additive RGB offset from the LR median over supported pixels.
            # The HR target is read only by the scoring loop.
            anchored, first, composite, median, offset = anchors(optical_rgb, output, clear, mask)
            rows = {}
            for name, pixels in (("raw_checkpoint", output), ("first_revisit_bicubic", first),
                                 ("same_stack_median_bicubic", composite), ("lr_mean_anchored", anchored)):
                if not torch.isfinite(pixels).all() or pixels.shape != truth.shape:
                    raise ValueError("WorldStrat output disagrees with the published chip shape")
                difference = (pixels - truth)[:, mask]
                rmse = float(difference.square().mean().sqrt())
                down = interpolate(pixels[None], (50, 50), mode="area")[0]
                rows[name] = spread(pixels, mask) | {
                    "mae": float(difference.abs().mean()),
                    "psnr_db": -20 * float(np.log10(rmse)) if rmse else None,
                    "mean_abs_lr_consistency_error": float((down - median)[:, clear].abs().mean()),
                }
            report[label] = {"results": rows, "raw_cpu_seconds": seconds, "lr_rgb_offset": offset.tolist()}
    return {"site": record["site"], "checkpoint_sha256": CHECKPOINT_SHA256, "hyperparameters": metadata,
            "head_layers": [type(layer).__name__ for layer in model.sr.modules()],
            "reviewed_upstream_source_sha256": REVIEWED_SOURCE_HASHES,
            "chip_origin_in_resized_lr": [row, col], "all_eight_clear_fraction": support,
            "scored_pixels": int(mask.sum()), "hr_target_used_only_for_scoring": True,
            "runs": report}


def diagnose_temporal(root, checkpoint, source):
    record = json.loads((root / "stack-manifest.json").read_text())
    if record["split"] != "train" or record["band_order"] != list(BAND_ORDER):
        raise ValueError("Temporal diagnostic requires the pinned band order on a training site")
    from landwatch.paths import resolve_under

    path = resolve_under(root, record["file"])
    if sha256_file(path) != record["sha256"]:
        raise ValueError("Temporal stack checksum mismatch")
    with np.load(path, allow_pickle=False) as data:
        values = torch.as_tensor(data["reflectance"])
        clear = torch.as_tensor(data["shared_valid"])
    if values.shape != (2, 8, 12, 50, 50) or clear.shape != (50, 50) or float(clear.float().mean()) < 0.8:
        raise ValueError("Temporal inference requires two full qualified eight-revisit chips")
    for months, scenes in zip(record["stable_bracketing_months"], record["scenes"], strict=True):
        dates = {scene["datetime"][:10] for scene in scenes}
        if len(scenes) != 8 or len(dates) != 8 or any(date[:7].replace("-", "_") not in months for date in dates):
            raise ValueError("Temporal revisits must be distinct and within their label windows")
    modules, versions = upstream(source)
    model = checkpoint_model(checkpoint, modules)
    normalizer = Normalize(versions.JIF_S2_MEAN, versions.JIF_S2_STD)
    rgb_bands = versions.S2_ALL_12BANDS["true_color_zero_index"]
    prepared = normalizer(values.flatten(0, 1)).reshape_as(values)
    prepared = torch.where(torch.isfinite(prepared), prepared, 0)
    mask = interpolate(clear[None, None].float(), (156, 156), mode="nearest")[0, 0].bool()
    result = []
    temporal = {}
    torch.set_num_threads(2)
    with torch.inference_mode():
        for side in range(2):
            start = perf_counter()
            raw = model(prepared[side:side+1].contiguous())[0, 0]
            elapsed = perf_counter() - start
            optical_rgb = torch.where(torch.isfinite(values[side, :, rgb_bands]), values[side, :, rgb_bands], 0)
            anchored, first, composite, median, offset = anchors(optical_rgb, raw, clear, mask)
            rows = {}
            for label, image in (("raw_checkpoint", raw), ("first_revisit_bicubic", first),
                                 ("same_stack_median_bicubic", composite), ("lr_mean_anchored", anchored)):
                if not torch.isfinite(image).all():
                    raise ValueError("Nonfinite temporal RGB output")
                temporal.setdefault(label, []).append(image)
                downsampled = interpolate(image[None], (50, 50), mode="area")[0]
                rows[label] = spread(image, mask) | {
                    "mean_abs_lr_consistency_error": float((downsampled - median)[:, clear].abs().mean()),
                }
            result.append({"raw_cpu_seconds": elapsed, "lr_rgb_offset": offset.tolist(), "checks": rows})
    return {"site": record["site"], "stack_sha256": record["sha256"], "checkpoint_sha256": CHECKPOINT_SHA256,
            "acquisition_support": float(clear.float().mean()), "evaluated_pixels": int(mask.sum()),
            "nonfinite_input_samples_filled_with_normalized_zero": int((~torch.isfinite(values)).sum()),
            "before_after": result, "absolute_temporal_rgb_difference": {
                label: float((after - before)[:, mask].abs().mean()) for label, (before, after) in temporal.items()
            }, "hr_targets_used": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--temporal", action="store_true")
    args = parser.parse_args()
    analyze = diagnose_temporal if args.temporal else diagnose
    print(json.dumps(analyze(args.root, args.checkpoint, args.upstream), indent=2))


if __name__ == "__main__":
    main()
