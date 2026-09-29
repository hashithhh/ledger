"""Metric functions against hand-computed values."""
import math

import numpy as np
import pytest

import ledger_judge_probe as probe


def test_sd_sample():
    # mean 0.4; squared deviations 0.04 + 0 + 0.04 = 0.08; / (3-1) = 0.04; sqrt = 0.2
    assert probe.sd([0.2, 0.4, 0.6], ddof=1) == pytest.approx(0.2)
    # population: 0.08 / 3; sqrt
    assert probe.sd([0.2, 0.4, 0.6], ddof=0) == pytest.approx(math.sqrt(0.08 / 3))
    assert probe.sd([0.5, 0.5], ddof=1) == 0.0
    assert math.isnan(probe.sd([1.0], ddof=1))


def test_distribution():
    d = probe.distribution([0.0, 0.1, 0.3, 0.4, math.nan], kill=0.25)
    assert d["n"] == 4
    assert d["mean"] == pytest.approx(0.2)
    assert d["median"] == pytest.approx(0.2)
    # linear interpolation: position 3 * 0.9 = 2.7 -> 0.3 + 0.7 * (0.4 - 0.3) = 0.37
    assert d["p90"] == pytest.approx(0.37)
    assert d["max"] == pytest.approx(0.4)
    assert d["frac_above_kill"] == pytest.approx(0.5)


def test_flip():
    assert probe.not_unanimous([0.4, 0.6], 0.5)
    assert not probe.not_unanimous([0.5, 0.9], 0.5)  # 0.5 counts as pass
    assert not probe.not_unanimous([0.1, 0.2, 0.49], 0.5)


def test_cohen_kappa_hand_computed():
    # po = 3/4; pa = 0.5, pb = 0.25; pe = 0.5*0.25 + 0.5*0.75 = 0.5; kappa = 0.25/0.5
    assert probe.cohen_kappa([1, 1, 0, 0], [1, 0, 0, 0]) == pytest.approx(0.5)
    assert probe.cohen_kappa([1, 0, 1, 0], [1, 0, 1, 0]) == pytest.approx(1.0)
    # po = 0; pa = pb = 0.5; pe = 0.5; kappa = -1
    assert probe.cohen_kappa([1, 0], [0, 1]) == pytest.approx(-1.0)
    assert math.isnan(probe.cohen_kappa([1, 1], [1, 1]))  # pe = 1: undefined


def test_accuracy():
    assert probe.accuracy([1, 1, 0, 0], [1, 0, 0, 0]) == pytest.approx(0.75)


def test_spearman_hand_computed():
    # ranks x: 1,2,4,3; ranks y (ties averaged): 1.5,1.5,3.5,3.5
    # sum of rank-deviation products = 4; sqrt(5) * sqrt(4)  ->  rho = 4 / (2 * sqrt(5))
    assert probe.spearman([0.1, 0.4, 0.9, 0.8], [0, 0, 1, 1]) == pytest.approx(4 / (2 * math.sqrt(5)))
    assert math.isnan(probe.spearman([1, 1, 1], [0, 1, 1]))


def test_percentile_ci_hand_computed():
    # 95%: 2.5th and 97.5th percentiles of 1..5 with linear interpolation
    # position 4 * 0.025 = 0.1 -> 1.1 ; position 4 * 0.975 = 3.9 -> 4.9
    assert probe.percentile_ci([1, 2, 3, 4, 5], 0.95) == pytest.approx((1.1, 4.9))


def test_bootstrap_degenerate_and_undefined():
    m = np.array([0.9, 0.8, 0.7])
    g = np.array([1, 1, 1])

    def acc(mm, gg):
        return probe.accuracy((mm >= 0.5).astype(int), gg)

    def kap(mm, gg):
        return probe.cohen_kappa((mm >= 0.5).astype(int), gg)

    ci = probe.bootstrap_ci(acc, [m, g], resamples=200, seed=1, ci=0.95)
    assert (ci["lo"], ci["hi"], ci["undefined_resamples"]) == (1.0, 1.0, 0)
    # every resample has one class in both -> kappa undefined everywhere, counted not imputed
    ci = probe.bootstrap_ci(kap, [m, g], resamples=200, seed=1, ci=0.95)
    assert math.isnan(ci["lo"]) and ci["undefined_resamples"] == 200


def test_bootstrap_seeded_and_brackets_estimate():
    rng = np.random.default_rng(0)
    m = rng.uniform(0, 1, 20)
    g = (m + rng.normal(0, 0.3, 20) > 0.5).astype(int)
    a = probe.bootstrap_ci(probe.spearman, [m, g], resamples=500, seed=7, ci=0.95)
    b = probe.bootstrap_ci(probe.spearman, [m, g], resamples=500, seed=7, ci=0.95)
    assert a == b
    assert a["lo"] <= probe.spearman(m, g) <= a["hi"]


def test_band_edges():
    assert probe.band(0.10, 0.10, 0.25) == "PASS"
    assert probe.band(0.1001, 0.10, 0.25) == "AMBER"
    assert probe.band(0.25, 0.10, 0.25) == "AMBER"
    assert probe.band(0.2501, 0.10, 0.25) == "FIRE"
    assert probe.band(math.nan, 0.10, 0.25) == "INSUFFICIENT DATA"


@pytest.mark.parametrize("content,ok", [
    ('{"score": 0.7, "rationale": "fine", "low_confidence": false}', True),
    ('  {"score": 1, "rationale": "fine", "low_confidence": true}\n', True),
    ('```json\n{"score": 0.7, "rationale": "x", "low_confidence": false}\n```', False),  # no fence stripping
    ('{"score": "0.7", "rationale": "x", "low_confidence": false}', False),  # no coercion
    ('{"score": 1.2, "rationale": "x", "low_confidence": false}', False),
    ('{"score": true, "rationale": "x", "low_confidence": false}', False),
    ('{"score": NaN, "rationale": "x", "low_confidence": false}', False),
    ('{"score": 0.5, "rationale": "", "low_confidence": false}', False),
    ('{"score": 0.5, "rationale": "x", "low_confidence": "no"}', False),
    ('{"score": 0.5, "rationale": "x", "low_confidence": false, "extra": 1}', False),
    ('{"score": 0.5, "rationale": "x"}', False),
    ("", False),
    (None, False),
])
def test_parse_judgement_strict(content, ok):
    value, err = probe.parse_judgement(content)
    assert (value is not None) == ok
    assert (err is None) == ok
