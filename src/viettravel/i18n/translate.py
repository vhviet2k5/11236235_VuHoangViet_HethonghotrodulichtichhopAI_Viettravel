"""Minimal i18n with JSON catalogs (en.json, vi.json)."""

from __future__ import annotations

import json
from pathlib import Path

from viettravel.config import get_settings

_CATALOGS_DIR = Path(__file__).parent
_catalog_cache: dict[str, dict[str, str]] = {}

SUPPORTED_LANGS = ("en", "vi")


def _load(lang: str) -> dict[str, str]:
    if lang not in _catalog_cache:
        path = _CATALOGS_DIR / f"{lang}.json"
        if not path.exists():
            lang = "en"
        if lang not in _catalog_cache:
            _catalog_cache[lang] = json.loads((_CATALOGS_DIR / f"{lang}.json").read_text("utf-8"))
    return _catalog_cache[lang]


def t(key: str, lang: str | None = None, **kwargs) -> str:
    lang = lang or get_settings().app_lang
    text = _load(lang).get(key) or _load("en").get(key) or key
    return text.format(**kwargs) if kwargs else text


def set_lang(lang: str) -> None:
    if lang in SUPPORTED_LANGS:
        s = get_settings()
        s.app_lang = lang
