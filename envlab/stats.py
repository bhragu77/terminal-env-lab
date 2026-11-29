"""Evaluation statistics, standard library only."""
from __future__ import annotations

import math
import random
from typing import Dict, List, Optional, Sequence, Tuple


def mean(xs: Sequence[float]) -> float:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


def variance(xs: Sequence[float]) -> float:
    """Sample variance (n-1). nan for n < 2."""
    xs = list(xs)
    n = len(xs)
    if n < 2:
        return float("nan")
    m = sum(xs) / n
    return sum((x - m) ** 2 for x in xs) / (n - 1)


def pop_variance(xs: Sequence[float]) -> float:
    xs = list(xs)
    if not xs:
        return float("nan")
    m = sum(xs) / len(xs)
    return sum((x - m) ** 2 for x in xs) / len(xs)


def pass_at_k(n: int, c: int, k: int) -> float:
    """Unbiased pass@k (Chen et al. 2021): 1 - C(n-c,k)/C(n,k), stable product form."""
    if k <= 0 or n <= 0:
        raise ValueError("need n>0, k>0")
    if k > n:
        raise ValueError("k > n")
    if c < 0 or c > n:
        raise ValueError("0 <= c <= n")
    if n - c < k:
        return 1.0
    if k == 1:
        return c / float(n)  # exact; the product form accumulates float error
    prod = 1.0
    for i in range(n - c + 1, n + 1):
        prod *= 1.0 - k / float(i)
    return 1.0 - prod


def wilson_ci(successes: int, n: int, z: float = 1.959963984540054) -> Tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = successes / float(n)
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def _quantile(sorted_xs: List[float], q: float) -> float:
    if not sorted_xs:
        return float("nan")
    pos = q * (len(sorted_xs) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_xs[lo]
    return sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * (pos - lo)


def cluster_bootstrap_ci(clusters: Sequence[Sequence[float]], stat=None, n_boot: int = 2000,
                         alpha: float = 0.05, seed: int = 0) -> Tuple[float, float]:
    """Percentile bootstrap that resamples INSTANCES (clusters), not attempts:
    attempts on the same instance are correlated, so resampling them
    independently would make the CI too narrow.

    Default statistic: mean over clusters of the per-cluster mean.
    """
    clusters = [list(c) for c in clusters if len(c) > 0]
    if not clusters:
        return (float("nan"), float("nan"))
    if stat is None:
        def stat(cs):
            return sum(sum(c) / len(c) for c in cs) / len(cs)
    r = random.Random(seed)
    m = len(clusters)
    vals = []
    for _ in range(n_boot):
        sample = [clusters[r.randrange(m)] for _ in range(m)]
        vals.append(stat(sample))
    vals.sort()
    return (_quantile(vals, alpha / 2), _quantile(vals, 1 - alpha / 2))


def sample_size_for_proportion(p: float = 0.5, margin: float = 0.05, z: float = 1.959963984540054) -> int:
    """Independent samples needed for a +/- margin normal-approx CI on a proportion."""
    if margin <= 0:
        raise ValueError("margin must be > 0")
    return int(math.ceil(z * z * p * (1 - p) / (margin * margin)))


def percent_agreement(a: Sequence, b: Sequence) -> float:
    if len(a) != len(b):
        raise ValueError("length mismatch")
    if not a:
        return float("nan")
    return sum(1 for x, y in zip(a, b) if x == y) / float(len(a))


def cohens_kappa(a: Sequence, b: Sequence) -> float:
    """Cohen's kappa for two raters over the same items. nan when undefined
    (no items, or expected agreement == 1, e.g. both raters constant)."""
    if len(a) != len(b):
        raise ValueError("length mismatch")
    n = len(a)
    if n == 0:
        return float("nan")
    labels = sorted(set(a) | set(b), key=str)
    po = sum(1 for x, y in zip(a, b) if x == y) / float(n)
    pe = 0.0
    for lab in labels:
        pa = sum(1 for x in a if x == lab) / float(n)
        pb = sum(1 for y in b if y == lab) / float(n)
        pe += pa * pb
    if abs(1.0 - pe) < 1e-12:
        return float("nan")
    return (po - pe) / (1.0 - pe)


def kappa_bootstrap_ci(a: Sequence, b: Sequence, n_boot: int = 2000, alpha: float = 0.05,
                       seed: int = 0) -> Tuple[float, float]:
    n = len(a)
    if n == 0:
        return (float("nan"), float("nan"))
    r = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        idx = [r.randrange(n) for _ in range(n)]
        k = cohens_kappa([a[i] for i in idx], [b[i] for i in idx])
        if not math.isnan(k):
            vals.append(k)
    if not vals:
        return (float("nan"), float("nan"))
    vals.sort()
    return (_quantile(vals, alpha / 2), _quantile(vals, 1 - alpha / 2))


def interpret_kappa(k: float) -> str:
    """Landis & Koch (1977) bands."""
    if k is None or (isinstance(k, float) and math.isnan(k)):
        return "undefined"
    if k < 0:
        return "poor"
    if k <= 0.20:
        return "slight"
    if k <= 0.40:
        return "fair"
    if k <= 0.60:
        return "moderate"
    if k <= 0.80:
        return "substantial"
    return "almost perfect"


def fmt_ci(ci: Tuple[float, float], digits: int = 2) -> str:
    lo, hi = ci
    if math.isnan(lo) or math.isnan(hi):
        return "n/a"
    return "[%.*f, %.*f]" % (digits, lo, digits, hi)


def fmt(x: Optional[float], digits: int = 3) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    return "%.*f" % (digits, x)


def summarize_counts(xs: Sequence[str]) -> Dict[str, int]:
    out = {}  # type: Dict[str, int]
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))
