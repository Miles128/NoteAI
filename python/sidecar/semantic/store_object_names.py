"""Object name normalization for extraction-time duplicate detection.

Standalone helpers with no store dependencies so every ``store_object_*`` mixin
can import them without creating an import cycle.
"""

from __future__ import annotations

import re

_PAREN_PAIR_RE = re.compile(r"[（(][^（()）]*[)）]")
_NON_ALNUM_RE = re.compile(r"[^\w\u4e00-\u9fff]+", re.UNICODE)


def _stem_english_suffix(word: str) -> str:
    """轻量英文复数归一，仅供查重指纹使用，不做完整词干还原。

    覆盖 Skill/Skills、Token/Tokens、Model/Models、Query/Queries、Box/Boxes
    等常规复数形态；对 ss/us/is/os/as 结尾的词（class/status/analysis/chaos/
    alias）保守跳过，避免误并专有名词。
    """
    if len(word) <= 3 or not word.isascii() or not word.isalpha():
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("sses", "xes", "zes", "ches", "shes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is", "os", "as")):
        return word[:-1]
    return word


def name_fingerprint(name: str) -> str:
    """Normalize an object name for duplicate detection at extraction time.

    Strips parenthetical annotations (``RAG（检索增强生成）`` → ``RAG``), all
    whitespace, case and inter-word punctuation (``DALL-E``/``DALL·E`` →
    ``dalle``, ``DeepSeek V3``/``DeepSeek-V3`` → ``deepseekv3``,
    ``《感知机》`` → ``感知机``), and stems English plural suffixes
    (``Skills`` → ``Skill``), so variant spellings of the same object resolve
    to the same fingerprint and merge into one row instead of duplicating.

    Punctuation inside a token is stripped only when at least two characters
    survive, so symbol-heavy short names (``C++``, ``C#``) stay distinct from
    single-letter names (``C``).
    """
    text = _PAREN_PAIR_RE.sub("", name)
    tokens = [_stem_english_suffix(token) for token in text.casefold().split()]
    parts = []
    for token in tokens:
        stripped = _NON_ALNUM_RE.sub("", token)
        if stripped and len(stripped) > 1:
            parts.append(stripped)
        else:
            parts.append(token)
    fp = "".join(parts)
    return fp or "".join(text.casefold().split())
