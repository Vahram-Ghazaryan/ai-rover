"""Multi-modal CNN architectures for Phase 2 Behavioral Cloning and Terrain Classification."""

from __future__ import annotations

import torch
from torch import nn
from torchvision import models

SUPPORTED_BACKBONES: tuple[str, ...] = (
    "mobilenet_v3_small",
    "mobilenet_v3_large",
    "efficientnet_b0",
    "resnet18",
)


def _build_backbone(name: str, pretrained: bool) -> tuple[nn.Module, int]:
    """Instantiate a torchvision vision backbone with its classifier removed."""
    key = name.lower()
    if key == "mobilenet_v3_small":
        weights = models.MobileNet_V3_Small_Weights.DEFAULT if pretrained else None
        net = models.mobilenet_v3_small(weights=weights)
        feat_dim = net.classifier[0].in_features
        net.classifier = nn.Identity()
        return net, feat_dim

    if key == "mobilenet_v3_large":
        weights = models.MobileNet_V3_Large_Weights.DEFAULT if pretrained else None
        net = models.mobilenet_v3_large(weights=weights)
        feat_dim = net.classifier[0].in_features
        net.classifier = nn.Identity()
        return net, feat_dim

    if key == "efficientnet_b0":
        weights = models.EfficientNet_B0_Weights.DEFAULT if pretrained else None
        net = models.efficientnet_b0(weights=weights)
        feat_dim = net.classifier[1].in_features
        net.classifier = nn.Identity()
        return net, feat_dim

    if key == "resnet18":
        weights = models.ResNet18_Weights.DEFAULT if pretrained else None
        net = models.resnet18(weights=weights)
        feat_dim = net.fc.in_features
        net.fc = nn.Identity()
        return net, feat_dim

    raise ValueError(
        f"Unsupported backbone '{name}'. Choose from: {', '.join(SUPPORTED_BACKBONES)}"
    )


class BehavioralCloningNet(nn.Module):
    """Fuses 224x224 RGB visual features with 3D telemetry to predict action, speed, and terrain."""

    def __init__(
        self,
        backbone: str = "mobilenet_v3_small",
        num_actions: int = 5,
        num_terrains: int = 3,
        pretrained: bool = False,
        dropout: float = 0.2,
    ) -> None:
        super().__init__()
        self.backbone_name = backbone.lower()
        self.vision_backbone, vision_dim = _build_backbone(self.backbone_name, pretrained=pretrained)

        self.telemetry_mlp = nn.Sequential(
            nn.Linear(3, 32),
            nn.ReLU(inplace=True),
            nn.Linear(32, 32),
            nn.ReLU(inplace=True),
        )

        fused_dim = vision_dim + 32
        self.fusion = nn.Sequential(
            nn.Linear(fused_dim, 256),
            nn.ReLU(inplace=True),
            nn.Dropout(p=dropout),
        )

        self.action_head = nn.Linear(256, num_actions)
        self.speed_head = nn.Sequential(
            nn.Linear(256, 1),
            nn.Sigmoid(),
        )
        self.terrain_head = nn.Linear(256, num_terrains)

    def forward(
        self, image: torch.Tensor, telemetry: torch.Tensor
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        v_feat = self.vision_backbone(image)
        t_feat = self.telemetry_mlp(telemetry)
        fused = self.fusion(torch.cat([v_feat, t_feat], dim=1))
        action_logits = self.action_head(fused)
        speed_pred = self.speed_head(fused).squeeze(-1)
        terrain_logits = self.terrain_head(fused)
        return action_logits, speed_pred, terrain_logits
