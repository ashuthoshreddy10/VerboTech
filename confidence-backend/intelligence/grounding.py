"""Tie model output back to what was actually said."""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import List, Optional, Set, Tuple

# Combining marks (\u0300-\u0dff blocks) are part of a word in Indic scripts,
# and \w does not match them.
_WORD = re.compile(r"[\w\u0900-\u0dff]+(?:['\u2019][\w]+)?")


def tokens(text: str) -> List[Tuple[str, int, int]]:
    return [
        (m.group(0).lower().replace("\u2019", "'"), m.start(), m.end())
        for m in _WORD.finditer(text or "")
    ]


def words(text: str) -> List[str]:
    return [t[0] for t in tokens(text)]


def locate(quote: str, source: str) -> Optional[str]:
    """The passage of ``source`` that ``quote`` refers to, or ``None``.

    Models tidy up quotes: they drop an "um" or fix a plural. A near match is
    accepted, but what comes back is always the speaker's own words.
    """
    said, wanted = tokens(source), words(quote)
    if not wanted or not said:
        return None
    heard = [t[0] for t in said]
    n = len(wanted)
    for i in range(len(heard) - n + 1):
        if heard[i : i + n] == wanted:
            return source[said[i][1] : said[i + n - 1][2]]
    if n < 4:
        return None
    blocks = [
        b for b in SequenceMatcher(None, heard, wanted, autojunk=False).get_matching_blocks() if b.size
    ]
    matched = sum(b.size for b in blocks)
    if not blocks or matched / n < 0.75:
        return None
    first, last = blocks[0].a, blocks[-1].a + blocks[-1].size - 1
    if last - first + 1 > n * 1.6:  # scattered words, not a passage
        return None
    return source[said[first][1] : said[last][2]]


_NOT_NAMES = {
    "I", "I'm", "I've", "I'd", "I'll", "The", "A", "An", "In", "On", "At", "My", "We", "Our", "It",
    "This", "That", "As", "When", "After", "Before", "So", "But", "And", "First", "Then", "To", "By",
    "STAR", "Situation", "Task", "Action", "Result",
}


def invented_names(source: str, rewritten: str) -> Set[str]:
    """Capitalised names or acronyms in a rewrite that the speaker never used."""
    known = set(words(source))
    found = set()
    visible = re.sub(r"\[[^\]]*\]", " ", rewritten)
    for match in re.finditer(r"\b[A-Z][A-Za-z0-9+#]*\b", visible):
        word = match.group(0)
        before = visible[: match.start()].rstrip()
        opens_sentence = not before or before[-1] in ".!?:;\u201c\"\n"
        if word in _NOT_NAMES or (opens_sentence and not word[1:].isupper()):
            continue
        if word.lower() not in known:
            found.add(word)
    return found


def overlap(a: str, b: str, size: int = 4) -> float:
    """Share of ``b``'s word sequences that also appear in ``a`` (0 to 1)."""

    def grams(text: str) -> Set[Tuple[str, ...]]:
        w = words(text)
        return {tuple(w[i : i + size]) for i in range(len(w) - size + 1)}

    ga, gb = grams(a), grams(b)
    return len(ga & gb) / len(gb) if gb else 0.0
