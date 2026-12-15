# More digits can overflow a 64-bit database integer in a `pk__in` lookup.
MAX_ID_DIGITS = 18


def parse_id(value):
    """`value` as a non-negative int, or None unless it is 1-18 ASCII digits.

    Plain str.isdigit() also accepts characters like "²" that int() refuses.
    """
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= MAX_ID_DIGITS:
        return int(value)
    return None


def get_int(querydict, key):
    """`key` from a GET/POST QueryDict as an int, or None unless it is a plain non-negative integer."""
    return parse_id(querydict.get(key))


def get_int_list(querydict, key):
    """Return the integer values of `key` from a GET/POST QueryDict.

    Anything that is not a plain non-negative integer is dropped, so tampered
    or empty values (`?ids=`, `?ids=abc`) never reach a `pk__in` lookup, where
    they would raise a ValueError.
    """
    ids = (parse_id(value) for value in querydict.getlist(key))
    return [pk for pk in ids if pk is not None]
