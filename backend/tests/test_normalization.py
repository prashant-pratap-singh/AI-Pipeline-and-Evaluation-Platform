import pytest

from app.ingestion.normalization import normalize_text


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("e\u0301", "é"),  # composed to NFC
        ("x² ™", "x² ™"),  # NFKC would change the meaning
        ("ﬁle o\ufb03ce", "file office"),
        ("a\r\nb\rc\u2028d", "a\nb\nc\nd"),
        ("a\x0cb", "a\nb"),
        ("p1\u2029p2", "p1\n\np2"),
        ("a  \t b\u00a0\u00a0c", "a b c"),
        ("a   \n   b", "a\nb"),
        ("p1\n \n\t\n\n\np2", "p1\n\np2"),
        ("so\u00adft zero\u200bwidth \ufeffbom", "soft zerowidth bom"),
        ("nul\x00bell\x07", "nulbell"),
        ("lone\ud800", "lone\ufffd"),
        ("👨\u200d👩", "👨\u200d👩"),  # ZWJ is meaningful
        ("Wait... what?! (yes) — “ok”", "Wait... what?! (yes) — “ok”"),
        (" \n\t\u200b ", ""),
    ],
)
def test_normalize(raw, expected):
    assert normalize_text(raw) == expected
    assert normalize_text(expected) == expected  # idempotent
