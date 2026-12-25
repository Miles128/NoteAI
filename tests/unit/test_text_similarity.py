import pytest
from sidecar.text_similarity import (
    SHINGLE_SIZE,
    bounded,
    jaccard,
    normalize_body,
    shingles,
    simhash,
)


@pytest.mark.parametrize("text,limit", [("hello", 10), ("a" * 10, 10)])
def test_bounded_within_limit(text: str, limit: int) -> None:
    assert bounded(text, limit) == text


def test_bounded_long_text_keeps_head_and_tail() -> None:
    text = "".join(str(i % 10) for i in range(100))
    result = bounded(text, 20)
    assert len(result) == 20
    assert result[:10] == text[:10]
    assert result[-10:] == text[-10:]


@pytest.mark.parametrize(
    ("text", "max_chars", "expected"),
    [
        ("Hello, World! 你好。", None, "helloworld你好"),
        ("a_b c\nd", None, "abcd"),
        ("x" * 100 + "y" * 100, 50, "x" * 25 + "y" * 25),
        ("", None, ""),
    ],
)
def test_normalize_body(text: str, max_chars: int | None, expected: str) -> None:
    kwargs = {} if max_chars is None else {"max_chars": max_chars}
    assert normalize_body(text, **kwargs) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("abc", set()),
        ("abcde", {"abcde"}),
        ("abcdefg", {"abcde", "bcdef", "cdefg"}),
    ],
)
def test_shingles_coverage(text: str, expected: set[str]) -> None:
    assert shingles(text, size=SHINGLE_SIZE) == expected


def test_shingles_max_count_bounds_sampling() -> None:
    text = "".join(chr(ord("a") + i % 26) for i in range(2000))
    result = shingles(text, size=SHINGLE_SIZE, max_count=100)
    assert 0 < len(result) <= 100
    assert all(len(shingle) == SHINGLE_SIZE for shingle in result)


def test_simhash_empty_set_is_zero() -> None:
    assert simhash(set()) == 0


def test_simhash_deterministic() -> None:
    value = simhash(shingles(normalize_body("重复内容检测的最小示例文本" * 5)))
    assert value == simhash(shingles(normalize_body("重复内容检测的最小示例文本" * 5)))


def test_simhash_within_64_bits() -> None:
    value = simhash(shingles(normalize_body("another sample text for fingerprint bounds")))
    assert 0 <= value < (1 << 64)


def test_simhash_identical_normalized_text_has_same_hash() -> None:
    a = shingles(normalize_body("shared body content one two three"))
    b = shingles(normalize_body("SHARED body content, one two three!"))
    assert simhash(a) == simhash(b)


def test_jaccard_empty_sets_return_zero() -> None:
    assert jaccard(set(), set()) == 0.0
    assert jaccard({"a"}, set()) == 0.0
    assert jaccard(set(), {"a"}) == 0.0


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ({"a", "b"}, {"a", "b"}, 1.0),
        ({"a"}, {"b"}, 0.0),
    ],
)
def test_jaccard_exact_values(left: set[str], right: set[str], expected: float) -> None:
    assert jaccard(left, right) == expected


def test_jaccard_known_value() -> None:
    assert jaccard({"a", "b"}, {"b", "c"}) == pytest.approx(1 / 3)
