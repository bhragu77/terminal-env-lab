import math

import pytest

from envlab import stats


def test_pass_at_k_known_values():
    assert stats.pass_at_k(10, 0, 1) == 0.0
    assert stats.pass_at_k(10, 10, 5) == 1.0
    assert stats.pass_at_k(10, 3, 1) == pytest.approx(0.3)
    # 1 - C(7,2)/C(10,2) = 1 - 21/45
    assert stats.pass_at_k(10, 3, 2) == pytest.approx(1 - 21 / 45)
    # 1 - C(5,3)/C(8,3) = 1 - 10/56
    assert stats.pass_at_k(8, 3, 3) == pytest.approx(1 - 10 / 56)
    # n - c < k => certain
    assert stats.pass_at_k(5, 3, 3) == 1.0
    with pytest.raises(ValueError):
        stats.pass_at_k(3, 1, 4)


def test_pass_at_k_matches_comb_formula():
    for n in range(1, 12):
        for c in range(0, n + 1):
            for k in range(1, n + 1):
                exact = 1 - (math.comb(n - c, k) / math.comb(n, k))
                assert stats.pass_at_k(n, c, k) == pytest.approx(exact, abs=1e-12)


def test_wilson_known_values():
    lo, hi = stats.wilson_ci(5, 10)
    assert lo == pytest.approx(0.2366, abs=1e-4)
    assert hi == pytest.approx(0.7634, abs=1e-4)
    lo, hi = stats.wilson_ci(0, 10)
    assert lo == 0.0 and hi == pytest.approx(0.2775, abs=1e-4)
    assert all(math.isnan(x) for x in stats.wilson_ci(0, 0))


def test_mean_variance_sample_size():
    assert stats.mean([1, 2, 3]) == 2
    assert stats.variance([1, 2, 3, 4]) == pytest.approx(5 / 3)
    assert math.isnan(stats.variance([1]))
    assert stats.sample_size_for_proportion(0.5, 0.05) == 385
    assert stats.sample_size_for_proportion(0.5, 0.10) == 97


def test_kappa_known_values():
    # classic 2x2: a=20 (yes,yes), b=5, c=10, d=15 -> po=0.7, pe=0.5 -> kappa=0.4
    a = [1] * 20 + [1] * 5 + [0] * 10 + [0] * 15
    b = [1] * 20 + [0] * 5 + [1] * 10 + [0] * 15
    assert stats.percent_agreement(a, b) == pytest.approx(0.7)
    assert stats.cohens_kappa(a, b) == pytest.approx(0.4)
    assert stats.cohens_kappa([1, 0, 1, 0], [1, 0, 1, 0]) == pytest.approx(1.0)
    assert stats.cohens_kappa([1, 0, 1, 0], [0, 1, 0, 1]) == pytest.approx(-1.0)
    assert math.isnan(stats.cohens_kappa([1, 1, 1], [1, 1, 1]))  # undefined
    assert stats.interpret_kappa(0.4) == "fair"
    assert stats.interpret_kappa(0.61) == "substantial"
    assert stats.interpret_kappa(float("nan")) == "undefined"
    lo, hi = stats.kappa_bootstrap_ci(a, b, n_boot=500, seed=1)
    assert lo < 0.4 < hi


def test_cluster_bootstrap_wider_than_naive_for_correlated_attempts():
    # 10 instances, each all-pass or all-fail: attempts are perfectly correlated.
    clusters = [[1.0] * 8 if i % 2 else [0.0] * 8 for i in range(10)]
    lo, hi = stats.cluster_bootstrap_ci(clusters, n_boot=2000, seed=0)
    wlo, whi = stats.wilson_ci(40, 80)
    assert (hi - lo) > (whi - wlo)
    assert stats.cluster_bootstrap_ci(clusters, seed=3) == stats.cluster_bootstrap_ci(clusters, seed=3)
