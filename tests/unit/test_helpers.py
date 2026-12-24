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


def test_default_model_config_is_deepseek_flash(monkeypatch, tmp_path) -> None:
    from config.app_config import AppConfig

    default_cfg = AppConfig()
    assert default_cfg.api_base == "https://api.deepseek.com"
    assert default_cfg.model_name == "deepseek-flash"
    assert default_cfg.disable_thinking is True

    for env_key in ("NOTEAI_API_KEY", "NOTEAI_API_BASE", "NOTEAI_MODEL_NAME"):
        monkeypatch.delenv(env_key, raising=False)
    monkeypatch.setattr("config.app_config.API_CONFIG_FILE", tmp_path / "no_api.json")
    monkeypatch.setattr("config.app_config.WORKSPACE_STATE_FILE", tmp_path / "no_ws.json")
    monkeypatch.setattr("utils.keyring_store.load_api_key", lambda: "")

    fresh = AppConfig.load_from_file(str(tmp_path / "no_config.json"))
    assert fresh.api_base == "https://api.deepseek.com"
    assert fresh.model_name == "deepseek-flash"

    custom_path = tmp_path / "custom.json"
    custom_path.write_text('{"api_base": "https://api.openai.com/v1", "model_name": "gpt-4o"}', encoding="utf-8")
    custom = AppConfig.load_from_file(str(custom_path))
    assert custom.api_base == "https://api.openai.com/v1"
    assert custom.model_name == "gpt-4o"

    from sidecar.rag import rag_config

    from config import config

    monkeypatch.setattr(config, "api_key", "sk-test-123456", raising=False)
    monkeypatch.setattr(config, "api_base", fresh.api_base, raising=False)
    monkeypatch.setattr(config, "model_name", fresh.model_name, raising=False)
    assert rag_config.deepseek_web_search_available() is True


def test_process_content_within_limit() -> None:
    from utils.llm_utils import process_content_with_llm

    content = "This is a short test content"
    result, was_summarized, was_truncated, _tokens = process_content_with_llm(content, max_tokens=131072)
    assert was_summarized is False
    assert was_truncated is False
    assert result == content


def test_process_content_summarizes_when_over_limit(monkeypatch) -> None:
    from utils.llm_utils import process_content_with_llm

    monkeypatch.setattr("utils.llm_utils.summarize_with_llm", lambda _c, target_ratio: "压缩后的短摘要")
    result, was_summarized, was_truncated, _tokens = process_content_with_llm(
        "A" * 10000, max_tokens=1000, model_name="gpt-4"
    )
    assert was_summarized is True
    assert was_truncated is False
    assert result == "压缩后的短摘要"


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
