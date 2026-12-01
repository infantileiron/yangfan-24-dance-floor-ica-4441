from random import Random

from .demo import MIXING

# Successor harness: channels physically reordered, one reversed, different
# gains and a shifted zero relative to the old board.
NEW_PERMUTATION = (2, 0, 3, 1)
NEW_POLARITY = (1, -1, 1, 1)
NEW_SLOPE = (1.15, 0.85, 1.3, 0.95)
NEW_ZERO = (0.4, -0.35, 0.2, -0.15)


def _pressures(rng, count):
    for _ in range(count):
        left = rng.choice((-1, 1)) * min(7, rng.expovariate(0.65))
        right = rng.choice((-1, 1)) * min(7, rng.expovariate(0.85))
        yield left, right


def new_bridge(left, right):
    old = [a * left + b * right for a, b in MIXING]
    new = [0.0] * 4
    for channel in range(4):
        new[NEW_PERMUTATION[channel]] = NEW_POLARITY[channel] * NEW_SLOPE[channel] * old[channel] + NEW_ZERO[channel]
    return new


def calibration_rows():
    rng = Random(241207)
    rows = []
    for split, tag, count in (("参考", "C", 32), ("留出", "V", 16), ("待处理", "Q", 4)):
        for idx in range(count):
            if tag == "Q":
                left, right = [(3.6, 0.3), (0.2, 3.9), (2.9, 3.1), (0.3, 1.8)][idx]
            else:
                left, right = next(_pressures(rng, 1))
            row = {"sample_id": f"TX-{tag}{idx + 1:02d}", "split": split,
                   "left_ref": left if tag != "Q" else None,
                   "right_ref": right if tag != "Q" else None}
            for channel, (a, b) in enumerate(MIXING, 1):
                row[f"bridge_{channel}"] = round(a * left + b * right + rng.gauss(0, 0.025), 4)
            for channel, value in enumerate(new_bridge(left, right), 1):
                row[f"new_bridge_{channel}"] = round(value + rng.gauss(0, 0.025), 4)
            rows.append(row)
    return rows
