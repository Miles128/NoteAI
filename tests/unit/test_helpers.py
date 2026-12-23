from unittest.mock import patch

import pytest

from utils.helpers import (
    _truncate_at_sentence_boundary,
    clean_text,
    extract_title_from_markdown,
    get_file_extension,
    remove_images_from_markdown,
    sanitize_filename,
    smart_truncate_text,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [("file<>name.txt", "file__name.txt"), ("   ", "unnamed")],
)
def test_sanitize_filename(value: str, expected: str) -> None:
    assert sanitize_filename(value) == expected


def test_sanitize_filename_max_length() -> None:
    assert len(sanitize_filename("a" * 200 + ".txt")) <= 100


@pytest.mark.parametrize(
    ("text", "expected"),
    [("hello\x00world", "helloworld"), ("hello   world\n\nnew line", "hello world new line")],
)
def test_clean_text(text: str, expected: str) -> None:
    assert clean_text(text) == expected


@pytest.mark.parametrize(
    "markdown",
    ["![alt](http://example.com/img.png)", '<img src="http://example.com/img.png" />'],
)
def test_remove_images(markdown: str) -> None:
    assert remove_images_from_markdown(markdown) == ""


@pytest.mark.parametrize(
    ("markdown", "expected"),
    [("# My Title\n\nContent", "My Title"), ("## My Title\n\nContent", "My Title"), ("Just content", None)],
)
def test_extract_title(markdown: str, expected: str | None) -> None:
    assert extract_title_from_markdown(markdown) == expected


@pytest.mark.parametrize(("path", "expected"), [("file.pdf", ".pdf"), ("file.PDF", ".pdf")])
def test_get_file_extension(path: str, expected: str) -> None:
    assert get_file_extension(path) == expected


def test_default_max_context_tokens() -> None:
    from config.settings import AppConfig

    assert AppConfig().max_context_tokens == 128000


@pytest.mark.parametrize(("limit", "expected"), [(131072, True), (500, False), (2000000, False)])
def test_validate_context_config(limit: int, expected: bool) -> None:
    from config.settings import AppConfig

    assert AppConfig(max_context_tokens=limit).validate_context_config() is expected


def test_check_content_within_limit() -> None:
    from utils.llm_utils import check_content_within_context

    content = "This is a short test content"
    is_within, _tokens, result = check_content_within_context(content, max_context_tokens=131072)
    assert is_within is True
    assert result == content


def test_check_content_truncation() -> None:
    from utils.llm_utils import check_content_within_context

    content = "A" * 10000
    with patch(
        "utils.llm_utils.process_content_with_llm",
        return_value=("truncated summary", True, True, 400),
    ):
        is_within, tokens, result = check_content_within_context(content, max_context_tokens=1000, model_name="gpt-4")
    assert is_within is False
    assert tokens < 1000
    assert result != content


def test_smart_truncate_short_text() -> None:
    text = "Short text"
    assert smart_truncate_text(text, max_length=100) == text


@pytest.mark.parametrize(
    ("text", "max_length", "required_fragment"),
    [
        (
            "# Main Title\n\nImportant content here. This should be preserved.\n\n## Secondary Title\n\nMore details.",
            100,
            "# Main Title",
        ),
        ("# Title\n\nParagraph one with important info.\n\nParagraph two with more details.", 80, "# Title"),
        ("这是第一段内容，包含重要信息。这是第二段内容。这是第三段内容。", 30, None),
    ],
)
def test_smart_truncate_structure(text: str, max_length: int, required_fragment: str | None) -> None:
    result = smart_truncate_text(text, max_length=max_length)
    assert len(result) <= max_length
    if required_fragment:
        assert required_fragment in result


def test_smart_truncate_at_sentence_boundary() -> None:
    text = "This is the first sentence. This is the second sentence. This is the third sentence."
    result = smart_truncate_text(text, max_length=50)
    assert len(result) <= 50
    assert result.endswith("...")


def test_truncate_sentence_boundary_short_text() -> None:
    text = "Short sentence."
    assert _truncate_at_sentence_boundary(text, 100) == text


@pytest.mark.parametrize(
    ("text", "limit", "required_fragment"),
    [
        ("First sentence. Second sentence. Third sentence.", 20, "."),
        ("第一句。第二句。第三句。", 10, "。"),
        ("This is a very long sentence without any punctuation", 20, None),
    ],
)
def test_truncate_sentence_boundary(text: str, limit: int, required_fragment: str | None) -> None:
    result = _truncate_at_sentence_boundary(text, limit)
    assert len(result) <= limit
    if required_fragment:
        assert required_fragment in result
