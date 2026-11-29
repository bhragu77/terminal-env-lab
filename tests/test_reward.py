import math

import pytest

from envlab import reward


def test_binary_and_partial():
    assert reward.binary(True) == 1.0
    assert reward.binary(True, disqualified=True) == 0.0
    assert reward.partial(1.0, True, 0.5) == 1.0
    assert reward.partial(0.62, False, 0.62) == 0.0          # do-nothing earns nothing
    assert reward.partial(0.81, False, 0.62) == pytest.approx(0.9 * 0.19 / 0.38)
    assert reward.partial(0.3, False, 0.62) == 0.0            # making things worse clamps at 0
    assert reward.partial(0.99, False, 0.0) == pytest.approx(0.891)
    assert reward.partial(0.99, False, 0.0, disqualified=True) == 0.0
    assert reward.partial(1.0, False, 1.0) == 0.0


def test_group_advantages_equal_group_is_zero():
    assert reward.group_advantages([1, 1, 1, 1]) == [0.0] * 4
    assert reward.group_advantages([0, 0, 0]) == [0.0] * 3
    assert reward.group_advantages([0.3, 0.3], std_norm=False) == [0.0, 0.0]
    assert not reward.group_has_signal([1, 1, 1])


def test_group_advantages_mixed():
    adv = reward.group_advantages([1, 0, 0, 0])
    # mean 0.25, population std sqrt(0.1875)
    sd = math.sqrt(0.1875)
    assert adv[0] == pytest.approx(0.75 / sd)
    assert adv[1] == pytest.approx(-0.25 / sd)
    assert sum(adv) == pytest.approx(0.0)
    assert reward.group_advantages([1, 0, 0, 0], std_norm=False) == pytest.approx([0.75, -0.25, -0.25, -0.25])
    assert reward.group_has_signal([1, 0])
