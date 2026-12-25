from decimal import Decimal

import pytest

from app.numbers import parse_inr, parse_percent, parse_quantity


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("₹1,45,000", Decimal("145000")),
        ("₹1,45,000/-", Decimal("145000")),
        ("Rs. 8,500.50", Decimal("8500.50")),
        ("INR 2400", Decimal("2400")),
        ("  2,400 /- ", Decimal("2400")),
        ("8500 Rs", Decimal("8500")),
        (3200, Decimal("3200")),
        (1250.75, Decimal("1250.75")),
        (Decimal("99.90"), Decimal("99.90")),
        ("—", None),
        ("N/A", None),
        ("", None),
        ("approx", None),
        (None, None),
        (True, None),
    ],
)
def test_parse_inr(raw, expected):
    assert parse_inr(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("18%", Decimal("18")),
        (" 9.5 % ", Decimal("9.5")),
        (12, Decimal("12")),
        ("GST", None),
        (None, None),
    ],
)
def test_parse_percent(raw, expected):
    assert parse_percent(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2", Decimal("2")),
        ("3.5 pcs", Decimal("3.5")),
        (1, Decimal("1")),
        ("-", None),
        (None, None),
    ],
)
def test_parse_quantity(raw, expected):
    assert parse_quantity(raw) == expected
