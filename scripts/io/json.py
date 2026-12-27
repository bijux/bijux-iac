"""Decode JSON without ambiguous members or non-finite numeric values."""
from __future__ import annotations

import json
import math

MAX_JSON_BYTES = 1024 * 1024


def unique_members(items):
    result = {}
    for name, value in items:
        if name in result:
            raise ValueError('duplicate JSON object member')
        result[name] = value
    return result


def finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('non-finite or overflowed JSON number')
    return number


def invalid_constant(value):
    raise ValueError('non-finite JSON constant')


def strict_json(body: bytes | str, *, max_bytes: int = MAX_JSON_BYTES) -> object:
    if isinstance(body, str):
        body = body.encode('utf-8')
    if not isinstance(body, bytes) or len(body) > max_bytes:
        raise ValueError('JSON input exceeds its byte bound')
    try:
        return json.loads(body.decode('utf-8'), object_pairs_hook=unique_members,
                          parse_float=finite_float, parse_constant=invalid_constant)
    except RecursionError:
        raise ValueError('JSON input exceeds its nesting bound') from None
