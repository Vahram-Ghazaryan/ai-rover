"""Custom CNN + MLP MultiInputPolicy feature extractor for RoverGymEnv."""

from __future__ import annotations

import gymnasium as gym
import torch
from stable_baselines3.common.torch_layers import BaseFeaturesExtractor
from torch import nn


class RoverCNNMLPExtractor(BaseFeaturesExtractor):
    """Lightweight CNN (image) + MLP (telemetry) feature extractor for fast PPO/DQN training."""

    def __init__(
        self,
        observation_space: gym.spaces.Dict,
        cnn_dim: int = 16,
        mlp_dim: int = 64,
    ) -> None:
        super().__init__(observation_space, features_dim=cnn_dim + mlp_dim)

        img_space = observation_space.spaces["image"]
        tel_space = observation_space.spaces["telemetry"]

        # SB3 VecTransposeImage converts HWC -> CHW; handle either layout safely.
        if img_space.shape[0] in (1, 3, 4):
            n_channels = int(img_space.shape[0])
            dummy_shape = (1, *img_space.shape)
        else:
            n_channels = int(img_space.shape[2])
            dummy_shape = (1, n_channels, int(img_space.shape[0]), int(img_space.shape[1]))

        self.cnn = nn.Sequential(
            nn.Conv2d(n_channels, 8, kernel_size=7, stride=4, padding=1),
            nn.ReLU(),
            nn.Conv2d(8, 16, kernel_size=5, stride=4, padding=1),
            nn.ReLU(),
            nn.AdaptiveAvgPool2d((2, 2)),
            nn.Flatten(),
        )

        with torch.no_grad():
            n_flat = int(self.cnn(torch.zeros(dummy_shape)).shape[1])

        proj_linear = nn.Linear(n_flat, cnn_dim)
        nn.init.orthogonal_(proj_linear.weight, gain=0.1)
        nn.init.zeros_(proj_linear.bias)
        self.cnn_proj = nn.Sequential(proj_linear, nn.ReLU())

        tel_dim = int(tel_space.shape[0])
        self.telemetry_mlp = nn.Sequential(
            nn.Linear(tel_dim, mlp_dim),
            nn.ReLU(),
            nn.Linear(mlp_dim, mlp_dim),
            nn.ReLU(),
        )

    def forward(self, observations: dict[str, torch.Tensor]) -> torch.Tensor:
        img = observations["image"]
        if img.ndim == 4 and img.shape[-1] in (1, 3, 4) and img.shape[1] not in (1, 3, 4):
            img = img.permute(0, 3, 1, 2)
        if img.dtype == torch.uint8:
            img = img.float() / 255.0
        elif img.max() > 1.0:
            img = img / 255.0

        vis_feat = self.cnn_proj(self.cnn(img))
        tel_feat = self.telemetry_mlp(observations["telemetry"].float())
        return torch.cat([vis_feat, tel_feat], dim=1)
