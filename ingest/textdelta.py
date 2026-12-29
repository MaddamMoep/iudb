"""Store a text as its differences to a similar one (the base).

Consecutive game lists of a member are nearly equal, but at 200 KB and more they repeat
themselves too far apart for zlib. So both texts are cut into short segments, and the delta
lists runs of base segments (``[first, number]``) and the new text in between, as zlib-compressed
JSON. Pure functions without database access; see ``ingest/cleanup.py`` for their use.
"""

import json
import re
import zlib

# Cut after each of these. Stored deltas refer to segments by number: never change this.
_CUT = re.compile(r"(?<=[,}\n])")


class Base:
    """A base text, cut into segments; build it once to encode many texts."""

    def __init__(self, text: str):
        self.segments = _CUT.split(text)
        self.first: dict[str, int] = {}
        for number, segment in enumerate(self.segments):
            self.first.setdefault(segment, number)

    def _find(self, segment: str, expected: int) -> int | None:
        if expected < len(self.segments) and self.segments[expected] == segment:
            return expected
        return self.first.get(segment)

    def encode(self, text: str) -> bytes:
        parts: list = []
        new: list[str] = []
        expected = 0  # the base segment after the last one used
        for segment in _CUT.split(text):
            number = self._find(segment, expected)
            if number is None:
                new.append(segment)
                expected += 1  # most often a single changed value
                continue
            if new:
                parts.append("".join(new))
                new = []
            if parts and isinstance(parts[-1], list) and sum(parts[-1]) == number:
                parts[-1][1] += 1
            else:
                parts.append([number, 1])
            expected = number + 1
        if new:
            parts.append("".join(new))
        return zlib.compress(json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9)


def decode(base: str, delta: bytes) -> str:
    segments = _CUT.split(base)
    parts = json.loads(zlib.decompress(delta))
    return "".join(part if isinstance(part, str) else "".join(segments[part[0] : part[0] + part[1]]) for part in parts)
