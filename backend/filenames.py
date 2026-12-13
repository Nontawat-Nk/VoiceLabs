import re

# UTF-8 triples for the Thai block, read byte-for-byte as Latin-1 by HTTP.
_THAI_BYTES = re.compile(r"(?:\xe0[\xb8\xb9][\x80-\xbf])+")


def repair_filename(name: str) -> str:
    """Recover Thai runs without reinterpreting the rest of a mixed filename."""
    return _THAI_BYTES.sub(lambda m: m[0].encode("latin-1").decode("utf-8"), name)
