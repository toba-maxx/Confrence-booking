"""Weather-based pricing: surcharge grows with the distance from 20 degrees C."""

TARGET_TEMP = 20

# (largest difference in degrees, surcharge percent), checked in order.
BANDS = [(2, 0), (5, 10), (10, 20), (20, 30)]
ABOVE_LAST_BAND = 50


def surcharge_percent(temp):
    diff = abs(int(temp) - TARGET_TEMP)
    for limit, percent in BANDS:
        if diff <= limit:
            return percent
    return ABOVE_LAST_BAND


def final_price(base_price, temp):
    percent = surcharge_percent(temp)
    return round(float(base_price) * (100 + percent) / 100, 2), percent
