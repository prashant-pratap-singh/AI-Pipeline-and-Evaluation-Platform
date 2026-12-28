"""Text normalization: cleans representation, never meaning. The original file is untouched."""

import re
import unicodedata

# NFC (not NFKC) is used because NFKC changes meaning, e.g. "x²" becomes "x2". PDF ligatures are
# the one compatibility mapping we want, since they break search ("ﬁle" does not match "file").
_LIGATURES = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\ufb05": "st",
    "\ufb06": "st",
}
_LINE_BREAKS = dict.fromkeys("\r\x0b\x0c\x85\u2028", "\n") | {"\u2029": "\n\n"}
# Invisible characters. ZWJ/ZWNJ are kept: they are meaningful in several scripts and in emoji.
_INVISIBLE = dict.fromkeys("\u200b\u2060\ufeff\u00ad", "")
_TABLE = str.maketrans(_LIGATURES | _LINE_BREAKS | _INVISIBLE)

_SPACES = re.compile(r"[^\S\n]+")
_SPACE_AROUND_NEWLINE = re.compile(r" ?\n ?")
_BLANK_LINES = re.compile(r"\n{3,}")


def _clean(char: str) -> str:
    category = unicodedata.category(char)
    if category == "Cs":  # lone surrogate: cannot be stored as UTF-8, so mark it visibly
        return "\ufffd"
    return "" if category == "Cc" and char not in "\n\t" else char


def normalize_text(text: str) -> str:
    """Return NFC text with single spaces and paragraphs separated by one blank line."""
    text = text.replace("\r\n", "\n").translate(_TABLE)
    text = "".join(map(_clean, text))
    text = unicodedata.normalize("NFC", text)
    text = _SPACES.sub(" ", text)
    text = _SPACE_AROUND_NEWLINE.sub("\n", text)
    return _BLANK_LINES.sub("\n\n", text).strip()
