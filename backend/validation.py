from backend.errors import fail


def clean(value, code="INVALID_TEXT"):
    value = value.strip()
    if not value or any(ord(ch) < 32 or 127 <= ord(ch) <= 159 for ch in value):
        fail(422, code)
    return value
