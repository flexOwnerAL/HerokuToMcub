# meta developer: @nercymods & @Scp079Modules && ported to mcub by @rootslop
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/1797464285246.jpg
# meta desc: Speech-to-text via OpenAI & Groq Whisper with multi-key rotation and API model/limit parsing
# requires: openai
# License: MIT - You can modify this file but must keep author credit

# name: WhisperMod
# author: @nercymods & @Scp079Modules && ported to mcub by @rootslop
# version: 1.0.3
# description: Транскрибация через OpenAI и Groq Whisper (нативный порт под MCUB)
"""
WhisperMod — нативный MCUB-fork порт транскрибации Whisper.

Команды (префикс свой, динамический):
  whisper [язык]    — OpenAI, реплай на голосовое/кружок/аудио/видео
  gwhisper [язык]   — то же через Groq
  wmodels [openai|groq] [модель] — модели из API, выбор, лимиты
                      (алиас: whispermodels)
  autowhspr / gautowhspr — автотранскрибация в чате (OpenAI/Groq)
  gguide            — настройка Groq и статус

Ключи — только в конфиге модуля (api_key / groq_api_key, до 10 шт.
с ротацией). Длинный текст: pages (rich-форма) / split / file /
truncate — overflow_mode в конфиге. Конвертация через ffmpeg.
Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import io
import json
import logging
import os
import re
import shutil
import tempfile
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from telethon.errors import (
    ChannelPrivateError,
    ChatWriteForbiddenError,
    FloodWaitError,
    SlowModeWaitError,
)
from telethon.tl.functions.channels import GetFullChannelRequest
from telethon.tl.types import Channel, Message

try:
    from telethon.errors import ChatGuestSendForbiddenError
except ImportError:  # старые версии telethon
    class ChatGuestSendForbiddenError(Exception):
        pass

try:
    from openai import (
        APIConnectionError,
        APIStatusError,
        AsyncOpenAI,
        AuthenticationError,
        BadRequestError,
        RateLimitError,
    )
except ImportError:  # модуль грузится, команда честно скажет про пакет
    AsyncOpenAI = None

    class _OpenAIError(Exception):
        pass

    APIConnectionError = APIStatusError = AuthenticationError = _OpenAIError
    BadRequestError = RateLimitError = _OpenAIError

from core.lib.loader.module_base import ModuleBase, command, watcher
from core.lib.loader.module_config import ConfigValue, ModuleConfig, String

logger = logging.getLogger(__name__)

# Centralized default module configuration
DEFAULT_CONFIG: Dict[str, Any] = {
    "api_key": "",               # Up to 10 OpenAI keys (comma/space/newline separated)
    "groq_api_key": "",          # Up to 10 Groq keys (comma/space/newline separated)
    "overflow_mode": "pages",    # pages | split | file | truncate
    "split_delay": 0.8,
    "temperature": 0.2,
    "prompt": "",
    "auto_voice": True,
    "auto_video": True,
    "ignore_outgoing": False,
    "expandable_quote": True,
}

MAX_API_KEYS = 10
MAX_MEMORY_DOWNLOAD_SIZE = 16 * 1024 * 1024
MAX_TELEGRAM_TEXT_LEN = 4096
SAFE_CHUNK_ESCAPED_LEN = 3450
EXPANDABLE_THRESHOLD = 500
MAX_CONCURRENT_JOBS = 3

TRANSCRIPT_CACHE_SIZE = 64
TRANSCRIPT_CACHE_TTL = 600
MODELS_CACHE_TTL = 900
PAGINATION_STATES_MAX = 80
SLOWMODE_CACHE_TTL = 60

DIRECT_API_EXTS = frozenset({
    ".ogg",
    ".mp3",
    ".m4a",
    ".wav",
    ".mpeg",
    ".mpga",
    ".mp4",
    ".webm",
    ".flac",
})

OGG_ALIAS_EXTS = frozenset({".oga", ".ogg"})

CONVERTIBLE_AUDIO_EXTS = frozenset({
    ".opus",
    ".aac",
    ".wma",
    ".amr",
    ".aiff",
    ".caf",
})

VIDEO_EXTS = frozenset({
    ".mp4",
    ".mov",
    ".mkv",
    ".avi",
    ".3gp",
    ".m4v",
})

LANG_CODE_RE = re.compile(r"^[a-zA-Z]{2,3}$")
DURATION_TOKEN_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(d|h|ms|m|s)", re.IGNORECASE)
KEY_SPLIT_RE = re.compile(r"[\s,;]+")


class ApiKeyMissingError(Exception):
    """Raised when no API keys are configured for the provider."""


class NoModelsAvailableError(Exception):
    """Raised when the provider API returns zero speech-to-text models."""


class FfmpegMissingError(Exception):
    """Raised when system FFmpeg binary is not found in PATH."""


class AudioConversionError(Exception):
    """Raised when FFmpeg fails to extract or transcode audio."""


@dataclass
class ParsedModelInfo:
    model_id: str
    provider: str  # "openai" | "groq"
    owned_by: str = ""
    created_ts: Optional[int] = None
    active: bool = True
    extra_fields: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ProviderModelsSnapshot:
    provider: str
    models: List[ParsedModelInfo] = field(default_factory=list)
    rate_headers: Dict[str, str] = field(default_factory=dict)
    fetched_at: float = 0.0


def _parse_api_keys(raw: Any) -> List[str]:
    """
    Parses up to MAX_API_KEYS (10) unique API keys from flexible user input:
    'key1,key2', 'key1, key2', 'key1 ,key2', 'key1 key2', newlines, or semicolons.
    """
    if not raw:
        return []
    seen: Set[str] = set()
    keys: List[str] = []
    for part in KEY_SPLIT_RE.split(str(raw).strip()):
        token = part.strip().strip("'\"")
        if token and token not in seen:
            seen.add(token)
            keys.append(token)
            if len(keys) >= MAX_API_KEYS:
                break
    return keys


def _is_stt_model(model_id: str) -> bool:
    """Filters speech-to-text models from /v1/models response."""
    mid = (model_id or "").lower()
    if "tts" in mid or "realtime" in mid or "audio-preview" in mid:
        return False
    return ("whisper" in mid) or ("transcribe" in mid)


def _parse_duration_to_seconds(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None

    try:
        return float(s)
    except ValueError:
        pass

    matches = DURATION_TOKEN_RE.findall(s)
    if not matches:
        return None

    total = 0.0
    for val_str, unit in matches:
        val = float(val_str)
        u = unit.lower()
        if u == "d":
            total += val * 86400.0
        elif u == "h":
            total += val * 3600.0
        elif u == "m":
            total += val * 60.0
        elif u == "s":
            total += val
        elif u == "ms":
            total += val / 1000.0
    return total


def _format_seconds_human(seconds: float, *, is_ru: bool) -> str:
    if seconds < 0:
        seconds = 0.0
    hours = seconds / 3600.0
    minutes = seconds / 60.0

    if is_ru:
        if hours >= 1.0:
            return f"{hours:.2f} ч ({minutes:.1f} мин / {int(round(seconds))} сек)"
        if minutes >= 1.0:
            return f"{minutes:.1f} мин ({int(round(seconds))} сек)"
        return f"{seconds:.1f} сек"

    if hours >= 1.0:
        return f"{hours:.2f} h ({minutes:.1f} min / {int(round(seconds))} s)"
    if minutes >= 1.0:
        return f"{minutes:.1f} min ({int(round(seconds))} s)"
    return f"{seconds:.1f} s"


def _split_text_for_telegram(raw_text: str, max_escaped_len: int = SAFE_CHUNK_ESCAPED_LEN) -> List[str]:
    text = (raw_text or "").strip()
    if not text:
        return []

    if len(html.escape(text)) <= max_escaped_len:
        return [text]

    chunks: List[str] = []
    pos = 0
    total = len(text)

    while pos < total:
        remaining = text[pos:]
        if len(html.escape(remaining)) <= max_escaped_len:
            chunks.append(remaining.strip())
            break

        lo = 1
        hi = min(total - pos, max_escaped_len)
        best = 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if len(html.escape(text[pos : pos + mid])) <= max_escaped_len:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1

        candidate = text[pos : pos + best]
        min_snap = max(1, int(best * 0.45))
        split_at = best

        for sep in ("\n\n", "\n", ". ", "! ", "? ", "; ", ", ", " "):
            idx = candidate.rfind(sep)
            if idx >= min_snap:
                split_at = idx + (1 if sep in (". ", "! ", "? ", "; ", ", ") else len(sep))
                break

        piece = text[pos : pos + split_at].strip()
        if piece:
            chunks.append(piece)
        pos += split_at
        while pos < total and text[pos] in (" ", "\n", "\r"):
            pos += 1

    return chunks or [text[:max_escaped_len]]



# Премиум-эмодзи Material Expressive, реальные ID (href-форма).
_EMOJI_IDS = {
    "send": ("5350454607048913749", "➡️"),
    "check": ("5118861066981344121", "✅"),
    "warning": ("5348171325124943057", "🔺"),
    "error": ("5352826511328061481", "✖️"),
    "settings": ("5348038425951904524", "🎚️"),
    "shield": ("5350363386238512939", "🔘"),
    "search": ("5348549041728826116", "🎯"),
    "folder": ("5352954217885639975", "💭"),
    "sparkle": ("5352775628850505976", "💫"),
    "file": ("5352957447701047124", "📝"),
    "clock": ("5418384076090420168", "⏳"),
    "link": ("5352830479877843657", "🌐"),
    "green": ("5280654855843646320", "🟢"),
}
EMOJI = {
    key: f'<a href="tg://emoji?id={emoji_id}">{char}</a>'
    for key, (emoji_id, char) in _EMOJI_IDS.items()
}
_HREF_EMOJI_RE = re.compile(
    r'<a\s+href=["\']tg://emoji\?id=(\d+)["\']\s*>(.*?)</a>', re.S)
_TAG_RE = re.compile(r"<[^>]+>")

# Обычные эмодзи оригинала в текстах модуля -> премиум href-форма.
# Кнопки (btn_*) и тосты не трогаем: там разметка не рендерится.
_PREMIUM_MAP = [
    ("❌", EMOJI["error"]), ("✅", EMOJI["check"]),
    ("⚠️", EMOJI["warning"]), ("⏳", EMOJI["clock"]),
    ("🔍", EMOJI["search"]), ("✨", EMOJI["sparkle"]),
    ("🛡️", EMOJI["shield"]), ("🌐", EMOJI["link"]),
    ("🟢", EMOJI["green"]),
]
_TOAST_KEYS = {
    "expired", "deleted", "inline_expired", "session_expired",
    "file_sent", "model_selected_toast", "record_deleted",
    "record_not_found",
}


def _apply_premium(*dicts):
    for ui in dicts:
        for key, val in list(ui.items()):
            if not isinstance(val, str) or key.startswith("btn_") or key in _TOAST_KEYS:
                continue
            for plain, premium in _PREMIUM_MAP:
                val = val.replace(plain, premium)
            ui[key] = val


class _FormHandle:
    """Ручка rich-формы MCUB: edit(text, reply_markup) для прогресса/отчётов."""

    def __init__(self, module, chat_id, rich_msg=None, plain_msg=None):
        self._module = module
        self.chat_id = chat_id
        self._rich_msg = rich_msg
        self._plain_msg = plain_msg
        self.rich_ok = rich_msg is not None

    @property
    def id(self):
        msg = self._plain_msg or self._rich_msg
        return getattr(msg, "id", None)

    async def edit(self, text=None, reply_markup=None, **_kw):
        module = self._module
        if self._rich_msg is not None:
            rich = module._rich_html(text or "", reply_markup)
            msg = self._rich_msg
            edit_rich = getattr(msg, "edit_rich", None)
            if edit_rich is not None:
                try:
                    await edit_rich(html=rich)
                    return self
                except Exception:
                    pass
            try:
                from core.lib.types.inline_message import InlineMessage
                await InlineMessage.from_event(
                    msg, kernel=module.kernel).edit_rich(html=rich)
                return self
            except Exception:
                pass
            # Последний вариант: новая rich-форма, старую убираем.
            handle = await module._send_form(
                None, text or "", reply_markup,
                chat_id=self.chat_id, require_rich=True)
            try:
                await self.delete()
            except Exception:
                pass
            self._rich_msg = handle._rich_msg
            self._plain_msg = handle._plain_msg
            self.rich_ok = handle.rich_ok
            return self
        if self._plain_msg is not None:
            await self._plain_msg.edit(text or "", parse_mode="html")
        return self

    async def delete(self):
        msg = self._plain_msg or self._rich_msg
        if msg is not None and hasattr(msg, "delete"):
            await msg.delete()

_UI_RU = {
    "name": "WhisperMod",
    "_cls_doc": "Транскрибация через OpenAI и Groq Whisper.",
    "_cfg_api_key": "Ключи OpenAI API (до 10 шт., через запятую/пробел/перенос).",
    "_cfg_groq_api_key": "Ключи Groq API (до 10 шт., через запятую/пробел/перенос).",
    "_cfg_overflow_mode": "Режим длинного текста: pages | split | file | truncate.",
    "_cfg_split_delay": "Мин. задержка (сек) между частями в split (учитывает slowmode).",
    "_cfg_temperature": "Температура сэмплирования (0.0–1.0).",
    "_cfg_prompt": "Опциональная подсказка контекста / терминов.",
    "_cfg_auto_voice": "Автораспознавание голосовых в включённых чатах.",
    "_cfg_auto_video": "Автораспознавание кружков в включённых чатах.",
    "_cfg_ignore_outgoing": "Игнорировать свои голосовые и кружки в авторежиме.",
    "_cfg_expandable_quote": "Сворачивать текст >500 символов в expandable-цитату.",
    "audio_not_found": "⚠️ Ответь на голосовое, кружок или аудио/видеофайл.",
    "recognized": "🎙 <b>{provider} · {model}</b>\n{transcription}",
    "recognized_part": "🎙 <b>{provider} · {model}</b> [<code>{part}/{total}</code>]\n{transcription}",
    "recognized_file_caption": "🎙 <b>{provider} · {model}</b> — <code>transcript.txt</code>",
    "recognized_truncated_suffix": "\n\n<i>… [обрезано]</i>",
    "empty_result": "🔇 Пустой результат.",
    "error": "❌ <b>Ошибка транскрибации:</b>",
    "recognition": "🧠 Распознавание (<i>{provider} · {model}</i>)...",
    "converting": "⚙️ Конвертация аудио...",
    "downloading": "⬇️ Скачивание...",
    "fetching_models": "🔄 Запрос моделей из API...",
    "no_models_in_api": "❌ {provider} не вернул STT-модели.",
    "autowhisper_enabled": "✅ Автораспознавание включено (<i>{provider}</i>)\n\n{limits_block}",
    "autowhisper_disabled": "🛑 Автораспознавание выключено.",
    "no_api": "⚠️ Укажи <code>{key_name}</code> в <code>{prefix}cfg WhisperMod</code> (до 10 ключей).",
    "no_any_api": "⚠️ Укажи <code>api_key</code> или <code>groq_api_key</code> в <code>{prefix}cfg WhisperMod</code>.",
    "invalid_key": "❌ Неверный API-ключ(и) {provider}.",
    "rate_limited": "⏳ Лимит {provider} исчерпан на всех ключах.",
    "api_conn_error": "🌐 Ошибка соединения с {provider} API.",
    "api_status_error": "❌ <b>{provider} HTTP {status}:</b>\n<code>{detail}</code>",
    "ffmpeg_missing": "❌ <code>ffmpeg</code> не найден в <code>PATH</code>.",
    "conversion_error": "❌ <b>Ошибка FFmpeg:</b>\n<code>{detail}</code>",
    "session_expired": "⌛ Сессия устарела. Вызови команду заново.",
    "models_title": "🎛 <b>Модели STT · {provider}</b>",
    "models_selected_banner": "✅ Активная: <code>{model}</code>",
    "models_count_line": "▪ Моделей: <code>{count}</code> | Ключей: <code>{keys_count}</code>",
    "models_none_found": "<i>{provider} не вернул STT-моделей.</i>",
    "models_fetch_error": "❌ <b>Ошибка получения моделей {provider}:</b>\n<code>{error}</code>",
    "model_unknown_arg": "⚠️ Модель <code>{model}</code> не найдена в API {provider}.",
    "btn_refresh_models": "🔄 Обновить",
    "btn_file": "📁 .txt",
    "btn_close": "✖️ Закрыть",
    "file_sent": "Отправлен transcript.txt",
    "model_selected_toast": "Выбрана: {model}",
    "lim_header": "📊 <b>Лимиты API</b> (<code>{model}</code>)",
    "lim_owner": "▪ Владелец: <code>{owner}</code>{released}",
    "lim_api_field": "▪ {key}: <code>{val}</code>",
    "lim_audio_quota": "▪ Аудио-квота: <code>{val}</code>",
    "lim_audio_reset": "▪ Сброс аудио: <code>{val}</code>",
    "lim_req_quota": "▪ Запросы: <code>{val}</code>",
    "lim_req_reset": "▪ Сброс запросов: <code>{val}</code>",
    "lim_tok_quota": "▪ Токены: <code>{val}</code>",
    "lim_tok_reset": "▪ Сброс токенов: <code>{val}</code>",
    "lim_raw_header": "▪ {header}: <code>{val}</code>",
    "lim_no_headers_yet": "<i>Заголовков x-ratelimit-* пока нет (появятся после первого запроса).</i>",
    "groq_instructions": (
        "🔑 <b>Настройка Groq API</b>\n\n"
        "1. Войди на <a href='https://console.groq.com/home'>console.groq.com</a>\n"
        "2. Создай ключ в <a href='https://console.groq.com/keys'>API Keys</a>\n"
        "3. Укажи <code>groq_api_key</code> в <code>{prefix}cfg WhisperMod</code> (до 10 ключей: <code>ключ1, ключ2</code>)\n"
        "4. Вызови <code>{prefix}wmodels</code> для выбора модели и просмотра лимитов\n\n"
        "<b>Статус</b>\n"
        "▪ OpenAI: <code>{openai_keys}</code> кл. · <code>{openai_model}</code>\n"
        "▪ Groq: <code>{groq_keys}</code> кл. · <code>{groq_model}</code>\n"
        "▪ FFmpeg: {ffmpeg_state}\n"
        "▪ Переполнение: <code>{overflow_mode}</code>"
    ),
    "state_available": "✅ есть",
    "state_missing": "❌ нет",
    "state_auto": "авто",
}
_UI_EN = {
    "name": "WhisperMod",
    "_cls_doc": "Module for speech recognition using OpenAI Whisper and Groq APIs",
    "_cfg_api_key": "OpenAI API keys (up to 10, separated by comma/space/newline).",
    "_cfg_groq_api_key": "Groq API keys (up to 10, separated by comma/space/newline).",
    "_cfg_overflow_mode": "Overflow mode: pages | split | file | truncate.",
    "_cfg_split_delay": "Min delay (sec) between parts in split mode (auto-adjusted for slowmode).",
    "_cfg_temperature": "Sampling temperature (0.0–1.0).",
    "_cfg_prompt": "Optional prompt / vocabulary hint.",
    "_cfg_auto_voice": "Auto-transcribe voice messages in enabled chats.",
    "_cfg_auto_video": "Auto-transcribe video notes in enabled chats.",
    "_cfg_ignore_outgoing": "Skip outgoing voice/video notes in auto mode.",
    "_cfg_expandable_quote": "Collapse transcripts >500 chars into an expandable quote.",
    "audio_not_found": "⚠️ Reply to a voice message, video note, or audio/video file.",
    "recognized": "🎙 <b>{provider} · {model}</b>\n{transcription}",
    "recognized_part": "🎙 <b>{provider} · {model}</b> [<code>{part}/{total}</code>]\n{transcription}",
    "recognized_file_caption": "🎙 <b>{provider} · {model}</b> — <code>transcript.txt</code>",
    "recognized_truncated_suffix": "\n\n<i>… [truncated]</i>",
    "empty_result": "🔇 Empty transcript.",
    "error": "❌ <b>Transcription failed:</b>",
    "recognition": "🧠 Transcribing (<i>{provider} · {model}</i>)...",
    "converting": "⚙️ Converting audio...",
    "downloading": "⬇️ Downloading media...",
    "fetching_models": "🔄 Fetching models from API...",
    "no_models_in_api": "❌ {provider} returned no STT models.",
    "autowhisper_enabled": "✅ Auto-transcription ON (<i>{provider}</i>)\n\n{limits_block}",
    "autowhisper_disabled": "🛑 Auto-transcription OFF.",
    "no_api": "⚠️ Set <code>{key_name}</code> in <code>{prefix}cfg WhisperMod</code> (up to 10 keys).",
    "no_any_api": "⚠️ Set <code>api_key</code> or <code>groq_api_key</code> in <code>{prefix}cfg WhisperMod</code>.",
    "invalid_key": "❌ Invalid {provider} API key(s).",
    "rate_limited": "⏳ {provider} rate limit hit on all keys.",
    "api_conn_error": "🌐 {provider} API connection error.",
    "api_status_error": "❌ <b>{provider} HTTP {status}:</b>\n<code>{detail}</code>",
    "ffmpeg_missing": "❌ <code>ffmpeg</code> not found in <code>PATH</code>.",
    "conversion_error": "❌ <b>FFmpeg error:</b>\n<code>{detail}</code>",
    "session_expired": "⌛ Session expired. Run command again.",
    "models_title": "🎛 <b>{provider} STT models</b>",
    "models_selected_banner": "✅ Active: <code>{model}</code>",
    "models_count_line": "▪ Models: <code>{count}</code> | Keys: <code>{keys_count}</code>",
    "models_none_found": "<i>No STT models returned by {provider}.</i>",
    "models_fetch_error": "❌ <b>{provider} models error:</b>\n<code>{error}</code>",
    "model_unknown_arg": "⚠️ <code>{model}</code> not found in {provider} API.",
    "btn_refresh_models": "🔄 Refresh",
    "btn_file": "📁 .txt",
    "btn_close": "✖️ Close",
    "file_sent": "Sent transcript.txt",
    "model_selected_toast": "Set: {model}",
    "lim_header": "📊 <b>API limits</b> (<code>{model}</code>)",
    "lim_owner": "▪ Owner: <code>{owner}</code>{released}",
    "lim_api_field": "▪ {key}: <code>{val}</code>",
    "lim_audio_quota": "▪ Audio quota: <code>{val}</code>",
    "lim_audio_reset": "▪ Audio reset: <code>{val}</code>",
    "lim_req_quota": "▪ Requests: <code>{val}</code>",
    "lim_req_reset": "▪ Requests reset: <code>{val}</code>",
    "lim_tok_quota": "▪ Tokens: <code>{val}</code>",
    "lim_tok_reset": "▪ Tokens reset: <code>{val}</code>",
    "lim_raw_header": "▪ {header}: <code>{val}</code>",
    "lim_no_headers_yet": "<i>No x-ratelimit-* headers cached yet.</i>",
    "groq_instructions": (
        "🔑 <b>Groq API setup</b>\n\n"
        "1. Sign in at <a href='https://console.groq.com/home'>console.groq.com</a>\n"
        "2. Create a key in <a href='https://console.groq.com/keys'>API Keys</a>\n"
        "3. Set <code>groq_api_key</code> via <code>{prefix}cfg WhisperMod</code> (up to 10 keys: <code>key1, key2</code>)\n"
        "4. Run <code>{prefix}wmodels</code> to pick a model and check limits\n\n"
        "<b>Status</b>\n"
        "▪ OpenAI: <code>{openai_keys}</code> keys · <code>{openai_model}</code>\n"
        "▪ Groq: <code>{groq_keys}</code> keys · <code>{groq_model}</code>\n"
        "▪ FFmpeg: {ffmpeg_state}\n"
        "▪ Overflow: <code>{overflow_mode}</code>"
    ),
    "state_available": "✅ ok",
    "state_missing": "❌ missing",
    "state_auto": "auto",
}
_apply_premium(_UI_RU, _UI_EN)


class WhisperMod(ModuleBase):
    name = "WhisperMod"
    version = "1.0.2"
    author = "@nercymods & @Scp079Modules && ported to mcub by @rootslop"
    description = {
        "ru": "Транскрибация через OpenAI и Groq Whisper: ротация ключей, модели и лимиты из API",
        "en": "Speech-to-text via OpenAI & Groq Whisper with multi-key rotation and API model/limit parsing",
    }

    _ui_texts = {
        "ru": {
            "cmd_wmodels": "[openai|groq] [модель] — список STT-моделей из API, выбор и лимиты",
            "cmd_whispermodels": "Алиас wmodels: список STT-моделей, выбор и лимиты",
            "cmd_whisper": "[язык] — транскрибация через OpenAI (реплай на аудио/кружок/видео)",
            "cmd_gwhisper": "[язык] — транскрибация через Groq (реплай на аудио/кружок/видео)",
            "cmd_autowhspr": "Вкл/выкл автотранскрибацию OpenAI в чате",
            "cmd_gautowhspr": "Вкл/выкл автотранскрибацию Groq в чате",
            "cmd_gguide": "Настройка Groq API и статус модуля",
        },
        "en": {
            "cmd_wmodels": "[openai|groq] [model] — list STT models from the API, pick one, view limits",
            "cmd_whispermodels": "Alias of wmodels: list STT models, pick one, view limits",
            "cmd_whisper": "[lang] — transcribe via OpenAI (reply to audio/voice/video)",
            "cmd_gwhisper": "[lang] — transcribe via Groq (reply to audio/voice/video)",
            "cmd_autowhspr": "Toggle OpenAI auto-transcription in this chat",
            "cmd_gautowhspr": "Toggle Groq auto-transcription in this chat",
            "cmd_gguide": "Groq API setup guide and module status",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)
    config = ModuleConfig(
        ConfigValue(
            "api_key",
            "",
            description="Ключи OpenAI API (до 10 шт., через запятую/пробел/перенос)",
            validator=String(),
        ),
        ConfigValue(
            "groq_api_key",
            "",
            description="Ключи Groq API (до 10 шт., через запятую/пробел/перенос)",
            validator=String(),
        ),
        ConfigValue(
            "overflow_mode",
            "pages",
            description="Режим длинного текста: pages | split | file | truncate",
            validator=String(),
        ),
        ConfigValue(
            "split_delay",
            "0.8",
            description="Мин. задержка (сек) между частями в split, 0-30",
            validator=String(),
        ),
        ConfigValue(
            "temperature",
            "0.2",
            description="Температура сэмплирования (0.0-1.0)",
            validator=String(),
        ),
        ConfigValue(
            "prompt",
            "",
            description="Опциональная подсказка контекста / терминов",
            validator=String(),
        ),
        ConfigValue(
            "auto_voice",
            "true",
            description="Автораспознавание голосовых в включённых чатах (true/false)",
            validator=String(),
        ),
        ConfigValue(
            "auto_video",
            "true",
            description="Автораспознавание кружков в включённых чатах (true/false)",
            validator=String(),
        ),
        ConfigValue(
            "ignore_outgoing",
            "false",
            description="Игнорировать свои голосовые и кружки в авторежиме (true/false)",
            validator=String(),
        ),
        ConfigValue(
            "expandable_quote",
            "true",
            description="Сворачивать текст >500 символов в expandable-цитату (true/false)",
            validator=String(),
        ),
        ConfigValue(
            "language",
            "ru",
            description="Язык интерфейса модуля: ru | en",
            validator=String(),
        ),
    )
    _CFG_TYPES = {'split_delay': 'float', 'temperature': 'float', 'auto_voice': 'bool', 'auto_video': 'bool', 'ignore_outgoing': 'bool', 'expandable_quote': 'bool'}
    _CFG_DEFAULTS = {'api_key': '', 'groq_api_key': '', 'overflow_mode': 'pages', 'split_delay': '0.8', 'temperature': '0.2', 'prompt': '', 'auto_voice': 'true', 'auto_video': 'true', 'ignore_outgoing': 'false', 'expandable_quote': 'true', 'language': 'ru'}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._state: dict = {}
        self._me_id = None
        self._save_task = None
        self._clients: Dict[Tuple[str, str], Any] = {}
        self._client_lock = asyncio.Lock()
        self._key_index: Dict[str, int] = {"openai": 0, "groq": 0}
        self._active_tasks: Set[Tuple[int, int]] = set()
        self._semaphore = asyncio.Semaphore(MAX_CONCURRENT_JOBS)
        self._transcript_cache: "OrderedDict[str, Tuple[float, str]]" = OrderedDict()
        self._models_cache: Dict[str, ProviderModelsSnapshot] = {}
        self._live_rate_headers: Dict[str, Dict[str, str]] = {"openai": {}, "groq": {}}
        self._page_states: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._slowmode_cache: Dict[int, Tuple[float, int]] = {}

    async def on_load(self) -> None:
        await self._on_load_common()
        saved_limits = self._get_state("rate_limits", {})
        if isinstance(saved_limits, dict):
            for prov in ("openai", "groq"):
                if isinstance(saved_limits.get(prov), dict):
                    self._live_rate_headers[prov] = dict(saved_limits[prov])
        asyncio.create_task(self._prewarm_models())

    async def on_unload(self) -> None:
        async with self._client_lock:
            for client in self._clients.values():
                try:
                    await client.close()
                except Exception:
                    pass
            self._clients.clear()
        self._active_tasks.clear()
        self._transcript_cache.clear()
        self._models_cache.clear()
        self._page_states.clear()
        self._slowmode_cache.clear()
        await super().on_unload()

    @command("whispermodels", doc_ru="Алиас wmodels: список STT-моделей, выбор и лимиты",
             doc_en="Alias of wmodels: list STT models, pick one, view limits")
    async def cmd_whispermodels(self, event) -> None:
        await self.cmd_wmodels(event)


    # ---------- MCUB helpers (нативные) ----------
    def _p(self) -> str:
        """Динамический префикс MCUB, в текстах не хардкодим."""
        try:
            return self.get_prefix() or "?"
        except Exception:
            kernel = getattr(self, "kernel", None)
            config = getattr(kernel, "config", {}) or {}
            if isinstance(config, dict) and config.get("command_prefix"):
                return str(config["command_prefix"])
            return getattr(kernel, "custom_prefix", "?") or "?"

    @staticmethod
    def _msg(event):
        inner = getattr(event, "message", None)
        if inner is not None and not isinstance(inner, str) and hasattr(inner, "edit") and hasattr(inner, "id"):
            return inner
        return event

    def _args_raw(self, event) -> str:
        raw = getattr(event, "raw_text", None)
        if not raw:
            raw = getattr(self._msg(event), "raw_text", "") or ""
        parts = str(raw).split(maxsplit=1)
        return parts[1] if len(parts) > 1 else ""

    def _cfg_raw(self, key: str, default: str = "") -> str:
        try:
            value = self.config.get(key)
        except Exception:
            value = None
        return default if value is None else str(value)

    def _cfg(self, key: str):
        """Конфиг MCUB хранит строки; возвращаем тип оригинала."""
        default = self._CFG_DEFAULTS.get(key, "")
        raw = self._cfg_raw(key, default)
        kind = self._CFG_TYPES.get(key, "str")
        if kind == "bool":
            if isinstance(raw, bool):
                return raw
            return str(raw).strip().lower() in ("true", "1", "yes", "on", "да")
        if kind == "int":
            try:
                return int(float(str(raw).replace(",", ".")))
            except (TypeError, ValueError):
                return int(float(default or 0))
        if kind == "float":
            try:
                return float(str(raw).replace(",", "."))
            except (TypeError, ValueError):
                return float(default or 0)
        return "" if raw is None else str(raw)

    def _ui_lang(self) -> str:
        return "en" if self._cfg_raw("language", "ru").strip().lower().startswith("en") else "ru"

    def _s(self, key: str) -> str:
        ui = _UI_EN if self._ui_lang() == "en" else _UI_RU
        return ui.get(key) or _UI_RU.get(key) or _UI_EN.get(key) or key

    async def _load_state(self) -> None:
        try:
            raw = await self.db.db_get(self.name, "state")
            data = json.loads(raw) if isinstance(raw, str) and raw.strip() else {}
        except Exception:
            data = {}
        self._state = data if isinstance(data, dict) else {}

    async def _save_state(self) -> None:
        try:
            await self.db.db_set(
                self.name, "state", json.dumps(self._state, ensure_ascii=False))
        except Exception:
            logger.warning("%s state save failed", self.name)

    def _schedule_save(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._save_task and not self._save_task.done():
            return
        self._save_task = loop.create_task(self._save_state())

    def _get_state(self, key: str, default=None):
        return self._state.get(key, default)

    def _set_state(self, key: str, value) -> None:
        self._state[key] = value
        self._schedule_save()

    async def _on_load_common(self) -> None:
        await super().on_load()
        try:
            if getattr(self, "config", None) is not None:
                self.kernel.store_module_config_schema(self.name, self.config)
        except Exception:
            pass
        await self._load_state()
        try:
            me = await self.client.get_me()
            self._me_id = getattr(me, "id", None)
        except Exception:
            pass

    async def _answer(self, message, text: str, **_kw):
        """Своё сообщение редактируем, чужое — отвечаем новым (HTML)."""
        if isinstance(message, _FormHandle):
            await message.edit(text)
            return message
        msg = self._msg(message)
        if getattr(msg, "out", False):
            try:
                await msg.edit(text, parse_mode="html")
                return msg
            except Exception as exc:
                if "MessageNotModified" in type(exc).__name__:
                    return msg
        chat_id = getattr(msg, "chat_id", None)
        return await self.client.send_message(
            chat_id, text, parse_mode="html",
            reply_to=getattr(msg, "id", None))

    async def _edit_msg(self, msg, text: str, **kwargs):
        if isinstance(msg, _FormHandle):
            return await msg.edit(text, reply_markup=kwargs.get("reply_markup"))
        kwargs.setdefault("parse_mode", "html")
        try:
            await msg.edit(text, **kwargs)
        except Exception as exc:
            if "MessageNotModified" not in type(exc).__name__:
                raise
        return msg

    def _rich_available(self) -> bool:
        return getattr(getattr(self, "subinline", None), "rich_form", None) is not None

    @staticmethod
    def _button_style(label, callback, style=None) -> str:
        """Style rich-кнопки MCUB: primary/success/danger/link."""
        if style in ("primary", "success", "danger", "link"):
            return style
        text = str(label or "").lower()
        cb = getattr(callback, "__name__", "").lower()
        if "noop" in cb:
            return "link"
        if any(w in text or w in cb for w in (
                "удалить", "закрыть", "сброс", "заново", "остановить",
                "очистить", "блокир", "отмена", "delete", "close",
                "reset", "restart", "stop", "clear", "block", "ban",
                "cancel", "remove")) or any(
                m in text for m in ("🗑", "✖", "🚫")):
            return "danger"
        if "✅" in text or any(w in text or w in cb for w in (
                "играть", "продолжить", "подтверд", "сохранить",
                "применить", "включить", "play", "continue", "confirm",
                "save", "apply", "enable")):
            return "success"
        if "❌" in text and any(w in cb for w in ("toggle", "set_name")):
            return "link"
        if "move" not in cb and (
                any(w in text or w in cb for w in (
                    "назад", "вернуться", "back", "return", "prev",
                    "next", "page")) or any(
                    m in text for m in ("◀", "🔙", "«", "↩"))
                or re.fullmatch(r"[\d\s/]+", text.strip())):
            return "link"
        return "primary"

    def _rich_button(self, label: str, callback, args: tuple = (),
                     style: str | None = None) -> str:
        label = _TAG_RE.sub("", str(label)).strip() or "•"
        kwargs = {"args": tuple(args or ()), "ttl": 3600,
                  "html_tag": True,
                  "style": self._button_style(label, callback, style)}
        if getattr(self, "_me_id", None):
            kwargs["allow_user"] = self._me_id
        try:
            return self.Button.rich.inline(label, callback, **kwargs)
        except Exception:
            kwargs.pop("style", None)
            try:
                return self.Button.rich.inline(label, callback, **kwargs)
            except Exception:
                return f"<tg-badge>{html.escape(str(label))}</tg-badge>"

    def _rich_html(self, text: str, markup=None) -> str:
        body = str(text or "").replace(
            "<blockquote expandable>", "<blockquote>")
        # В rich-форме href-эмодзи не рендерится, нужен tg-emoji внутри ссылки.
        body = _HREF_EMOJI_RE.sub(
            lambda m: (f'<a href="tg://emoji?id={m.group(1)}">'
                       f'<tg-emoji emoji-id="{m.group(1)}">{m.group(2)}</tg-emoji></a>'),
            body)
        # Переносы -> <br/>, внутри <pre> сохраняем как есть.
        chunks = re.split(r"(<pre>.*?</pre>)", body, flags=re.S)
        body = "".join(
            chunk if chunk.startswith("<pre>") else chunk.replace("\n", "<br/>")
            for chunk in chunks)
        parts = [body] if body.strip() else []
        for row in markup or []:
            buttons = []
            for btn in row or []:
                if not isinstance(btn, dict):
                    continue
                label = str(btn.get("text") or "•")
                if btn.get("url"):
                    buttons.append(
                        f'<tg-button type="url" style="primary" '
                        f'url="{html.escape(str(btn["url"]), quote=True)}">'
                        f'{html.escape(_TAG_RE.sub("", label))}</tg-button>')
                elif btn.get("action") == "close":
                    buttons.append(self._rich_button(label, self._cb_close_rich))
                elif btn.get("callback") is not None:
                    buttons.append(self._rich_button(
                        label, btn["callback"], tuple(btn.get("args") or ()),
                        style=btn.get("style")))
                else:
                    buttons.append(
                        f"<tg-badge>{html.escape(_TAG_RE.sub('', label))}</tg-badge>")
            if buttons:
                parts.append(f"<p>{' '.join(buttons)}</p>")
        return "".join(parts)

    async def _send_form(self, message=None, text: str = "", reply_markup=None,
                         require_rich: bool = False, chat_id=None, **_kw):
        """Rich-форма MCUB с кнопками; без неё — обычный HTML-текст."""
        msg = self._msg(message) if message is not None else None
        chat_id = chat_id or getattr(msg, "chat_id", None)
        rich_form = getattr(getattr(self, "subinline", None), "rich_form", None)
        if rich_form is not None and chat_id:
            try:
                result = await rich_form(
                    chat_id, self._rich_html(text, reply_markup), ttl=3600)
                if isinstance(result, tuple):
                    success, rich_msg = (result + (None,))[:2]
                else:
                    success, rich_msg = bool(result), result
                if success:
                    if msg is not None and getattr(msg, "out", False):
                        try:
                            await msg.delete()
                        except Exception:
                            pass
                    return _FormHandle(self, chat_id, rich_msg=rich_msg)
            except Exception as exc:
                logger.warning("%s rich form failed: %s", self.name, exc)
        if require_rich:
            raise RuntimeError("rich form unavailable")
        plain = text or ""
        if reply_markup:
            plain += "\n\n<i>Кнопки недоступны: rich-формы не поддерживаются в этом чате.</i>"
        if msg is not None:
            sent = await self._answer(msg, plain)
            return _FormHandle(self, chat_id, plain_msg=sent)
        sent = await self.client.send_message(chat_id, plain, parse_mode="html")
        return _FormHandle(self, chat_id, plain_msg=sent)

    async def _edit_form(self, call, text: str = None, reply_markup=None, **_kw) -> bool:
        rich = self._rich_html(text or "", reply_markup)
        try:
            edit_rich = getattr(call, "edit_rich", None)
            if edit_rich is not None:
                await edit_rich(html=rich)
                return True
            from core.lib.types.inline_message import InlineMessage
            await InlineMessage.from_event(call, kernel=self.kernel).edit_rich(html=rich)
            return True
        except Exception as exc:
            if "MessageNotModified" in type(exc).__name__:
                return True
            logger.warning("%s form edit failed: %s", self.name, exc)
            await self._cb_answer(call, "Не удалось обновить форму", alert=True)
            return False

    @staticmethod
    async def _cb_answer(call, text: str = "", alert: bool = False,
                         show_alert: bool = False) -> None:
        text = str(text or "")[:190]
        try:
            await call.answer(text, alert=bool(alert or show_alert))
        except TypeError:
            try:
                await call.answer(text)
            except Exception:
                pass
        except Exception:
            pass

    async def _cb_close_rich(self, call) -> None:
        await self._cb_answer(call)
        try:
            await call.delete()
        except Exception:
            pass

    @staticmethod
    async def _cb_delete_call(call) -> None:
        await call.delete()

    @staticmethod
    def _call_chat_id(call):
        chat_id = getattr(call, "chat_id", None)
        if chat_id:
            return chat_id
        msg = getattr(call, "message", None)
        return getattr(msg, "chat_id", None)

    async def _prewarm_models(self):
        for prov in ("openai", "groq"):
            try:
                if self._get_api_keys(prov):
                    await self._fetch_provider_models(prov, force_refresh=False)
            except Exception:
                logger.debug("Background model prewarm skipped for %s", prov)

    def _get_api_keys(self, provider_key: str) -> List[str]:
        cfg_key = "groq_api_key" if provider_key == "groq" else "api_key"
        return _parse_api_keys(self._cfg(cfg_key))

    def _get_stored_model(self, provider_key: str) -> str:
        val = self._get_state(f"selected_model_{provider_key}", "")
        return str(val or "").strip()

    def _set_stored_model(self, provider_key: str, model_id: str):
        self._set_state(f"selected_model_{provider_key}", (model_id or "").strip())

    def _save_rate_headers(self, provider_key: str, headers: Dict[str, str]):
        if not headers:
            return
        merged = dict(self._live_rate_headers.get(provider_key, {}))
        merged.update(headers)
        self._live_rate_headers[provider_key] = merged
        try:
            self._set_state("rate_limits", self._live_rate_headers)
        except Exception:
            pass

    async def _get_client_for_key(self, provider_key: str, api_key: str):
        if AsyncOpenAI is None:
            raise RuntimeError("Пакет openai не установлен (pip install openai)")
        base_url = "https://api.groq.com/openai/v1" if provider_key == "groq" else None
        cache_key = (provider_key, api_key)
        async with self._client_lock:
            active_set = set(self._get_api_keys(provider_key))
            stale = [k for k in self._clients if k[0] == provider_key and k[1] not in active_set]
            for k in stale:
                old = self._clients.pop(k)
                try:
                    await old.close()
                except Exception:
                    pass

            client = self._clients.get(cache_key)
            if client is None:
                client = AsyncOpenAI(
                    api_key=api_key,
                    base_url=base_url,
                    timeout=60.0,
                    max_retries=2,
                )
                self._clients[cache_key] = client
        return client

    def _ordered_keys(self, provider_key: str) -> List[Tuple[int, str]]:
        keys = self._get_api_keys(provider_key)
        if not keys:
            key_name = "groq_api_key" if provider_key == "groq" else "api_key"
            raise ApiKeyMissingError(key_name)
        start = self._key_index.get(provider_key, 0) % len(keys)
        return [((start + i) % len(keys), keys[(start + i) % len(keys)]) for i in range(len(keys))]

    async def _resolve_active_model(self, provider_key: str) -> str:
        stored = self._get_stored_model(provider_key)
        if stored:
            return stored

        snap = await self._fetch_provider_models(provider_key, force_refresh=False)
        if not snap.models:
            prov_title = "Groq" if provider_key == "groq" else "OpenAI"
            raise NoModelsAvailableError(prov_title)

        chosen = snap.models[0].model_id
        self._set_stored_model(provider_key, chosen)
        return chosen

    @staticmethod
    def _extract_ratelimit_headers(headers: Any) -> Dict[str, str]:
        extracted: Dict[str, str] = {}
        if not headers:
            return extracted
        try:
            for k, v in headers.items():
                kl = str(k).lower()
                if kl.startswith("x-ratelimit-"):
                    extracted[kl] = str(v)
        except Exception:
            pass
        return extracted

    @staticmethod
    def _parse_model_object(item: Any, provider_key: str) -> ParsedModelInfo:
        mid = str(getattr(item, "id", "") or "").strip()
        extra: Dict[str, Any] = {}

        raw_extra = getattr(item, "model_extra", None)
        if isinstance(raw_extra, dict):
            extra.update(raw_extra)

        if hasattr(item, "model_dump"):
            try:
                dumped = item.model_dump()
                if isinstance(dumped, dict):
                    for k, v in dumped.items():
                        if k not in ("id", "object", "owned_by", "created") and v is not None:
                            extra[k] = v
            except Exception:
                pass

        active = bool(extra.pop("active", getattr(item, "active", True)))
        return ParsedModelInfo(
            model_id=mid,
            provider=provider_key,
            owned_by=str(getattr(item, "owned_by", "") or ""),
            created_ts=getattr(item, "created", None),
            active=active,
            extra_fields=extra,
        )

    async def _fetch_provider_models(
        self,
        provider_key: str,
        *,
        force_refresh: bool = False,
    ) -> ProviderModelsSnapshot:
        now = time.monotonic()
        cached = self._models_cache.get(provider_key)
        if (
            not force_refresh
            and cached is not None
            and (now - cached.fetched_at) < MODELS_CACHE_TTL
        ):
            return cached

        ordered = self._ordered_keys(provider_key)
        last_exc: Optional[Exception] = None
        page = None
        rate_headers: Dict[str, str] = {}

        for key_idx, api_key in ordered:
            try:
                client = await self._get_client_for_key(provider_key, api_key)
                try:
                    raw_resp = await client.models.with_raw_response.list()
                    rate_headers = self._extract_ratelimit_headers(raw_resp.headers)
                    page = raw_resp.parse()
                except (AttributeError, TypeError):
                    page = await client.models.list()
                self._key_index[provider_key] = key_idx
                break
            except (AuthenticationError, RateLimitError) as exc:
                last_exc = exc
                continue

        if page is None:
            if last_exc:
                raise last_exc
            raise RuntimeError("No API response")

        if rate_headers:
            self._save_rate_headers(provider_key, rate_headers)

        parsed_list: List[ParsedModelInfo] = []
        for item in getattr(page, "data", None) or []:
            mid = str(getattr(item, "id", "") or "").strip()
            if not mid or not _is_stt_model(mid):
                continue
            info = self._parse_model_object(item, provider_key)
            if info.active:
                parsed_list.append(info)

        parsed_list.sort(key=lambda m: m.model_id.lower())

        cur_stored = self._get_stored_model(provider_key)
        if parsed_list and (not cur_stored or all(m.model_id != cur_stored for m in parsed_list)):
            self._set_stored_model(provider_key, parsed_list[0].model_id)

        snap = ProviderModelsSnapshot(
            provider=provider_key,
            models=parsed_list,
            rate_headers=self._live_rate_headers.get(provider_key, {}),
            fetched_at=now,
        )
        self._models_cache[provider_key] = snap
        return snap

    async def _fetch_single_model_details(
        self,
        provider_key: str,
        model_id: str,
    ) -> Optional[ParsedModelInfo]:
        try:
            for key_idx, api_key in self._ordered_keys(provider_key):
                try:
                    client = await self._get_client_for_key(provider_key, api_key)
                    try:
                        raw_resp = await client.models.with_raw_response.retrieve(model_id)
                        headers = self._extract_ratelimit_headers(raw_resp.headers)
                        if headers:
                            self._save_rate_headers(provider_key, headers)
                        obj = raw_resp.parse()
                    except (AttributeError, TypeError):
                        obj = await client.models.retrieve(model_id)
                    self._key_index[provider_key] = key_idx
                    info = self._parse_model_object(obj, provider_key)
                    snap = self._models_cache.get(provider_key)
                    if snap:
                        for idx, existing in enumerate(snap.models):
                            if existing.model_id == model_id:
                                snap.models[idx] = info
                                break
                        snap.rate_headers = self._live_rate_headers.get(provider_key, {})
                    return info
                except (AuthenticationError, RateLimitError):
                    continue
        except Exception:
            logger.debug("Single model retrieve skipped for %s/%s", provider_key, model_id)
        return None

    # ─── Dynamic API Metadata & Rate-Limit Formatter ────────

    def _is_ru_locale(self) -> bool:
        return self._ui_lang() == "ru"

    def _format_model_limits_block(
        self,
        provider_key: str,
        model_id: str,
        meta: Optional[ParsedModelInfo] = None,
        live_headers: Optional[Dict[str, str]] = None,
    ) -> str:
        is_ru = self._is_ru_locale()
        headers = dict(self._live_rate_headers.get(provider_key, {}))
        if live_headers:
            headers.update(live_headers)

        lines = [self._s("lim_header").format(model=html.escape(model_id))]

        if meta:
            owner = meta.owned_by or ("Groq" if provider_key == "groq" else "OpenAI")
            released_str = ""
            if meta.created_ts:
                try:
                    dt_s = datetime.fromtimestamp(meta.created_ts, tz=timezone.utc).strftime("%Y-%m-%d")
                    released_str = f" · <code>{dt_s}</code>"
                except Exception:
                    pass
            lines.append(
                self._s("lim_owner").format(
                    owner=html.escape(owner),
                    released=released_str,
                )
            )

            for k, v in meta.extra_fields.items():
                if v is None or v == "" or v == [] or v == {}:
                    continue
                val_str = f"{v:,}" if isinstance(v, int) and not isinstance(v, bool) else str(v)
                lines.append(
                    self._s("lim_api_field").format(
                        key=html.escape(str(k)),
                        val=html.escape(val_str),
                    )
                )

        if not headers:
            lines.append(self._s("lim_no_headers_yet"))
            return "\n".join(lines)

        consumed: Set[str] = set()

        lim_aud = headers.get("x-ratelimit-limit-audio-seconds")
        rem_aud = headers.get("x-ratelimit-remaining-audio-seconds")
        rst_aud = headers.get("x-ratelimit-reset-audio-seconds")
        if lim_aud or rem_aud:
            consumed.update({
                "x-ratelimit-limit-audio-seconds",
                "x-ratelimit-remaining-audio-seconds",
            })
            lim_sec = _parse_duration_to_seconds(lim_aud)
            rem_sec = _parse_duration_to_seconds(rem_aud)
            if lim_sec is not None and rem_sec is not None:
                val = (
                    f"{_format_seconds_human(rem_sec, is_ru=is_ru)} / "
                    f"{_format_seconds_human(lim_sec, is_ru=is_ru)}"
                )
            elif lim_sec is not None:
                val = _format_seconds_human(lim_sec, is_ru=is_ru)
            elif rem_sec is not None:
                val = _format_seconds_human(rem_sec, is_ru=is_ru)
            else:
                val = f"{rem_aud or '?'} / {lim_aud or '?'}"
            lines.append(self._s("lim_audio_quota").format(val=html.escape(val)))

        if rst_aud:
            consumed.add("x-ratelimit-reset-audio-seconds")
            rst_sec = _parse_duration_to_seconds(rst_aud)
            rst_val = _format_seconds_human(rst_sec, is_ru=is_ru) if rst_sec is not None else rst_aud
            lines.append(self._s("lim_audio_reset").format(val=html.escape(rst_val)))

        lim_req = headers.get("x-ratelimit-limit-requests")
        rem_req = headers.get("x-ratelimit-remaining-requests")
        rst_req = headers.get("x-ratelimit-reset-requests")
        if lim_req or rem_req:
            consumed.update({
                "x-ratelimit-limit-requests",
                "x-ratelimit-remaining-requests",
            })
            val = f"{rem_req} / {lim_req}" if (rem_req and lim_req) else (lim_req or rem_req or "")
            lines.append(self._s("lim_req_quota").format(val=html.escape(val)))

        if rst_req:
            consumed.add("x-ratelimit-reset-requests")
            rst_sec = _parse_duration_to_seconds(rst_req)
            rst_val = _format_seconds_human(rst_sec, is_ru=is_ru) if rst_sec is not None else rst_req
            lines.append(self._s("lim_req_reset").format(val=html.escape(rst_val)))

        lim_tok = headers.get("x-ratelimit-limit-tokens")
        rem_tok = headers.get("x-ratelimit-remaining-tokens")
        rst_tok = headers.get("x-ratelimit-reset-tokens")
        if lim_tok or rem_tok:
            consumed.update({
                "x-ratelimit-limit-tokens",
                "x-ratelimit-remaining-tokens",
            })
            val = f"{rem_tok} / {lim_tok}" if (rem_tok and lim_tok) else (lim_tok or rem_tok or "")
            lines.append(self._s("lim_tok_quota").format(val=html.escape(val)))

        if rst_tok:
            consumed.add("x-ratelimit-reset-tokens")
            rst_sec = _parse_duration_to_seconds(rst_tok)
            rst_val = _format_seconds_human(rst_sec, is_ru=is_ru) if rst_sec is not None else rst_tok
            lines.append(self._s("lim_tok_reset").format(val=html.escape(rst_val)))

        for hk in sorted(headers.keys()):
            if hk in consumed:
                continue
            hv = headers[hk]
            if "second" in hk or "reset" in hk or "duration" in hk:
                parsed_s = _parse_duration_to_seconds(hv)
                if parsed_s is not None:
                    hv = _format_seconds_human(parsed_s, is_ru=is_ru)
            lines.append(
                self._s("lim_raw_header").format(
                    header=html.escape(hk),
                    val=html.escape(hv),
                )
            )

        return "\n".join(lines)

    # ─── Caches & Pagination Store ──────────────────────────

    def _cache_get_transcript(self, key: str) -> Optional[str]:
        if not key:
            return None
        entry = self._transcript_cache.get(key)
        if not entry:
            return None
        ts, text = entry
        if time.monotonic() - ts > TRANSCRIPT_CACHE_TTL:
            self._transcript_cache.pop(key, None)
            return None
        self._transcript_cache.move_to_end(key)
        return text

    def _cache_put_transcript(self, key: str, text: str):
        if not key or not text:
            return
        self._transcript_cache[key] = (time.monotonic(), text)
        self._transcript_cache.move_to_end(key)
        while len(self._transcript_cache) > TRANSCRIPT_CACHE_SIZE:
            self._transcript_cache.popitem(last=False)

    def _page_state_put(self, data: Dict[str, Any]) -> str:
        skey = hashlib.md5(f"{time.time_ns()}:{len(self._page_states)}".encode()).hexdigest()[:12]
        self._page_states[skey] = data
        self._page_states.move_to_end(skey)
        while len(self._page_states) > PAGINATION_STATES_MAX:
            self._page_states.popitem(last=False)
        return skey

    def _page_state_get(self, skey: str) -> Optional[Dict[str, Any]]:
        st = self._page_states.get(skey)
        if st is not None:
            self._page_states.move_to_end(skey)
        return st

    async def _get_chat_slowmode(self, chat_id: int) -> int:
        now = time.monotonic()
        cached = self._slowmode_cache.get(chat_id)
        if cached and (now - cached[0]) < SLOWMODE_CACHE_TTL:
            return cached[1]

        seconds = 0
        try:
            entity = await self.client.get_entity(chat_id)
            if isinstance(entity, Channel) and getattr(entity, "megagroup", False):
                full = await self.client(GetFullChannelRequest(entity))
                seconds = int(getattr(full.full_chat, "slowmode_seconds", 0) or 0)
        except Exception:
            seconds = 0

        self._slowmode_cache[chat_id] = (now, seconds)
        return seconds

    @staticmethod
    def _unwrap_message(msg_or_list) -> Optional[Message]:
        if isinstance(msg_or_list, list):
            return msg_or_list[0] if msg_or_list else None
        return msg_or_list

    @staticmethod
    def _inspect_media(message: Optional[Message]) -> Tuple[bool, bool, int, str, str]:
        if not message or getattr(message, "photo", None):
            return False, False, 0, "", ""

        file_obj = getattr(message, "file", None)
        file_size = int(getattr(file_obj, "size", 0) or 0)
        raw_ext = str(getattr(file_obj, "ext", "") or "").lower()
        doc = getattr(message, "document", None)
        unique_id = str(getattr(doc, "id", "") or f"{message.chat_id}:{message.id}")

        if getattr(message, "voice", None):
            return True, False, file_size, ".ogg", unique_id

        if getattr(message, "audio", None):
            ext = ".ogg" if raw_ext in OGG_ALIAS_EXTS else (raw_ext or ".mp3")
            return True, False, file_size, ext, unique_id

        if getattr(message, "video_note", None) or getattr(message, "video", None):
            return True, True, file_size, raw_ext or ".mp4", unique_id

        if not doc:
            return False, False, 0, "", ""

        mime = str(getattr(doc, "mime_type", "") or "").lower()
        if mime.startswith("audio/"):
            ext = ".ogg" if raw_ext in OGG_ALIAS_EXTS else (raw_ext or ".mp3")
            return True, False, file_size, ext, unique_id
        if mime.startswith("video/"):
            return True, True, file_size, raw_ext or ".mp4", unique_id

        if raw_ext in OGG_ALIAS_EXTS:
            return True, False, file_size, ".ogg", unique_id
        if raw_ext in DIRECT_API_EXTS or raw_ext in CONVERTIBLE_AUDIO_EXTS:
            return True, False, file_size, raw_ext, unique_id
        if raw_ext in VIDEO_EXTS:
            return True, True, file_size, raw_ext, unique_id

        return False, False, 0, "", ""

    def _disable_chat_auto_modes(self, chat_id: str):
        for key in ("autowhspr", "gautowhspr", "gautowhisper"):
            state = self._get_state(key, {})
            if isinstance(state, dict) and chat_id in state:
                state.pop(chat_id, None)
                self._set_state(key, state)

    def _toggle_auto_mode(
        self,
        setting_name: str,
        opposite_setting_name: str,
        chat_id: str,
    ) -> bool:
        current_state = self._get_state(setting_name, {})
        if not isinstance(current_state, dict):
            current_state = {}

        enabled = not bool(current_state.get(chat_id, False))
        if enabled:
            current_state[chat_id] = True
            opposite_state = self._get_state(opposite_setting_name, {})
            if isinstance(opposite_state, dict) and chat_id in opposite_state:
                opposite_state.pop(chat_id, None)
                self._set_state(opposite_setting_name, opposite_state)
        else:
            current_state.pop(chat_id, None)

        self._set_state(setting_name, current_state)
        return enabled

    def _should_auto_transcribe(self, message: Message) -> bool:
        if self._cfg("ignore_outgoing") and getattr(message, "out", False):
            return False
        if (
            getattr(message, "gif", False)
            or getattr(message, "sticker", False)
            or getattr(message, "photo", False)
        ):
            return False

        is_voice = bool(getattr(message, "voice", False))
        is_video_note = bool(getattr(message, "video_note", False))
        return (is_voice and self._cfg("auto_voice")) or (
            is_video_note and self._cfg("auto_video")
        )

    @staticmethod
    def _resolve_language(override_arg: str = "") -> Optional[str]:
        cand = (override_arg or "").strip()
        if cand and LANG_CODE_RE.fullmatch(cand):
            return cand.lower()
        return None

    # ─── FFmpeg Audio Extraction ────────────────────────────

    @staticmethod
    async def _transcode_to_mono_mp3(input_path: str, output_path: str):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise FfmpegMissingError()

        process = await asyncio.create_subprocess_exec(
            ffmpeg,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            input_path,
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "48k",
            output_path,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await process.communicate()

        if process.returncode != 0:
            detail = (
                stderr.decode("utf-8", errors="replace").strip()[-600:]
                if stderr
                else "Unknown FFmpeg exit code"
            )
            raise AudioConversionError(detail)

        if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
            raise AudioConversionError("Empty output stream (media may have no audio track)")

    # ─── API Transcription Call with Key Rotation ───────────

    async def _call_whisper_api(
        self,
        provider_key: str,
        model: str,
        file_payload: Any,
        language: Optional[str],
    ) -> str:
        try:
            temperature = float(self._cfg("temperature"))
        except (TypeError, ValueError):
            temperature = 0.2
        temperature = max(0.0, min(1.0, temperature))

        prompt = (self._cfg("prompt") or "").strip() or None
        kwargs: Dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "temperature": temperature,
        }
        if language:
            kwargs["language"] = language

        ordered = self._ordered_keys(provider_key)
        last_exc: Optional[Exception] = None

        for key_idx, api_key in ordered:
            client = await self._get_client_for_key(provider_key, api_key)

            if isinstance(file_payload, tuple):
                send_file: Any = file_payload
            else:
                file_payload.seek(0)
                send_file = file_payload

            try:
                try:
                    raw_resp = await client.audio.transcriptions.with_raw_response.create(
                        file=send_file,
                        **kwargs,
                    )
                    headers = self._extract_ratelimit_headers(raw_resp.headers)
                    if headers:
                        self._save_rate_headers(provider_key, headers)
                    response = raw_resp.parse()
                except (AttributeError, TypeError):
                    response = await client.audio.transcriptions.create(
                        file=send_file,
                        **kwargs,
                    )

                self._key_index[provider_key] = key_idx
                text = getattr(response, "text", None)
                if text is None and isinstance(response, str):
                    text = response
                return (text or "").strip()
            except (AuthenticationError, RateLimitError) as exc:
                last_exc = exc
                logger.warning(
                    "Whisper key #%d for %s failed (%s), rotating to next key...",
                    key_idx + 1,
                    provider_key,
                    type(exc).__name__,
                )
                continue

        if last_exc:
            raise last_exc
        raise RuntimeError("No API keys available")

    # ─── Delivery & Overflow Modes (pages / split / file / truncate) ─

    async def _edit_status(
        self,
        anchor_message: Message,
        status_message: Optional[Message],
        text: str,
    ):
        if status_message is not None:
            try:
                await self.client.edit_message(
                    anchor_message.chat_id,
                    status_message.id,
                    text,
                    parse_mode="html",
                )
                return
            except Exception:
                logger.debug("Could not edit Whisper status message", exc_info=True)

        try:
            await self._answer(anchor_message, text)
        except Exception:
            logger.exception("Could not deliver Whisper status/result")

    def _render_page_card(self, state: Dict[str, Any], page_idx: int) -> Tuple[str, List[List[dict]]]:
        pages: List[str] = state["pages"]
        total = len(pages)
        page_idx = page_idx % total
        provider = html.escape(state["provider"])
        model = html.escape(state["model"])
        body = html.escape(pages[page_idx])

        text = self._s("recognized_part").format(
            provider=provider,
            model=model,
            part=page_idx + 1,
            total=total,
            transcription=body,
        )

        skey = state["skey"]
        kb: List[List[dict]] = []
        if total > 1:
            kb.append([
                {"text": "◀️", "callback": self._cb_page, "args": (skey, page_idx - 1)},
                {"text": f"{page_idx + 1} / {total}", "callback": self._cb_noop},
                {"text": "▶️", "callback": self._cb_page, "args": (skey, page_idx + 1)},
            ])
        kb.append([
            {"text": self._s("btn_file"), "callback": self._cb_send_txt, "args": (skey,)},
            {"text": self._s("btn_close"), "action": "close"},
        ])
        return text, kb

    async def _cb_noop(self, call):
        try:
            await self._cb_answer(call)
        except Exception:
            pass

    async def _cb_page(self, call, skey: str, page_idx: int):
        state = self._page_state_get(skey)
        if not state:
            await self._edit_form(call, text=self._s("session_expired"))
            return
        text, kb = self._render_page_card(state, page_idx)
        await self._edit_form(call, text=text, reply_markup=kb)

    async def _cb_send_txt(self, call, skey: str):
        state = self._page_state_get(skey)
        if not state:
            try:
                await self._cb_answer(call, self._s("session_expired"), show_alert=True)
            except Exception:
                pass
            return

        buf = io.BytesIO(state["raw_text"].encode("utf-8"))
        buf.name = "transcript.txt"
        try:
            await self.client.send_file(
                state["chat_id"],
                buf,
                caption=self._s("recognized_file_caption").format(
                    provider=html.escape(state["provider"]),
                    model=html.escape(state["model"]),
                ),
                reply_to=state.get("reply_to"),
                parse_mode="html",
            )
            try:
                await self._cb_answer(call, self._s("file_sent"))
            except Exception:
                pass
        except Exception as exc:
            try:
                await self._cb_answer(call, str(exc)[:120], show_alert=True)
            except Exception:
                pass

    async def _send_split_messages(
        self,
        anchor_message: Message,
        status_message: Optional[Message],
        chunks: List[str],
        provider: str,
        model: str,
        reply_to_id: Optional[int],
    ):
        total = len(chunks)
        prov_escaped = html.escape(provider)
        model_escaped = html.escape(model)

        first_text = self._s("recognized_part").format(
            provider=prov_escaped,
            model=model_escaped,
            part=1,
            total=total,
            transcription=html.escape(chunks[0]),
        )
        await self._edit_status(anchor_message, status_message, first_text)

        if total <= 1:
            return

        chat_id = int(anchor_message.chat_id)
        chat_slowmode = await self._get_chat_slowmode(chat_id)
        min_delay = float(self._cfg("split_delay") or 0.8)
        step_delay = max(float(chat_slowmode) + 0.3 if chat_slowmode > 0 else 0.0, min_delay)

        for idx, chunk in enumerate(chunks[1:], 2):
            if step_delay > 0:
                await asyncio.sleep(step_delay)

            part_text = self._s("recognized_part").format(
                provider=prov_escaped,
                model=model_escaped,
                part=idx,
                total=total,
                transcription=html.escape(chunk),
            )

            for _attempt in range(3):
                try:
                    await self.client.send_message(
                        chat_id,
                        part_text,
                        reply_to=reply_to_id,
                        parse_mode="html",
                    )
                    break
                except SlowModeWaitError as exc:
                    wait_s = min(float(getattr(exc, "seconds", 5)) + 0.5, 120.0)
                    await asyncio.sleep(wait_s)
                except FloodWaitError as exc:
                    wait_s = float(getattr(exc, "seconds", 3))
                    if wait_s > 60:
                        logger.warning("FloodWait too long (%ss) while splitting Whisper output", wait_s)
                        return
                    await asyncio.sleep(wait_s + 0.5)
                except (
                    ChatGuestSendForbiddenError,
                    ChatWriteForbiddenError,
                    ChannelPrivateError,
                ):
                    return
                except Exception:
                    logger.exception("Failed sending Whisper split part %d/%d", idx, total)
                    return

    async def _send_file_transcript(
        self,
        anchor_message: Message,
        status_message: Optional[Message],
        transcription: str,
        provider: str,
        model: str,
        reply_to_id: Optional[int],
    ):
        preview_escaped = html.escape(transcription[:1200] + ("…" if len(transcription) > 1200 else ""))
        caption = (
            self._s("recognized_file_caption").format(
                provider=html.escape(provider),
                model=html.escape(model),
            )
            + f"\n\n<blockquote expandable>{preview_escaped}</blockquote>"
        )
        buf = io.BytesIO(transcription.encode("utf-8"))
        buf.name = "transcript.txt"

        try:
            await self.client.send_file(
                anchor_message.chat_id,
                buf,
                caption=caption,
                reply_to=reply_to_id,
                parse_mode="html",
            )
            if status_message is not None:
                try:
                    await status_message.delete()
                except Exception:
                    pass
        except Exception:
            logger.exception("Failed to send transcript.txt, falling back to split mode")
            chunks = _split_text_for_telegram(transcription)
            await self._send_split_messages(
                anchor_message, status_message, chunks, provider, model, reply_to_id
            )

    async def _deliver_transcription(
        self,
        anchor_message: Message,
        status_message: Optional[Message],
        transcription: str,
        provider: str,
        model: str,
        reply_to_id: Optional[int],
    ):
        if not transcription:
            await self._edit_status(anchor_message, status_message, self._s("empty_result"))
            return

        escaped = html.escape(transcription)
        if self._cfg("expandable_quote") and len(transcription) > EXPANDABLE_THRESHOLD:
            body = f"<blockquote expandable>{escaped}</blockquote>"
        else:
            body = escaped

        single_msg = self._s("recognized").format(
            provider=html.escape(provider),
            model=html.escape(model),
            transcription=body,
        )

        if len(single_msg) <= MAX_TELEGRAM_TEXT_LEN:
            await self._edit_status(anchor_message, status_message, single_msg)
            return

        mode = (self._cfg("overflow_mode") or "pages").lower()

        if mode == "truncate":
            suffix = self._s("recognized_truncated_suffix")
            header_budget = len(
                self._s("recognized").format(
                    provider=html.escape(provider),
                    model=html.escape(model),
                    transcription=suffix,
                )
            )
            allowed = max(200, MAX_TELEGRAM_TEXT_LEN - header_budget - 32)
            cut_chunks = _split_text_for_telegram(transcription, max_escaped_len=allowed)
            trunc_text = self._s("recognized").format(
                provider=html.escape(provider),
                model=html.escape(cut_chunks[0]) + suffix,
            )
            await self._edit_status(anchor_message, status_message, trunc_text)
            return

        if mode == "file":
            await self._send_file_transcript(
                anchor_message, status_message, transcription, provider, model, reply_to_id
            )
            return

        chunks = _split_text_for_telegram(transcription, max_escaped_len=SAFE_CHUNK_ESCAPED_LEN)

        if mode == "pages" and len(chunks) > 1:
            state: Dict[str, Any] = {
                "pages": chunks,
                "provider": provider,
                "model": model,
                "raw_text": transcription,
                "chat_id": int(anchor_message.chat_id),
                "reply_to": reply_to_id,
            }
            skey = self._page_state_put(state)
            state["skey"] = skey
            text, kb = self._render_page_card(state, 0)
            target = status_message or anchor_message
            try:
                await self._send_form(text=text, message=target, reply_markup=kb, require_rich=True)
                return
            except Exception:
                logger.debug("Inline pagination unavailable, falling back to split mode", exc_info=True)

        await self._send_split_messages(
            anchor_message, status_message, chunks, provider, model, reply_to_id
        )

    # ─── Core Transcription Pipeline ────────────────────────

    async def _process_transcription(
        self,
        message: Message,
        *,
        use_groq: bool = False,
        reply_to: Optional[int] = None,
        lang_override: str = "",
    ):
        provider_key = "groq" if use_groq else "openai"
        provider_label = "Groq" if use_groq else "OpenAI"
        media_message = message if reply_to is not None else await message.get_reply_message()

        is_supported, is_video, file_size, norm_ext, unique_id = self._inspect_media(media_message)
        if not media_message or not is_supported:
            if reply_to is None:
                await self._answer(message, self._s("audio_not_found"))
            return

        task_key = (int(media_message.chat_id), int(media_message.id))
        if task_key in self._active_tasks:
            return
        self._active_tasks.add(task_key)

        status_message: Optional[Message] = None
        tmpdir: Optional[str] = None

        try:
            self._ordered_keys(provider_key)
            model = await self._resolve_active_model(provider_key)
            language = self._resolve_language(lang_override)

            if reply_to is not None:
                try:
                    raw_status = await self.client.send_message(
                        message.chat_id,
                        self._s("downloading"),
                        reply_to=reply_to,
                        parse_mode="html",
                    )
                    status_message = self._unwrap_message(raw_status)
                except (
                    ChatGuestSendForbiddenError,
                    ChatWriteForbiddenError,
                    ChannelPrivateError,
                ):
                    self._disable_chat_auto_modes(str(message.chat_id))
                    return
            else:
                raw_status = await self._answer(message, self._s("downloading"))
                status_message = self._unwrap_message(raw_status)

            target_reply = reply_to if reply_to is not None else media_message.id

            cache_key = f"{unique_id}:{provider_label}:{model}:{language or 'auto'}"
            cached_text = self._cache_get_transcript(cache_key)
            if cached_text is not None:
                await self._deliver_transcription(
                    message, status_message, cached_text, provider_label, model, target_reply
                )
                return

            async with self._semaphore:
                can_direct_api = norm_ext in DIRECT_API_EXTS

                if can_direct_api and (file_size == 0 or file_size <= MAX_MEMORY_DOWNLOAD_SIZE):
                    mem_buf = io.BytesIO()
                    await media_message.download_media(file=mem_buf)
                    raw_bytes = mem_buf.getvalue()
                    if not raw_bytes:
                        raise RuntimeError("Telegram returned an empty media stream")

                    await self._edit_status(
                        message,
                        status_message,
                        self._s("recognition").format(
                            provider=provider_label,
                            model=html.escape(model),
                        ),
                    )
                    filename = f"media{norm_ext or '.ogg'}"
                    try:
                        transcription = await self._call_whisper_api(
                            provider_key, model, (filename, raw_bytes), language
                        )
                        self._cache_put_transcript(cache_key, transcription)
                        await self._deliver_transcription(
                            message, status_message, transcription, provider_label, model, target_reply
                        )
                        return
                    except BadRequestError:
                        if not shutil.which("ffmpeg"):
                            raise
                        tmpdir = tempfile.mkdtemp(prefix="mcub_whspr_")
                        src_path = os.path.join(tmpdir, filename)
                        with open(src_path, "wb") as fh:
                            fh.write(raw_bytes)
                        out_path = os.path.join(tmpdir, "transcoded.mp3")
                        await self._edit_status(message, status_message, self._s("converting"))
                        await self._transcode_to_mono_mp3(src_path, out_path)

                        await self._edit_status(
                            message,
                            status_message,
                            self._s("recognition").format(
                                provider=provider_label,
                                model=html.escape(model),
                            ),
                        )
                        with open(out_path, "rb") as audio_fh:
                            transcription = await self._call_whisper_api(
                                provider_key, model, audio_fh, language
                            )
                        self._cache_put_transcript(cache_key, transcription)
                        await self._deliver_transcription(
                            message, status_message, transcription, provider_label, model, target_reply
                        )
                        return

                if not can_direct_api and not shutil.which("ffmpeg"):
                    raise FfmpegMissingError()

                tmpdir = tempfile.mkdtemp(prefix="mcub_whspr_")
                downloaded_path = await media_message.download_media(file=tmpdir)
                if not downloaded_path or not os.path.isfile(downloaded_path):
                    raise RuntimeError("Telegram did not return a downloaded file")

                if can_direct_api and not is_video:
                    api_target_path = downloaded_path
                    if Path(downloaded_path).suffix.lower() == ".oga":
                        renamed = os.path.join(tmpdir, "voice.ogg")
                        os.replace(downloaded_path, renamed)
                        api_target_path = renamed
                else:
                    await self._edit_status(message, status_message, self._s("converting"))
                    api_target_path = os.path.join(tmpdir, "transcoded.mp3")
                    await self._transcode_to_mono_mp3(downloaded_path, api_target_path)

                await self._edit_status(
                    message,
                    status_message,
                    self._s("recognition").format(
                        provider=provider_label,
                        model=html.escape(model),
                    ),
                )

                try:
                    with open(api_target_path, "rb") as audio_fh:
                        transcription = await self._call_whisper_api(
                            provider_key, model, audio_fh, language
                        )
                except BadRequestError:
                    if api_target_path.endswith("transcoded.mp3") or not shutil.which("ffmpeg"):
                        raise
                    await self._edit_status(message, status_message, self._s("converting"))
                    compressed_path = os.path.join(tmpdir, "transcoded.mp3")
                    await self._transcode_to_mono_mp3(api_target_path, compressed_path)
                    await self._edit_status(
                        message,
                        status_message,
                        self._s("recognition").format(
                            provider=provider_label,
                            model=html.escape(model),
                        ),
                    )
                    with open(compressed_path, "rb") as audio_fh:
                        transcription = await self._call_whisper_api(
                            provider_key, model, audio_fh, language
                        )

                self._cache_put_transcript(cache_key, transcription)
                await self._deliver_transcription(
                    message, status_message, transcription, provider_label, model, target_reply
                )

        except ApiKeyMissingError as exc:
            text = self._s("no_api").format(
                key_name=str(exc),
                prefix=self._p(),
            )
            if status_message is not None:
                await self._edit_status(message, status_message, text)
            elif reply_to is None:
                await self._answer(message, text)

        except NoModelsAvailableError as exc:
            await self._edit_status(
                message,
                status_message,
                self._s("no_models_in_api").format(provider=html.escape(str(exc))),
            )

        except AuthenticationError:
            await self._edit_status(
                message,
                status_message,
                self._s("invalid_key").format(provider=provider_label),
            )

        except RateLimitError:
            await self._edit_status(
                message,
                status_message,
                self._s("rate_limited").format(provider=provider_label),
            )

        except APIConnectionError:
            await self._edit_status(
                message,
                status_message,
                self._s("api_conn_error").format(provider=provider_label),
            )

        except APIStatusError as exc:
            detail = html.escape(str(getattr(exc, "message", exc))[:400])
            await self._edit_status(
                message,
                status_message,
                self._s("api_status_error").format(
                    provider=provider_label,
                    status=getattr(exc, "status_code", "ERR"),
                    detail=detail,
                ),
            )

        except FfmpegMissingError:
            await self._edit_status(message, status_message, self._s("ffmpeg_missing"))

        except AudioConversionError as exc:
            logger.error("Audio conversion failed: %s", exc)
            await self._edit_status(
                message,
                status_message,
                self._s("conversion_error").format(detail=html.escape(str(exc)[:400])),
            )

        except Exception as exc:
            logger.exception("Whisper transcription error")
            error_text = (
                f"{self._s('error')}\n"
                f"<code>{html.escape(str(exc)[:600])}</code>"
            )
            await self._edit_status(message, status_message, error_text)

        finally:
            self._active_tasks.discard(task_key)
            if tmpdir:
                shutil.rmtree(tmpdir, ignore_errors=True)

    # ─── Interactive Model Browser & Selector (.wmodels) ──────

    def _render_models_view(
        self,
        provider_key: str,
        snap: ProviderModelsSnapshot,
        *,
        just_selected: bool = False,
    ) -> Tuple[str, List[List[dict]]]:
        prov_title = "OpenAI" if provider_key == "openai" else "Groq"
        current_model = self._get_stored_model(provider_key)
        keys_count = len(self._get_api_keys(provider_key))

        lines = [self._s("models_title").format(provider=prov_title) + "\n"]
        if just_selected:
            lines.append(
                self._s("models_selected_banner").format(model=html.escape(current_model))
            )

        lines.append(
            self._s("models_count_line").format(
                count=len(snap.models),
                keys_count=keys_count,
            )
        )

        if not snap.models:
            lines.append("\n" + self._s("models_none_found").format(provider=prov_title))
        else:
            lines.append("")
            active_meta = next((m for m in snap.models if m.model_id == current_model), None)
            lines.append(
                self._format_model_limits_block(
                    provider_key,
                    current_model,
                    meta=active_meta,
                    live_headers=snap.rate_headers,
                )
            )

        kb: List[List[dict]] = []

        prov_row: List[dict] = []
        if self._get_api_keys("openai"):
            lbl = "✅ OpenAI" if provider_key == "openai" else "OpenAI"
            prov_row.append({"text": lbl, "callback": self._cb_switch_provider, "args": ("openai",)})
        if self._get_api_keys("groq"):
            lbl = "✅ Groq" if provider_key == "groq" else "Groq"
            prov_row.append({"text": lbl, "callback": self._cb_switch_provider, "args": ("groq",)})
        if len(prov_row) > 1:
            kb.append(prov_row)

        row_buf: List[dict] = []
        for idx, m_info in enumerate(snap.models[:16]):
            is_cur = m_info.model_id == current_model
            btn_text = f"{'🔘 ' if is_cur else ''}{m_info.model_id}"
            row_buf.append({
                "text": btn_text[:34],
                "callback": self._cb_select_model,
                "args": (provider_key, idx),
            })
            if len(row_buf) == 2:
                kb.append(row_buf)
                row_buf = []
        if row_buf:
            kb.append(row_buf)

        kb.append([
            {"text": self._s("btn_refresh_models"), "callback": self._cb_refresh_models, "args": (provider_key,)},
            {"text": self._s("btn_close"), "action": "close"},
        ])

        return "\n".join(lines), kb

    async def _cb_switch_provider(self, call, provider_key: str):
        prov_title = "OpenAI" if provider_key == "openai" else "Groq"
        await self._edit_form(call, text=self._s("fetching_models"))
        try:
            snap = await self._fetch_provider_models(provider_key, force_refresh=False)
            cur = self._get_stored_model(provider_key)
            if cur:
                await self._fetch_single_model_details(provider_key, cur)
            text, kb = self._render_models_view(provider_key, snap, just_selected=False)
            await self._edit_form(call, text=text, reply_markup=kb)
        except Exception as exc:
            await self._edit_form(call, 
                text=self._s("models_fetch_error").format(
                    provider=prov_title,
                    error=html.escape(str(exc)[:300]),
                ),
                reply_markup=[[{"text": self._s("btn_close"), "action": "close"}]],
            )

    async def _cb_refresh_models(self, call, provider_key: str):
        prov_title = "OpenAI" if provider_key == "openai" else "Groq"
        await self._edit_form(call, text=self._s("fetching_models"))
        try:
            snap = await self._fetch_provider_models(provider_key, force_refresh=True)
            cur = self._get_stored_model(provider_key)
            if cur:
                await self._fetch_single_model_details(provider_key, cur)
            text, kb = self._render_models_view(provider_key, snap, just_selected=False)
            await self._edit_form(call, text=text, reply_markup=kb)
        except Exception as exc:
            await self._edit_form(call, 
                text=self._s("models_fetch_error").format(
                    provider=prov_title,
                    error=html.escape(str(exc)[:300]),
                ),
                reply_markup=[[{"text": self._s("btn_close"), "action": "close"}]],
            )

    async def _cb_select_model(self, call, provider_key: str, model_idx: int):
        snap = self._models_cache.get(provider_key)
        if not snap or not (0 <= model_idx < len(snap.models)):
            try:
                snap = await self._fetch_provider_models(provider_key, force_refresh=True)
            except Exception:
                await self._edit_form(call, text=self._s("session_expired"))
                return
            if not (0 <= model_idx < len(snap.models)):
                await self._edit_form(call, text=self._s("session_expired"))
                return

        chosen_model = snap.models[model_idx].model_id
        self._set_stored_model(provider_key, chosen_model)

        try:
            await self._cb_answer(call, self._s("model_selected_toast").format(model=chosen_model))
        except Exception:
            pass

        await self._fetch_single_model_details(provider_key, chosen_model)
        text, kb = self._render_models_view(provider_key, snap, just_selected=True)
        await self._edit_form(call, text=text, reply_markup=kb)

    # ─── Commands ───────────────────────────────────────────

    @command("wmodels", doc_ru="[openai|groq] [модель] — список STT-моделей из API, выбор и лимиты",
             doc_en="[openai|groq] [model] — list STT models from the API, pick one, view limits")
    async def cmd_wmodels(self, event) -> None:
        message = self._msg(event)
        """[openai|groq] [model_id] — list API STT models, select model, view limits"""
        has_openai = bool(self._get_api_keys("openai"))
        has_groq = bool(self._get_api_keys("groq"))

        if not has_openai and not has_groq:
            await self._answer(
                message,
                self._s("no_any_api").format(prefix=self._p()),
            )
            return

        args = self._args_raw(message).strip().split()
        target_provider: Optional[str] = None
        target_model: Optional[str] = None

        if args:
            first = args[0].lower()
            if first in ("openai", "oai"):
                target_provider = "openai"
                if len(args) > 1:
                    target_model = args[1]
            elif first in ("groq", "grq"):
                target_provider = "groq"
                if len(args) > 1:
                    target_model = args[1]
            else:
                target_model = args[0]

        if target_provider is None:
            target_provider = "groq" if has_groq else "openai"

        if not self._get_api_keys(target_provider):
            key_name = "groq_api_key" if target_provider == "groq" else "api_key"
            await self._answer(
                message,
                self._s("no_api").format(key_name=key_name, prefix=self._p()),
            )
            return

        status = await self._answer(message, self._s("fetching_models"))
        prov_title = "OpenAI" if target_provider == "openai" else "Groq"

        try:
            snap = await self._fetch_provider_models(target_provider, force_refresh=True)
        except Exception as exc:
            await self._answer(
                status,
                self._s("models_fetch_error").format(
                    provider=prov_title,
                    error=html.escape(str(exc)[:300]),
                ),
            )
            return

        just_selected = False

        if target_model:
            matched = next(
                (m for m in snap.models if m.model_id.lower() == target_model.lower()),
                None,
            )
            if not matched:
                await self._answer(
                    status,
                    self._s("model_unknown_arg").format(
                        model=html.escape(target_model),
                        provider=prov_title,
                    ),
                )
                return
            self._set_stored_model(target_provider, matched.model_id)
            just_selected = True

        active_id = self._get_stored_model(target_provider)
        if active_id:
            await self._fetch_single_model_details(target_provider, active_id)

        text, kb = self._render_models_view(target_provider, snap, just_selected=just_selected)
        target_msg = self._unwrap_message(status) or message
        try:
            await self._send_form(text=text, message=target_msg, reply_markup=kb, require_rich=True)
        except Exception:
            await self._answer(target_msg, text)

    @command("whisper", doc_ru="[язык] — транскрибация через OpenAI (реплай на аудио/кружок/видео)",
             doc_en="[lang] — transcribe via OpenAI (reply to audio/voice/video)")
    async def cmd_whisper(self, event) -> None:
        message = self._msg(event)
        """[lang] — transcribe via OpenAI (reply to audio/voice/video)"""
        lang = self._args_raw(message).strip()
        await self._process_transcription(
            message,
            use_groq=False,
            lang_override=lang,
        )

    @command("gwhisper", doc_ru="[язык] — транскрибация через Groq (реплай на аудио/кружок/видео)",
             doc_en="[lang] — transcribe via Groq (reply to audio/voice/video)")
    async def cmd_gwhisper(self, event) -> None:
        message = self._msg(event)
        """[lang] — transcribe via Groq (reply to audio/voice/video)"""
        lang = self._args_raw(message).strip()
        await self._process_transcription(
            message,
            use_groq=True,
            lang_override=lang,
        )

    @command("autowhspr", doc_ru="Вкл/выкл автотранскрибацию OpenAI в чате",
             doc_en="Toggle OpenAI auto-transcription in this chat")
    async def cmd_autowhspr(self, event) -> None:
        message = self._msg(event)
        """Toggle OpenAI auto-transcription in current chat"""
        chat_id = str(message.chat_id)
        enabled = self._toggle_auto_mode("autowhspr", "gautowhspr", chat_id)
        if enabled:
            try:
                model = await self._resolve_active_model("openai")
            except Exception:
                model = self._get_stored_model("openai") or "auto"
            snap = self._models_cache.get("openai")
            meta = next((m for m in snap.models if m.model_id == model), None) if snap else None
            limits_block = self._format_model_limits_block("openai", model, meta=meta)
            await self._answer(
                message,
                self._s("autowhisper_enabled").format(
                    provider=f"OpenAI · {html.escape(model)}",
                    limits_block=limits_block,
                ),
            )
        else:
            await self._answer(message, self._s("autowhisper_disabled"))

    @command("gautowhspr", doc_ru="Вкл/выкл автотранскрибацию Groq в чате",
             doc_en="Toggle Groq auto-transcription in this chat")
    async def cmd_gautowhspr(self, event) -> None:
        message = self._msg(event)
        """Toggle Groq auto-transcription in current chat"""
        chat_id = str(message.chat_id)
        enabled = self._toggle_auto_mode("gautowhspr", "autowhspr", chat_id)
        if enabled:
            try:
                model = await self._resolve_active_model("groq")
            except Exception:
                model = self._get_stored_model("groq") or "auto"
            snap = self._models_cache.get("groq")
            meta = next((m for m in snap.models if m.model_id == model), None) if snap else None
            limits_block = self._format_model_limits_block("groq", model, meta=meta)
            await self._answer(
                message,
                self._s("autowhisper_enabled").format(
                    provider=f"Groq · {html.escape(model)}",
                    limits_block=limits_block,
                ),
            )
        else:
            await self._answer(message, self._s("autowhisper_disabled"))

    @command("gguide", doc_ru="Настройка Groq API и статус модуля",
             doc_en="Groq API setup guide and module status")
    async def cmd_gguide(self, event) -> None:
        message = self._msg(event)
        """Groq API setup guide and module status"""
        oai_keys = len(self._get_api_keys("openai"))
        grq_keys = len(self._get_api_keys("groq"))
        ffmpeg_ok = bool(shutil.which("ffmpeg"))

        oai_model = self._get_stored_model("openai") or self._s("state_auto")
        grq_model = self._get_stored_model("groq") or self._s("state_auto")

        text = self._s("groq_instructions").format(
            prefix=self._p(),
            openai_keys=oai_keys,
            openai_model=html.escape(oai_model),
            groq_keys=grq_keys,
            groq_model=html.escape(grq_model),
            ffmpeg_state=self._s("state_available") if ffmpeg_ok else self._s("state_missing"),
            overflow_mode=self._cfg("overflow_mode"),
        )
        await self._answer(message, text)

    # ─── Watcher ────────────────────────────────────────────

    @watcher()
    async def auto_watcher(self, event) -> None:
        message = self._msg(event)
        """Unified auto-transcription watcher for voice and round video notes."""
        if not self._should_auto_transcribe(message):
            return

        chat_id = str(message.chat_id)
        groq_state = self._get_state("gautowhspr", {})
        if isinstance(groq_state, dict) and groq_state.get(chat_id, False):
            await self._process_transcription(
                message,
                use_groq=True,
                reply_to=message.id,
            )
            return

        openai_state = self._get_state("autowhspr", {})
        if isinstance(openai_state, dict) and openai_state.get(chat_id, False):
            await self._process_transcription(
                message,
                use_groq=False,
                reply_to=message.id,
            )
