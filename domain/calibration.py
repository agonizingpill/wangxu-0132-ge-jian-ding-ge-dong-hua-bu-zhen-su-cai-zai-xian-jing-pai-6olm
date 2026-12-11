"""Exact three-point white-card calibration.

The service stores measurements as SQLite REAL values, but the narrative
borderline readings are only a few nanounits above the black point.  Going
through ``float`` rounding at six decimal places collapsed two distinguishable
texture bands to zero.  Decimal conversion from the shortest round-trip text
of a JSON/Python float preserves the measurement as supplied while the linear
mapping remains the same piecewise interpolation used by the API.
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from runtime.errors import BusinessError

# Twelve decimal places are far below the supplied 1e-8 measurements and keep
# the 2e-7 / 4e-7 signal bands distinct in JSON responses.
OUTPUT_QUANTUM = Decimal("0.000000000001")


def as_decimal(value, field="luma"):
    """Convert a JSON number/string to a finite Decimal in [0, 1]."""
    if isinstance(value, bool):
        raise BusinessError(f"{field} does not match real", 400, code="invalid_field")
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, (int, float, str)):
        try:
            number = Decimal(str(value))
        except (InvalidOperation, ValueError) as error:
            raise BusinessError(f"{field} does not match real", 400, code="invalid_field") from error
    else:
        raise BusinessError(f"{field} does not match real", 400, code="invalid_field")
    if not number.is_finite() or not Decimal("0") <= number <= Decimal("1"):
        raise BusinessError(f"{field} does not match real:0:1", 400, code="invalid_field")
    return number


def card_points(card):
    lower = as_decimal(card["lower"], "lower")
    median = as_decimal(card["median"], "median")
    upper = as_decimal(card["upper"], "upper")
    if not lower < median < upper:
        raise BusinessError("Luminance quantiles must strictly increase", code="collapsed_quantiles")
    return lower, median, upper


def calibrate(card, luma):
    """Map a meter reading through black/median/white anchors.

    ``corrected`` is the unrounded Decimal result.  ``corrected_output`` is the
    bounded JSON numeric value; ``is_black`` is decided before output rounding.
    """
    raw = as_decimal(luma)
    lower, median, upper = card_points(card)

    clamped = False
    if raw <= median:
        corrected = (raw - lower) / (median - lower) * Decimal("0.5")
        if corrected < 0:
            corrected = Decimal("0")
            clamped = True
    else:
        corrected = Decimal("0.5") + (raw - median) / (upper - median) * Decimal("0.5")
        if corrected > 1:
            corrected = Decimal("1")
            clamped = True

    output = corrected.quantize(OUTPUT_QUANTUM, rounding=ROUND_HALF_UP)
    return {
        "raw": raw,
        "corrected": corrected,
        "corrected_output": output,
        "corrected_text": format(output, "f"),
        "is_black": corrected == 0,
        "clamped": clamped,
        "black_margin": raw - lower,
    }


def json_number(decimal_value):
    """Return a JSON-safe float that preserves the quantized precision."""
    return float(decimal_value)
