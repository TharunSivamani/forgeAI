"""Limits for evaluating model-supplied arithmetic."""

from __future__ import annotations

import math
import operator
from typing import Any

MAX_EXPRESSION_CHARS = 1000
MAX_BITS = 10_000  # about 3,000 decimal digits
MAX_FACTORIAL = 1000
MAX_SEQUENCE = 100_000


def check_expression(expression: str) -> None:
    if len(expression) > MAX_EXPRESSION_CHARS:
        raise ValueError(f"Expression is longer than {MAX_EXPRESSION_CHARS} characters.")


def _bits(value: Any) -> int:
    return value.bit_length() if isinstance(value, int) else 0


def safe_pow(base: Any, exponent: Any, modulus: Any = None) -> Any:
    if modulus is not None:
        if max(_bits(base), _bits(exponent), _bits(modulus)) > MAX_BITS:
            raise ValueError("Numbers are too large.")
        return pow(base, exponent, modulus)
    integers = isinstance(base, int) and isinstance(exponent, int)
    if (
        integers
        and exponent > 0
        and abs(base) > 1
        and (exponent > MAX_BITS or exponent * math.log2(abs(base)) > MAX_BITS)
    ):
        raise ValueError("Result of the power would be too large.")
    return base**exponent


def safe_factorial(value: Any) -> int:
    if value > MAX_FACTORIAL:
        raise ValueError(f"factorial is limited to {MAX_FACTORIAL}.")
    return math.factorial(value)


def safe_round(value: Any, digits: Any = None) -> Any:
    # round(1, -10**9) would build 10**10**9 internally.
    if digits is not None and abs(digits) > 1000:
        raise ValueError("Too many digits for round().")
    return round(value, digits)


def safe_binop(op: Any, left: Any, right: Any) -> Any:
    """Apply a binary operator after checking the size of what it would build."""
    if op is operator.pow:
        return safe_pow(left, right)
    sequences = (str, bytes, list, tuple)
    if op is operator.mul:
        for item, count in ((left, right), (right, left)):
            too_long = isinstance(item, sequences) and isinstance(count, int)
            if too_long and len(item) * count > MAX_SEQUENCE:
                raise ValueError("Result would be too large.")
        if _bits(left) + _bits(right) > MAX_BITS:
            raise ValueError("Result would be too large.")
    if op is operator.mod and isinstance(left, (str, bytes)):
        raise ValueError("String formatting is not allowed.")
    result = op(left, right)
    if isinstance(result, sequences) and len(result) > MAX_SEQUENCE:
        raise ValueError("Result would be too large.")
    return result
