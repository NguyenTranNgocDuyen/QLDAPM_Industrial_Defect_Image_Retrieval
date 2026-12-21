"""Recognize an already localized keycap without using its expected slot."""

from pathlib import Path
from string import ascii_uppercase

import cv2
import numpy as np
import torch
from torch import nn

from .positions import Reading

SYMBOLS = ascii_uppercase + '?'
INPUT_SIZE = 40


def resize_keycap(crop):
    interpolation = cv2.INTER_AREA if max(crop.shape) > INPUT_SIZE else cv2.INTER_LINEAR
    return cv2.resize(crop, (INPUT_SIZE, INPUT_SIZE), interpolation=interpolation)


def keycap_network():
    layers = []
    for inputs, outputs, kernel in ((1, 16, 5), (16, 32, 3), (32, 48, 3)):
        layers += [
            nn.Conv2d(inputs, outputs, kernel, stride=2, padding=kernel // 2, bias=False),
            nn.BatchNorm2d(outputs),
            nn.ReLU(),
        ]
    return nn.Sequential(*layers, nn.Flatten(), nn.Linear(48 * 5 * 5, 96), nn.ReLU(),
                         nn.Dropout(0.15), nn.Linear(96, len(SYMBOLS)))


class TrainedKeycapReader:
    def __init__(self, weights: str | Path):
        self.network = keycap_network()
        checkpoint = torch.load(weights, map_location='cpu', weights_only=True)
        self.network.load_state_dict(checkpoint)
        self.network.eval()

    @torch.inference_mode()
    def read(self, crops):
        if not crops:
            return []
        batch = torch.from_numpy(np.stack([resize_keycap(crop) for crop in crops]))
        probabilities = self.network(batch[:, None].float() / 255).softmax(dim=1)
        scores, classes = probabilities.max(dim=1)
        return [
            Reading(SYMBOLS[index], score) if SYMBOLS[index] != '?' else None
            for index, score in zip(classes.tolist(), scores.tolist(), strict=True)
        ]
