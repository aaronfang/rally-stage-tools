# SPDX-License-Identifier: GPL-3.0-or-later
"""Infer a road corridor from 25 cm transects. Positive offsets point right."""
from dataclasses import dataclass
import numpy as np


@dataclass
class Corridor:
    stations: np.ndarray
    offsets: np.ndarray
    review: np.ndarray

    def at(self, station):
        if not self.stations[0] <= station <= self.stations[-1]:
            return None
        return tuple(float(np.interp(station, self.stations, col)) for col in self.offsets.T)

    def issues(self):
        # One stop per continuous stretch of uncertain profiles.
        starts = self.review & ~np.r_[False, self.review[:-1]]
        return self.stations[starts]


def edge_scores(z, paint, half_width):
    # Fit crossfall from the inner 1.5 m. Search outwards for a sustained
    # departure from that slope and for a falling edge of the hand-painted mix.
    slope = np.median(np.diff(z[:, 21:28], axis=1) * 4, axis=1)
    slope = np.clip(slope, -.15, .15)
    candidates = np.arange(4, 22)
    distance = candidates * .25
    sides = []
    for sign in (-1, 1):
        index = 24 + sign * candidates
        inner = index - sign * 2
        outer = index + sign * 2
        local = sign * slope[:, None]
        before = abs(2 * (z[:, index] - z[:, inner]) - local)
        after = abs(2 * (z[:, outer] - z[:, index]) - local)
        bank = np.clip((after - before) / .32, 0, 1) * np.clip(1 - before / .45, 0, 1)
        fade = np.clip((paint[:, inner] - paint[:, outer]) / .55, 0, 1)
        evidence = bank + .8 * fade
        sides.append(evidence - .19 * (distance - half_width)**2)
    return distance, sides


def trace(scores):
    # Dynamic programming discourages switching between ditch banks or
    # jumping to another painted strip at a junction.
    count, width = scores.shape
    jump = np.subtract.outer(np.arange(width), np.arange(width))
    penalty = .24 * jump**2
    parent = np.empty((count, width), dtype=int)
    total = scores[0]
    for i in range(1, count):
        options = total[:, None] - penalty
        parent[i] = options.argmax(axis=0)
        total = scores[i] + options.max(axis=0)
    path = np.empty(count, dtype=int)
    path[-1] = total.argmax()
    for i in range(count - 1, 0, -1):
        path[i - 1] = parent[i, path[i]]
    return path


def infer(stations, heights, paint, width):
    if not np.isfinite(heights).all():
        missing = np.where(~np.isfinite(heights).all(axis=1))[0][0]
        raise ValueError(f'{stations[missing]:.1f} m 横断面缺失，请缩短范围或检查地形')
    distance, sides = edge_scores(heights, paint, width / 2)
    review = np.zeros(len(stations), dtype=bool)
    edges = []
    for sign, scores in zip((-1, 1), sides):
        path = trace(scores)
        raw = distance[path]
        support = scores[np.arange(len(path)), path] + .19 * (raw - width / 2)**2
        review |= (support < .36) | (path == 0) | (path == len(distance) - 1)
        smooth = np.convolve(np.pad(raw, 2, mode='edge'), [1, 2, 3, 2, 1], mode='valid') / 9
        edges.append(sign * smooth)
    left, right = edges
    center = (left + right) / 2
    review |= (abs(right - left - width) > 1.25) | (abs(center) > 1)
    return Corridor(stations, np.column_stack((left, center, right)), review)
