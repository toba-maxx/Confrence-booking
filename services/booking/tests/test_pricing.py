import pytest

from pricing import final_price, surcharge_percent


@pytest.mark.parametrize(
    "temp, percent",
    [
        (20, 0),
        (18, 0),
        (22, 0),  # 0-2 degrees: no surcharge
        (23, 10),
        (15, 10),  # 3-5: +10%
        (26, 20),
        (10, 20),  # 6-10: +20%
        (31, 30),
        (0, 30),
        (40, 30),  # 11-20: +30%
        (41, 50),
        (-1, 50),
        (-10, 50),  # over 20: +50%
    ],
)
def test_surcharge_bands(temp, percent):
    assert surcharge_percent(temp) == percent


@pytest.mark.parametrize("temp, price", [(20, 50.0), (24, 55.0), (12, 60.0), (5, 65.0), (-5, 75.0)])
def test_report_examples_on_50_pound_room(temp, price):
    assert final_price(50, temp)[0] == price
