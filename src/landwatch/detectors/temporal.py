"""Offline-only teacher and temporal student for the Method B research experiment."""

import torch
import torch.nn.functional as F
from torch import nn
from torchvision.models import ResNet18_Weights, resnet18


def _block(in_channels: int, out_channels: int) -> nn.Sequential:
    return nn.Sequential(
        nn.Conv2d(in_channels, out_channels, 3, padding=1, bias=False),
        nn.BatchNorm2d(out_channels), nn.ReLU(),
        nn.Conv2d(out_channels, out_channels, 3, padding=1, bias=False),
        nn.BatchNorm2d(out_channels), nn.ReLU(),
    )


def _decode(values: torch.Tensor, skip: torch.Tensor, block: nn.Module) -> torch.Tensor:
    upsampled = F.interpolate(values, size=skip.shape[-2:], mode="bilinear", align_corners=False)
    return block(torch.cat((upsampled, skip), dim=1))


class OccupancyTeacher(nn.Module):
    def __init__(self, weights: ResNet18_Weights | None) -> None:
        super().__init__()
        encoder = resnet18(weights=weights)
        self.stem = nn.Sequential(encoder.conv1, encoder.bn1, encoder.relu)
        self.level1 = nn.Sequential(encoder.maxpool, encoder.layer1)
        self.level2, self.level3, self.level4 = encoder.layer2, encoder.layer3, encoder.layer4
        self.decode3 = _block(512 + 256, 128)
        self.decode2 = _block(128 + 128, 64)
        self.decode1 = _block(64 + 64, 32)
        self.decode0 = _block(32 + 64, 16)
        self.logits = nn.Conv2d(16, 1, 1)
        self.register_buffer("mean", torch.tensor([0.485, 0.456, 0.406])[None, :, None, None])
        self.register_buffer("std", torch.tensor([0.229, 0.224, 0.225])[None, :, None, None])

    def forward(self, rgb: torch.Tensor) -> torch.Tensor:
        stem = self.stem((rgb - self.mean) / self.std)
        level1 = self.level1(stem)
        level2 = self.level2(level1)
        level3 = self.level3(level2)
        result = _decode(self.level4(level3), level3, self.decode3)
        result = _decode(result, level2, self.decode2)
        result = _decode(result, level1, self.decode1)
        result = _decode(result, stem, self.decode0)
        return F.interpolate(self.logits(result), size=rgb.shape[-2:], mode="bilinear", align_corners=False)


class TemporalStudent(nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.level1 = _block(5, 16)
        self.level2 = _block(16, 32)
        self.level3 = _block(32, 64)
        self.fusion = _block(64 * 3, 64)
        self.decode2 = _block(64 + 32 * 3, 32)
        self.decode1 = _block(32 + 16 * 3, 16)
        self.logits = nn.Conv2d(16, 3, 1)

    def _encode(self, values: torch.Tensor) -> tuple[torch.Tensor, ...]:
        first = self.level1(values)
        second = self.level2(F.max_pool2d(first, 2))
        third = self.level3(F.max_pool2d(second, 2))
        return first, second, third

    def forward(self, before: torch.Tensor, after: torch.Tensor) -> torch.Tensor:
        before_levels, after_levels = self._encode(before), self._encode(after)
        first, second, third = (torch.cat((a, b, (b - a).abs()), dim=1)
                                for a, b in zip(before_levels, after_levels, strict=True))
        result = _decode(self.fusion(third), second, self.decode2)
        return self.logits(_decode(result, first, self.decode1))


def masked_objective(logits: torch.Tensor, target: torch.Tensor, valid: torch.Tensor,
                     *, dice: bool = True) -> torch.Tensor:
    valid = valid.expand_as(logits).bool()
    safe_target = torch.where(valid, target, 0)
    safe_logits = torch.where(valid, logits, 0)
    cross_entropy = F.binary_cross_entropy_with_logits(safe_logits, safe_target, reduction="none")
    objective = (cross_entropy * valid).sum() / valid.sum().clamp_min(1)
    if dice:
        probability = safe_logits.sigmoid() * valid
        overlap = (probability * safe_target).sum()
        objective = objective + 1 - (2 * overlap + 1) / (probability.sum() + safe_target.sum() + 1)
    return objective


def distillation_objective(
    outputs: torch.Tensor, change: torch.Tensor, valid: torch.Tensor,
    teacher_occupancy: torch.Tensor | None,
) -> torch.Tensor:
    objective = masked_objective(outputs[:, 2:], change, valid)
    if teacher_occupancy is not None:
        objective = objective + 0.5 * masked_objective(
            outputs[:, :2], teacher_occupancy, valid, dice=False,
        )
    return objective
