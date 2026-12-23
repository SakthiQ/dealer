"""Run against the compiled extension to verify the native boundary."""
import pytest

engine = pytest.importorskip("dealer_engine")


@pytest.mark.parametrize(
    ("loan", "collateral", "numerator", "denominator", "expected"),
    [
        (74, 100, 3, 4, True),
        (75, 100, 3, 4, True),
        (76, 100, 3, 4, False),
        (750_000_001, 1_000_000_000, 3, 4, False),
        (0, 100, 0, 1, True),
        (2**64 - 1, 2**64 - 1, 2**64 - 1, 2**64 - 1, True),
        (2**64 - 1, 2**64 - 2, 2**64 - 1, 2**64 - 1, False),
    ],
)
def test_native_threshold(loan, collateral, numerator, denominator, expected):
    assert (loan * denominator <= collateral * numerator) == expected
    assert engine.ltv_within_limit(loan, collateral, numerator, denominator) is expected


@pytest.mark.parametrize("collateral,numerator,denominator", [(0, 3, 4), (100, 0, 0), (100, 5, 4)])
def test_native_rejects_invalid_inputs(collateral, numerator, denominator):
    with pytest.raises(ValueError, match="invalid LTV"):
        engine.ltv_within_limit(75, collateral, numerator, denominator)
