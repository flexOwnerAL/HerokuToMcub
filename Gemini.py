# meta developer: @SenkoGuardianModules && ported to mcub by @rootslop
# meta banner: https://raw.githubusercontent.com/SenkoGuardian/SenkoGuardian.github.io/main/OfficialSenkoGuardianBanner.png
# meta pic: https://raw.githubusercontent.com/SenkoGuardian/SenkoGuardian.github.io/main/OfficialSenkoGuardianBanner.png
# requires: aiohttp httpx pytz markdown-it-py google-genai google-api-core Pillow

# name: Gemini
# author: @SenkoGuardianModules && ported to mcub by @rootslop
# version: 1.0.2
# description: Google Gemini / OpenRouter: чат с памятью, медиа, картинки, музыка, пресеты и авто-ответы (нативный порт под MCUB)
"""
Gemini — нативный MCUB-fork порт модуля @SenkoGuardianModules (оригинал 6.5.0).

Провайдеры Google Gemini и OpenRouter, история/память по чатам и глобальная,
пресеты системного промпта, авто-ответы (gauto), генерация картинок и музыки
(Lyria), анализ истории чата, экспорт/импорт памяти, пагинация длинных
ответов кнопками обычной inline-формы (rich-форма и текст — фолбэки).
Ключи только из конфига модуля (api_key / Openrouter_api_key), в файл не
встроены. Тяжёлые зависимости (google-genai, markdown-it-py, pytz, aiohttp,
Pillow) импортируются лениво: без google-genai модуль грузится, работает
OpenRouter и текстовые команды, Google-пути честно сообщают об отсутствии SDK.
Лог-канал форума Heroku из оригинала убран (в MCUB такого нет), подписки в
оригинале не было.

Команды (префикс свой, динамический): g, gask, gmusic, gimg, gskey, gch,
gprompt, gauto, gautochats, gclear, gpresets, gmemdel, gmemchats,
gmemexport, gmemimport, gmemfind, gmemoff, gmemon, gmemshow, gprovider,
gprofile, gmodel, gres.

Установка: отправить файл в Telegram и ответить на него командой iload
со своим префиксом.
"""

from __future__ import annotations

import asyncio
import base64
import html
import importlib
import io
import json
import logging
import os
import random
import re
import socket
import tempfile
import time
import uuid
from datetime import datetime, timezone as _dt_timezone
from typing import Any, Dict, List, Optional

from telethon import types as tg_types
from telethon.tl.types import DocumentAttributeFilename, DocumentAttributeSticker
from telethon.utils import get_display_name, get_peer_id
from telethon.errors.rpcerrorlist import (
    MessageTooLongError,
    ChatAdminRequiredError,
    UserNotParticipantError,
    ChannelPrivateError,
)

from core.lib.loader.module_base import ModuleBase, command, watcher
from core.lib.loader.module_config import Choice, ConfigValue, ModuleConfig, String

logger = logging.getLogger(__name__)

# Премиум-эмодзи Material Expressive, реальные ID (href-форма).
_EMOJI_IDS = {
    "check": ("5118861066981344121", "✅"),
    "error": ("5352826511328061481", "✖️"),
    "warning": ("5348171325124943057", "🔺"),
    "shield": ("5350363386238512939", "🔘"),
    "file": ("5352957447701047124", "📝"),
    "folder": ("5352954217885639975", "💭"),
    "settings": ("5348038425951904524", "🎚️"),
    "clock": ("5418384076090420168", "⏳"),
    "link": ("5352830479877843657", "🌐"),
    "search": ("5348549041728826116", "🎯"),
    "sparkle": ("5352775628850505976", "💫"),
    "green": ("5280654855843646320", "🟢"),
    "send": ("5350454607048913749", "➡️"),
    "bot": ("5352534827214085081", "🤖"),
}
EMOJI = {
    key: f'<a href="tg://emoji?id={emoji_id}">{char}</a>'
    for key, (emoji_id, char) in _EMOJI_IDS.items()
}
_HREF_EMOJI_RE = re.compile(
    r'<a\s+href=["\']tg://emoji\?id=(\d+)["\']\s*>(.*?)</a>', re.S)

DB_HISTORY_KEY = "gemini_conversations_v4"
DB_GAUTO_HISTORY_KEY = "gemini_gauto_conversations_v1"
DB_IMPERSONATION_KEY = "gemini_impersonation_chats"
DB_PRESETS_KEY = "gemini_prompt_presets"
DB_PAGER_CACHE_KEY = "gemini_pager_cache"
DB_KEY_MAP_KEY = "gemini_key_model_map"
DB_MEMORY_DISABLED_KEY = "gemini_memory_disabled_chats"
DB_SESSION_STATS_KEY = "gemini_session_stats_v1"
DB_PROVIDER_MODELS_KEY = "gemini_provider_models_v1"
GEMINI_TIMEOUT = 840
MAX_FFMPEG_SIZE = 90 * 1024 * 1024
CHECK_MODEL = "gemini-2.5-pro"
MODEL_PROFILE_CHOICES = ("auto", "balanced", "fast", "reasoning", "coding", "vision", "manual")


def _esc(value) -> str:
    return html.escape(str(value))


# ---------- ленивые тяжёлые зависимости ----------
class _PartShim:
    """Замена google.genai.types.Part, когда SDK нет (путь OpenRouter)."""
    def __init__(self, text=None, inline_data=None):
        self.text = text
        self.inline_data = inline_data


class _BlobShim:
    def __init__(self, mime_type=None, data=None):
        self.mime_type = mime_type
        self.data = data


class _GoogleTypesProxy:
    def __getattr__(self, name):
        try:
            mod = importlib.import_module("google.genai.types")
            return getattr(mod, name)
        except ImportError:
            if name == "Part":
                return _PartShim
            if name == "Blob":
                return _BlobShim
            raise ImportError(
                "google-genai не установлена: pip install google-genai")


_gtypes = _GoogleTypesProxy()
_google_available_cache = None


def _google_available() -> bool:
    global _google_available_cache
    if _google_available_cache is None:
        try:
            importlib.import_module("google.genai")
            _google_available_cache = True
        except Exception:
            _google_available_cache = False
    return _google_available_cache


def _genai_client(**kwargs):
    from google import genai
    return genai.Client(**kwargs)


def _is_google_api_error(e) -> bool:
    try:
        exc = importlib.import_module("google.api_core.exceptions")
        return isinstance(e, exc.GoogleAPIError)
    except Exception:
        return False


class _LazyModule:
    def __init__(self, name, fallbacks=None):
        self._name = name
        self._fallbacks = fallbacks or {}
        self._mod = None

    def __getattr__(self, item):
        if self._mod is None:
            try:
                self._mod = importlib.import_module(self._name)
            except ImportError:
                if item in self._fallbacks:
                    return self._fallbacks[item]
                raise
        return getattr(self._mod, item)


class _AiohttpClientError(Exception):
    pass


_aiohttp = _LazyModule("aiohttp", {
    "ClientError": _AiohttpClientError,
    "ClientTimeout": lambda **kw: kw,
})


class _UnknownTimeZoneError(Exception):
    pass


class _PytzProxy:
    def __getattr__(self, name):
        try:
            return getattr(importlib.import_module("pytz"), name)
        except ImportError:
            if name == "utc":
                return _dt_timezone.utc
            if name == "UnknownTimeZoneError":
                return _UnknownTimeZoneError
            if name == "timezone":
                def _tz(tz_name):
                    try:
                        from zoneinfo import ZoneInfo
                        return ZoneInfo(str(tz_name))
                    except Exception:
                        raise _UnknownTimeZoneError(str(tz_name))
                return _tz
            raise


_pytz = _PytzProxy()


class _MarkdownIt:
    """markdown-it-py лениво; без него — экранированный текст с <br>."""

    def __init__(self, *args, **kwargs):
        self._md = None
        try:
            from markdown_it import MarkdownIt
            self._md = MarkdownIt(*args, **kwargs)
        except Exception:
            self._md = None

    def enable(self, *args, **kwargs):
        if self._md is not None:
            self._md.enable(*args, **kwargs)
        return self

    def disable(self, *args, **kwargs):
        if self._md is not None:
            self._md.disable(*args, **kwargs)
        return self

    def render(self, text):
        if self._md is not None:
            return self._md.render(text)
        return "<p>" + html.escape(str(text)).replace("\n", "<br>") + "</p>"


def _pil_image_open(fileobj):
    from PIL import Image
    return Image.open(fileobj)


def _lazy_httpx():
    """httpx из requires оригинала: импортируется только по требованию."""
    return importlib.import_module("httpx")


# UI-тексты оригинала (знак § = динамический префикс, подставляется в _t/_fix_text).
_TEXTS = {
    "name": "Gemini",
    "cfg_api_key_doc": "API ключи Google Gemini, разделенные запятой. Будут скрыты.",
    "cfg_model_name_doc": "Модель Gemini.",
    "cfg_buttons_doc": "Включить интерактивные кнопки.",
    "cfg_system_instruction_doc": "Системная инструкция (промпт) для Gemini.",
    "cfg_max_history_length_doc": "Макс. кол-во пар 'вопрос-ответ' в памяти (0 - без лимита).",
    "cfg_timezone_doc": "Ваш часовой пояс. Список: https://en.wikipedia.org/wiki/List_of_tz_database_time_zones",
    "cfg_proxy_doc": "Прокси для обхода региональных блокировок. Формат: http://user:pass@host:port",
    "cfg_impersonation_prompt_doc": "Промпт для режима авто-ответа. {my_name} и {chat_history} будут заменены.",
    "cfg_impersonation_history_limit_doc": "Сколько последних сообщений из чата отправлять в качестве контекста для авто-ответа.",
    "cfg_impersonation_reply_chance_doc": "Вероятность ответа в режиме gauto (от 0.0 до 1.0). 0.2 = 20% шанс.",
    "cfg_temperature_doc": "Температура генерации (креативность). От 0.0 до 2.0. По умолчанию 1.0.",
    "cfg_google_search_doc": "Включить поиск Google (Grounding) для актуальной информации.",
    "cfg_image_model_doc": "Модель Gemini для генерации изображений (например: gemini-2.5-flash-image).",
    "cfg_inline_pagination_doc": "Использовать инлайн-кнопки для длинных ответов.",
    "cfg_global_memory_doc": "Включить ОБЩУЮ память для всех чатов.",
    "cfg_show_tokens_doc": "Показывать токены в ответе, если провайдер их вернул.",
    "cfg_show_time_doc": "Показывать время выполнения запроса.",
    "cfg_auto_model_doc": "Автоматически подбирать модель по профилю и запросу.",
    "cfg_model_profile_doc": "Профиль модели: auto, balanced, fast, reasoning, coding, vision, manual.",
    "no_api_key": (
        '❗️ <b>Api ключ(и) не настроен(ы).</b>\nПолучить Api ключ можно <a href="https://aistudio.google.com/app/apikey">здесь</a>.\n'
        '<b>Добавьте ключ(и) в конфиге модуля:</b> <code>§fcfg Gemini api_key</code>\n'
        'Так же можно использовать провайдера Openrouter <code>§fcfg Gemini provider</code>\n'
        'ℹ️ Получить Openrouter ключ можно <a href="https://openrouter.ai/settings/keys">здесь</a>'
    ),
    "no_api_key_Openrouter": '❗️ <b>API ключ для OpenRouter не настроен.</b>\nПолучить ключ можно <a href="https://openrouter.ai/settings/keys">здесь</a>.\n<b>Добавьте ключ в конфиге модуля:</b> <code>§fcfg Gemini Openrouter_api_key</code>',
    "invalid_api_key_Openrouter": '❗️ <b>Предоставленный API ключ OpenRouter недействителен.</b>\nУбедитесь, что он правильно скопирован из <a href="https://openrouter.ai/settings/keys">OpenRouter</a>.',
    "gmodel_list_title_Openrouter": "📋 <b>Доступные модели OpenRouter:</b>",
    "invalid_api_key": '❗️ <b>Предоставленный API ключ недействителен.</b>\nУбедитесь, что он правильно скопирован из <a href="https://aistudio.google.com/app/apikey">Google AI Studio</a> и что для него включен Gemini API.',
    "all_keys_exhausted": "❗️ <b>Все доступные API ключи ({}) исчерпали свою квоту.</b>\nПопробуйте позже или добавьте новые ключи в конфиге: <code>§fcfg Gemini api_key</code>",
    "no_prompt_or_media": "⚠️ <i>Нужен текст или ответ на медиа/файл.</i>",
    "processing": "<a href='tg://emoji?id=5418384076090420168'>⏳</a> <b>Обработка...</b>",
    "api_error": "❗️ <b>Ошибка API Google Gemini:</b>\n<code>{}</code>",
    "api_timeout": f"❗️ <b>Таймаут ответа от Gemini API ({GEMINI_TIMEOUT} сек).</b>",
    "blocked_error": "🚫 <b>Запрос/ответ заблокирован.</b>\n<code>{}</code>",
    "generic_error": "❗️ <b>Ошибка:</b>\n<code>{}</code>",
    "question_prefix": "💬 <b>Запрос:</b>",
    "response_prefix": "<a href='tg://emoji?id=5352775628850505976'>💫</a> <b>Gemini:</b>",
    "unsupported_media_type": "⚠️ <b>Формат медиа ({}) не поддерживается.</b>",
    "memory_status": "🧠 [{}/{}]",
    "memory_status_unlimited": "🧠 [{}/∞]",
    "memory_status_global": "🧠 [🌍 GLOBAL/{}]",
    "memory_cleared": "🧹 <b>Память диалога очищена.</b>",
    "memory_cleared_global": "🧹 <b>Глобальная память очищена.</b>",
    "memory_cleared_gauto": "🧹 <b>Память gauto в этом чате очищена.</b>",
    "no_memory_to_clear": "ℹ️ <b>В этом чате нет истории.</b>",
    "gres_global_cleared": "🧹 <b>Вся глобальная память очищена.</b>",
    "gres_no_global": "ℹ️ <b>Глобальная память и так пуста.</b>",
    "no_gauto_memory_to_clear": "ℹ️ <b>В этом чате нет истории gauto.</b>",
    "memory_chats_title": "🧠 <b>Чаты с историей ({}):</b>",
    "memory_chat_line": "  • {} (<code>{}</code>)",
    "no_memory_found": "ℹ️ Память Gemini пуста.",
    "media_reply_placeholder": "[ответ на медиа]",
    "btn_clear": "🧹 Очистить",
    "btn_regenerate": "🔄 Другой ответ",
    "no_last_request": "Последний запрос не найден для повторной генерации.",
    "memory_fully_cleared": "🧹 <b>Вся память Gemini полностью очищена (затронуто {} чатов).</b>",
    "gauto_memory_fully_cleared": "🧹 <b>Вся память gauto полностью очищена (затронуто {} чатов).</b>",
    "no_memory_to_fully_clear": "ℹ️ <b>Память Gemini и так пуста.</b>",
    "no_gauto_memory_to_fully_clear": "ℹ️ <b>Память gauto и так пуста.</b>",
    "response_too_long": "Ответ Gemini был слишком длинным и отправлен в виде файла.",
    "gclear_usage": "ℹ️ <b>Использование:</b> <code>§gclear [global/auto]</code>",
    "gres_usage": "ℹ️ <b>Использование:</b> <code>§gres [global/auto]</code>",
    "auto_mode_on": "🎭 <b>Режим авто-ответа включен в этом чате.</b>\nЯ буду отвечать на сообщения с вероятностью {}%.",
    "auto_mode_off": "🎭 <b>Режим авто-ответа выключен в этом чате.</b>",
    "auto_mode_chats_title": "🎭 <b>Чаты с активным авто-ответом ({}):</b>",
    "no_auto_mode_chats": "ℹ️ Нет чатов с включенным режимом авто-ответа.",
    "auto_mode_usage": "ℹ️ <b>Использование:</b> <code>§gauto on/off или[id/username] [on/off]</code>",
    "gauto_chat_not_found": "🚫 <b>Не удалось найти чат:</b> <code>{}</code>",
    "gauto_state_updated": "🎭 <b>Режим авто-ответа для чата {} {}</b>",
    "gauto_enabled": "включен",
    "gauto_disabled": "выключен",
    "gch_usage": "ℹ️ <b>Использование:</b>\n<code>§gch <кол-во> <вопрос></code>\n<code>§gch <id чата> <кол-во> <вопрос></code>",
    "gch_processing": "<a href='tg://emoji?id=5418384076090420168'>⏳</a> <b>Анализирую {} сообщений...</b>",
    "gch_result_caption": "Анализ последних {} сообщений",
    "gch_result_caption_from_chat": "Анализ последних {} сообщений из чата <b>{}</b>",
    "gch_invalid_args": "❗️ <b>Неверные аргументы.</b>\n{}",
    "gch_chat_error": "❗️ <b>Ошибка доступа к чату</b> <code>{}</code>: <i>{}</i>",
    "gask_no_prompt": "⚠️ <b>Введите вопрос или ответьте командой на сообщение.</b>",
    "gprovider_usage": "ℹ️ <b>Использование:</b> <code>§gprovider [gemini/openrouter]</code>",
    "gprovider_current": "🧩 <b>Текущий провайдер:</b> <code>{}</code>\n🧠 <b>Модель:</b> <code>{}</code>\n\n<code>§gprovider gemini</code>\n<code>§gprovider openrouter</code>",
    "gprovider_set": "✅ <b>Провайдер:</b> <code>{}</code>\n🧠 <b>Модель:</b> <code>{}</code>",
    "gprofile_usage": "ℹ️ <b>Использование:</b> <code>§gprofile [auto|balanced|fast|reasoning|coding|vision|manual]</code>",
    "gprofile_set": "✅ <b>Профиль модели:</b> <code>{}</code>\n🧠 <b>Для текущего провайдера:</b> <code>{}</code>",
    "gmodel_usage": "ℹ️ <b>Использование:</b> <code>§gmodel [модель] [--s|-s]</code>\n• [модель] — установить модель.\n• --s/-s — показать список доступных моделей.",
    "gmodel_list_title": "📋 <b>Доступные модели Gemini (по вашему API):</b>",
    "gmodel_list_item": "• <code>{}</code> — {} (поддержка: {})",
    "gmodel_img_support": "Поддержка изображений",
    "gmodel_no_support": "Нет поддержки изображений",
    "gmodel_img_warn": "⚠️ <b>Текущая модель ({}) не может генерировать изображения(или не доступна по API).</b>\nРекомендуем: <code>gemini-2.5-flash-image</code>",
    "gme_chat_not_found": "🚫 <b>Не удалось найти чат для экспорта:</b> <code>{}</code>",
    "gme_sent_to_saved": "💾 История экспортирована в избранное.",
    "new_sdk_missing": "⚠️ <b>Для работы модуля нужна библиотека google-genai.</b>\nВыполните: <code>pip install google-genai</code>",
    "gprompt_usage": "ℹ️ <b>Использование:</b>\n<code>§gprompt <текст/пресет></code> — установить.\n<code>§gprompt -c</code> — очистить.\n<code>§gpresets</code> — база пресетов.",
    "gprompt_updated": "✅ <b>Системный промпт обновлен!</b>\nДлина: {} символов.",
    "gprompt_cleared": "🗑 <b>Системный промпт очищен.</b>",
    "gprompt_current": "📝 <b>Текущий системный промпт:</b>",
    "gprompt_file_error": "❗️ <b>Ошибка чтения файла:</b> {}",
    "gprompt_file_too_big": "❗️ <b>Файл слишком большой</b> (лимит 1 МБ).",
    "gprompt_not_text": "❗️ Это не похоже на текстовый файл.(txt)",
    "gmodel_no_models": "⚠️ Не удалось получить список моделей.",
    "gmodel_list_error": "❗️ Ошибка получения списка: {}",
    "gimg_process": "<a href='tg://emoji?id=5352775628850505976'>💫</a> <b>Генерация...</b>\n🧠 <i>Модель: {model}</i>",
    "gpresets_usage": (
        "ℹ️ <b>Управление пресетами:</b>\n"
        "• <code>§gpresets save [Имя] текст</code> — сохранить (имя в скобках, если с пробелами).\n"
        "• <code>§gpresets load 1</code> или <code>имя</code> — загрузить по номеру/имени.\n"
        "• <code>§gpresets del 1</code> или <code>имя</code> — удалить.\n"
        "• <code>§gpresets list</code> — список."
    ),
    "gpreset_loaded": "✅ <b>Установлен пресет:</b> [<code>{}</code>]\nДлина: {} симв.", 
    "gpreset_saved": "💾 <b>Пресет сохранен!</b>\n🏷 <b>Имя:</b> {}\n№ <b>Индекс:</b> {}",
    "gpreset_deleted": "🗑 <b>Пресет удален:</b> {}",
    "gpreset_not_found": "🚫 Пресет с таким именем или индексом не найден.",
    "gpreset_list_head": "📋 <b>Ваши пресеты:</b>\n",
    "gpreset_empty": "📂 Список пресетов пуст.",
}


class Gemini(ModuleBase):
    name = "Gemini"
    version = "1.0.1"
    author = "@SenkoGuardianModules && ported to mcub by @rootslop"
    description = {
        "ru": "Google Gemini / OpenRouter: чат с памятью, медиа, картинки, музыка, пресеты, авто-ответы",
        "en": "Google Gemini / OpenRouter: chat with memory, media, images, music, presets, auto-replies",
    }

    # Значения хранятся строками; bool/provider/model_profile — Choice.
    config = ModuleConfig(
        ConfigValue("api_key", "", description="API ключи Google Gemini, разделенные запятой. Будут скрыты.", validator=String()),
        ConfigValue("Openrouter_api_key", "", description="API Key от OpenRouter (получить на openrouter.ai/settings/keys).", validator=String()),
        ConfigValue("provider", "google", description="Провайдер API: Gemini или OpenRouter.", validator=Choice(choices=["google", "openrouter"])),
        ConfigValue("model_name", "gemini-3-flash-preview", description="Модель Gemini.", validator=String()),
        ConfigValue("interactive_buttons", "true", description="Включить интерактивные кнопки.", validator=Choice(choices=["true", "false"])),
        ConfigValue("system_instruction", "", description="Системная инструкция (промпт) для Gemini.", validator=String()),
        ConfigValue("max_history_length", "800", description="Макс. кол-во пар 'вопрос-ответ' в памяти (0 - без лимита).", validator=String()),
        ConfigValue("global_memory", "false", description="Включить ОБЩУЮ память для всех чатов.", validator=Choice(choices=["true", "false"])),
        ConfigValue("show_tokens", "true", description="Показывать токены в ответе, если провайдер их вернул.", validator=Choice(choices=["true", "false"])),
        ConfigValue("show_time", "true", description="Показывать время выполнения запроса.", validator=Choice(choices=["true", "false"])),
        ConfigValue("auto_model", "false", description="Автоматически подбирать модель по профилю и запросу.", validator=Choice(choices=["true", "false"])),
        ConfigValue("model_profile", "manual", description="Профиль модели: auto, balanced, fast, reasoning, coding, vision, manual.", validator=Choice(choices=list(MODEL_PROFILE_CHOICES))),
        ConfigValue("timezone", "Europe/Moscow", description="Ваш часовой пояс (IANA, напр. Europe/Moscow).", validator=String()),
        ConfigValue("proxy", "", description="Прокси для обхода региональных блокировок. Формат: http://user:pass@host:port", validator=String()),
        ConfigValue(
            "impersonation_prompt",
            (
                "Ты — это я, пользователь Telegram по имени {my_name}. Твоя задача — отвечать в чате от моего имени, основываясь на последних сообщениях. "
                "Веди себя естественно, как обычный человек, а не как ассистент. Не признавайся, что ты — ИИ, даже если тебя спросят напрямую. "
                "Твоя личность:[Здесь опишите свой характер: остроумный, серьезный, саркастичный, дружелюбный и т.д.].\n"
                "Правила:\n- Отвечай кратко и по делу.\n- Используй неформальный язык, сленг.\n- Не отвечай на каждое сообщение.\n- На медиа (стикер, фото) реагируй как человек ('лол', 'ору', 'жиза').\n- Не используй префиксы и кавычки.\n\n"
                "ИСТОРИЯ ЧАТА:\n{chat_history}\n\n{my_name}:"
            ),
            description="Промпт для режима авто-ответа. {my_name} и {chat_history} будут заменены.",
            validator=String(),
        ),
        ConfigValue("impersonation_history_limit", "20", description="Сколько последних сообщений из чата отправлять в качестве контекста для авто-ответа.", validator=String()),
        ConfigValue("impersonation_reply_chance", "0.25", description="Вероятность ответа в режиме gauto (от 0.0 до 1.0). 0.2 = 20% шанс.", validator=String()),
        ConfigValue("gauto_in_pm", "false", description="Разрешить авто-ответы в личных сообщениях (ЛС).", validator=Choice(choices=["true", "false"])),
        ConfigValue("google_search", "false", description="Включить поиск Google (Grounding) для актуальной информации.", validator=Choice(choices=["true", "false"])),
        ConfigValue("temperature", "1.0", description="Температура генерации (креативность). От 0.0 до 2.0. По умолчанию 1.0.", validator=String()),
        ConfigValue("inline_pagination", "false", description="Использовать инлайн-кнопки для длинных ответов.", validator=Choice(choices=["true", "false"])),
        ConfigValue("image_model_name", "gemini-2.5-flash-image", description="Модель Gemini для генерации изображений (например: gemini-2.5-flash-image).", validator=String()),
    )

    _ui_texts = {
        "ru": {
            "cmd_g": '[текст или reply] — спросить у Gemini, анализирует ссылки и медиа',
            "cmd_gask": '[текст или reply] — быстрый вопрос без сохранения в память',
            "cmd_gmusic": '<промпт> — сгенерировать музыку через Gemini Lyria',
            "cmd_gimg": '<промпт> [reply на фото] — генерация/редактирование изображений',
            "cmd_gskey": '[-h] — сканировать API-ключи, -h статус из кеша',
            "cmd_gch": '<[id чата]> <кол-во> <вопрос> — проанализировать историю чата',
            "cmd_gprompt": '<текст/-c/reply на файл> — установить системный промпт',
            "cmd_gauto": '<on/off/[id] on/off> — авто-ответы в чате',
            "cmd_gautochats": 'Показать чаты с активным авто-ответом',
            "cmd_gclear": '[global/auto] — очистить память в чате',
            "cmd_gpresets": '<save/load/del/list> — управление пресетами промпта',
            "cmd_gmemdel": '[N] — удалить последние N пар из памяти',
            "cmd_gmemchats": 'Список чатов с активной памятью',
            "cmd_gmemexport": '[<id/@чат>] [auto] [-s] — экспорт памяти в JSON',
            "cmd_gmemimport": '[auto] — импорт памяти из JSON-файла (reply)',
            "cmd_gmemfind": '<слово> — поиск в памяти текущего чата',
            "cmd_gmemoff": 'Отключить память в этом чате',
            "cmd_gmemon": 'Включить память в этом чате',
            "cmd_gmemshow": '[auto] — показать память чата',
            "cmd_gprovider": '[gemini/openrouter] — сменить провайдера API',
            "cmd_gprofile": '[auto|balanced|fast|reasoning|coding|vision|manual] — профиль модели',
            "cmd_gmodel": '[модель] [-s] — узнать/сменить модель, -s список',
            "cmd_gres": '[global/auto] — очистить всю память'
        },
        "en": {
            "cmd_g": '[text or reply] — ask Gemini, analyzes links and media',
            "cmd_gask": '[text or reply] — quick question without saving to memory',
            "cmd_gmusic": '<prompt> — generate music via Gemini Lyria',
            "cmd_gimg": '<prompt> [reply to photo] — generate/edit images',
            "cmd_gskey": '[-h] — scan API keys, -h cached status',
            "cmd_gch": '<[chat id]> <count> <question> — analyze chat history',
            "cmd_gprompt": '<text/-c/reply to file> — set system prompt',
            "cmd_gauto": '<on/off/[id] on/off> — auto-replies in chat',
            "cmd_gautochats": 'Show chats with auto-reply enabled',
            "cmd_gclear": '[global/auto] — clear memory in chat',
            "cmd_gpresets": '<save/load/del/list> — manage prompt presets',
            "cmd_gmemdel": '[N] — delete last N pairs from memory',
            "cmd_gmemchats": 'List chats with active memory',
            "cmd_gmemexport": '[<id/@chat>] [auto] [-s] — export memory to JSON',
            "cmd_gmemimport": '[auto] — import memory from JSON file (reply)',
            "cmd_gmemfind": '<word> — search current chat memory',
            "cmd_gmemoff": 'Disable memory in this chat',
            "cmd_gmemon": 'Enable memory in this chat',
            "cmd_gmemshow": '[auto] — show chat memory',
            "cmd_gprovider": '[gemini/openrouter] — switch API provider',
            "cmd_gprofile": '[auto|balanced|fast|reasoning|coding|vision|manual] — model profile',
            "cmd_gmodel": '[model] [-s] — show/set model, -s list',
            "cmd_gres": '[global/auto] — clear all memory'
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    TEXT_MIME_TYPES = {
        "text/plain", "text/markdown", "text/html", "text/css", "text/csv",
        "application/json", "application/xml", "application/x-python", "text/x-python",
        "application/javascript", "application/x-sh",
    }

    CORE_PROVIDER_ORDER = ("google", "openrouter")

    PROVIDER_SPECS = {
        "google": {
            "label": "Gemini",
            "default_model": "gemini-3-flash-preview",
            "docs_url": "https://ai.google.dev/gemini-api/docs/models",
            "model_prefixes": ("gemini", "imagen", "lyria", "veo"),
            "profiles": {
                "balanced": "gemini-3-flash-preview",
                "fast": "gemini-2.5-flash",
                "reasoning": "gemini-3.1-pro-preview",
                "coding": "gemini-3.1-pro-preview-custom-tools",
                "vision": "gemini-3-flash-preview",
            },
            "fallback_models": (
                "gemini-3-flash-preview",
                "gemini-2.5-flash",
                "gemini-2.5-pro",
                "gemini-2.5-flash-lite",
                "gemini-2.5-flash-image",
            ),
        },
        "openrouter": {
            "label": "OpenRouter",
            "default_model": "google/gemini-3-flash-preview",
            "docs_url": "https://openrouter.ai/docs/docs/overview/models",
            "model_prefixes": ("/",),
            "profiles": {
                "balanced": "google/gemini-3-flash-preview",
                "fast": "google/gemini-3.1-flash-lite-preview",
                "reasoning": "google/gemini-3.1-pro-preview",
                "coding": "anthropic/claude-sonnet-4.6",
                "vision": "google/gemini-3-flash-preview",
            },
            "fallback_models": (
                "google/gemini-3-flash-preview",
                "google/gemini-2.5-flash",
                "google/gemini-2.5-pro",
                "anthropic/claude-sonnet-4",
                "openai/gpt-4o",
                "deepseek/deepseek-r1",
            ),
        },
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.prompt_presets = []
        self.conversations = {}
        self.gauto_conversations = {}
        self.last_requests = {}
        self.impersonation_chats = set()
        self._lock = asyncio.Lock()
        self.memory_disabled_chats = set()
        self.pager_cache = {}
        self.key_model_map = {}
        self.provider_models = {}
        self.key_cooldowns = {}
        self.session_stats = {"requests": 0, "tokens_in": 0, "tokens_out": 0,
                              "times": [], "start_time": time.time()}
        self._api_keys_cache: List[str] = []
        self.current_api_key_index = 0
        self.me = None
        self._db_cache: Dict[str, Any] = {}
        self._db_tokens: Dict[str, int] = {}
        self._cfg_token = 0
        self._db_broken = False

    @property
    def api_keys(self) -> List[str]:
        """Ключи всегда из конфига (правка в fcfg подхватывается без рестарта)."""
        try:
            raw = self._cfg("api_key", "")
            return [k.strip() for k in raw.split(",") if k.strip()]
        except Exception:
            return list(self._api_keys_cache)

    @api_keys.setter
    def api_keys(self, value) -> None:
        self._api_keys_cache = list(value or [])

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        try:
            self.me = await self.client.get_me()
        except Exception:
            self.me = None
        defaults = {
            DB_KEY_MAP_KEY: {}, DB_PROVIDER_MODELS_KEY: {},
            DB_MEMORY_DISABLED_KEY: [], DB_SESSION_STATS_KEY: {},
            DB_HISTORY_KEY: {}, DB_GAUTO_HISTORY_KEY: {},
            DB_PRESETS_KEY: [], DB_IMPERSONATION_KEY: [],
            DB_PAGER_CACHE_KEY: {},
        }
        for key, default in defaults.items():
            self._db_cache[key] = await self._db_get_json(key, default)
        self.key_model_map = self._db_cache.get(DB_KEY_MAP_KEY) or {}
        self.provider_models = self._db_cache.get(DB_PROVIDER_MODELS_KEY) or {}
        if not isinstance(self.provider_models, dict):
            self.provider_models = {}
        self.memory_disabled_chats = set(
            self._db_cache.get(DB_MEMORY_DISABLED_KEY) or [])
        saved_stats = self._db_cache.get(DB_SESSION_STATS_KEY) or {}
        if isinstance(saved_stats, dict):
            self.session_stats.update({
                "requests": int(saved_stats.get("requests", 0) or 0),
                "tokens_in": int(saved_stats.get("tokens_in", 0) or 0),
                "tokens_out": int(saved_stats.get("tokens_out", 0) or 0),
                "times": list(saved_stats.get("times", []) or [])[-200:],
                "start_time": time.time(),
            })
        keys_to_remove = [k for k in self.key_model_map if k not in self.api_keys]
        if keys_to_remove:
            for k in keys_to_remove:
                del self.key_model_map[k]
            self._db_set_cached(DB_KEY_MAP_KEY, self.key_model_map)
        self.conversations = self._load_history_from_db(DB_HISTORY_KEY)
        self.prompt_presets = self._db_cache.get(DB_PRESETS_KEY) or []
        if isinstance(self.prompt_presets, dict):
            self.prompt_presets = [{"name": k, "content": v}
                                   for k, v in self.prompt_presets.items()]
        self.gauto_conversations = self._load_history_from_db(DB_GAUTO_HISTORY_KEY)
        self.impersonation_chats = set(
            self._db_cache.get(DB_IMPERSONATION_KEY) or [])
        self.pager_cache = self._db_cache.get(DB_PAGER_CACHE_KEY) or {}
        if not _google_available():
            logger.warning(
                "Gemini: google-genai не установлена, Google-пути недоступны, "
                "OpenRouter работает. pip install google-genai")
        if not self.api_keys and not self._get_openrouter_keys():
            logger.warning("Gemini: API ключи не настроены (конфиг модуля).")

    # ---------- MCUB adapter ----------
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

    def _lang(self) -> str:
        for src in (getattr(self, "lang", None),
                    getattr(getattr(self, "kernel", None), "lang", None)):
            if isinstance(src, str) and src:
                return "en" if src.lower().startswith("en") else "ru"
        return "ru"

    def _s(self, key: str) -> str:
        table = self._ui_texts.get(self._lang()) or {}
        return table.get(key) or (self._ui_texts.get("ru") or {}).get(key, key)

    _PREMIUM_MAP = (
        ("❗️", "error"), ("❗", "error"), ("⚠️", "warning"), ("⚠", "warning"),
        ("✅", "check"), ("💾", "file"), ("📋", "file"), ("📂", "folder"),
        ("🔍", "search"), ("🛡️", "shield"), ("🛡", "shield"),
        ("⚙️", "settings"), ("🟢", "green"), ("🤖", "bot"), ("🔗", "link"),
    )

    def _fix_text(self, text) -> str:
        """§ -> динамический префикс; статус-эмодзи -> премиум href-форма."""
        text = str(text).replace("§", self._p())
        if "<pre" not in text:
            for char, name in self._PREMIUM_MAP:
                if char in text:
                    text = text.replace(char, EMOJI[name])
        return text

    def _t(self, key: str) -> str:
        return self._fix_text(_TEXTS.get(key, key))

    @staticmethod
    def _msg(event):
        # Telethon Message.message — это ТЕКСТ сообщения (str), а не вложенное
        # сообщение. Раньше _msg возвращал строку, и cmd_g падал на
        # status_msg.chat_id. Вложенное сообщение берём только если оно
        # реально похоже на Message (есть edit/id), иначе сам event.
        inner = getattr(event, "message", None)
        if inner is not None and not isinstance(inner, str) \
                and hasattr(inner, "edit") and hasattr(inner, "id"):
            return inner
        return event

    async def _refresh_msg(self, msg):
        """Перечитать сообщение; get_messages может вернуть список/None."""
        try:
            fresh = await self.client.get_messages(msg.chat_id, ids=msg.id)
        except Exception:
            return msg
        if isinstance(fresh, (list, tuple)):
            fresh = fresh[0] if fresh else None
        return fresh if fresh is not None and hasattr(fresh, "edit") else msg

    def _args_raw(self, event) -> str:
        raw = getattr(event, "raw_text", None)
        if not raw:
            raw = getattr(self._msg(event), "raw_text", "") or ""
        if raw:
            parts = str(raw).split(maxsplit=1)
            return parts[1] if len(parts) > 1 else ""
        try:
            raw = self.args_raw(event)
            if raw is not None:
                return str(raw)
        except Exception:
            pass
        return ""

    def _chat_id(self, obj) -> int:
        if isinstance(obj, int):
            return obj
        for attr in ("chat_id", "peer_id", "sender_id"):
            value = getattr(obj, attr, None)
            if value:
                try:
                    return int(value)
                except (TypeError, ValueError):
                    pass
        try:
            return int(get_peer_id(obj))
        except Exception:
            return 0

    # ----- config (типизированный доступ, значения строками) -----
    def _cfg(self, key: str, default: str = "") -> str:
        try:
            value = self.config.get(key)
        except Exception:
            value = None
        if value is None:
            return default
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    def _cfg_bool(self, key: str, default: bool = False) -> bool:
        value = self._cfg(key, "true" if default else "false")
        return value.strip().lower() in ("true", "1", "yes", "on", "да")

    def _cfg_int(self, key: str, default: int = 0) -> int:
        try:
            return int(float(str(self._cfg(key, str(default))).replace(",", ".")))
        except (TypeError, ValueError):
            return default

    def _cfg_float(self, key: str, default: float = 0.0) -> float:
        try:
            return float(str(self._cfg(key, str(default))).replace(",", "."))
        except (TypeError, ValueError):
            return default

    def _set_cfg(self, key: str, value) -> None:
        if isinstance(value, bool):
            value = "true" if value else "false"
        try:
            self.config[key] = str(value)
        except Exception:
            pass
        self._cfg_token += 1
        token = self._cfg_token
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        asyncio.ensure_future(self._save_config_later(token))

    async def _save_config_later(self, token: int) -> None:
        await asyncio.sleep(0.2)
        if token != self._cfg_token:
            return
        try:
            clean = {k: v for k, v in self.config.to_dict().items()
                     if v is not None}
            await self.kernel.save_module_config(self.name, clean)
        except Exception:
            pass

    def _store_config_schema(self) -> None:
        try:
            self.kernel.store_module_config_schema(self.name, self.config)
        except Exception:
            pass

    # ----- db: кэш + async db_get/db_set JSON -----
    async def _db_get_json(self, key: str, default):
        try:
            raw = await self.db.db_get(self.name, key)
            data = json.loads(raw) if isinstance(raw, str) and raw.strip() else default
            return data if isinstance(data, type(default)) else default
        except Exception:
            return default

    async def _db_set_json(self, key: str, data) -> None:
        try:
            await self.db.db_set(
                self.name, key, json.dumps(data, ensure_ascii=False, default=str))
        except Exception:
            logger.warning("%s: db save failed (%s)", self.name, key)

    def _db_set_cached(self, key: str, data) -> None:
        """Синхронная запись в кэш, персист — дебаунс-таской в db_set."""
        self._db_cache[key] = data
        token = self._db_tokens.get(key, 0) + 1
        self._db_tokens[key] = token
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        asyncio.ensure_future(self._db_flush_later(key, token))

    async def _db_flush_later(self, key: str, token: int) -> None:
        await asyncio.sleep(0.2)
        if self._db_tokens.get(key) != token:
            return
        await self._db_set_json(key, self._db_cache.get(key))

    # ----- answer / forms / buttons -----
    async def _answer_text(self, event, text: str):
        message = self._msg(event)
        try:
            edited = await message.edit(text, parse_mode="html", link_preview=False)
            if edited is not None and hasattr(edited, "edit"):
                try:
                    edited.text = text
                except Exception:
                    pass
                return edited
            try:
                message.text = text
            except Exception:
                pass
            return message
        except Exception as e:
            if "MessageNotModified" in type(e).__name__:
                return message
        try:
            return await message.reply(text, parse_mode="html", link_preview=False)
        except Exception:
            logger.warning("%s: answer failed", self.name)
            return message

    async def _utils_answer(self, target, text, file=None, reply_markup=None):
        """Аналог utils.answer оригинала: edit команды/статуса, форма с кнопками."""
        text = self._fix_text(text)
        message = self._msg(target)
        if file is not None:
            chat_id = self._chat_id(message)
            await self.client.send_file(
                chat_id, file, caption=text[:1024],
                reply_to=getattr(message, "id", None))
            return message
        if reply_markup:
            await self._send_form(target, text, reply_markup)
            return message
        return await self._answer_text(target, text)

    @staticmethod
    def _button_style(label, callback=None, style=None, data=None) -> str:
        """Style по семантике: danger/success/primary, link — только rich."""
        if style in ("primary", "success", "danger", "link"):
            return style
        text = str(label or "").lower()
        cb = getattr(callback, "__name__", "").lower()
        data = str(data or "").lower()
        if any(w in text or w in cb or w in data for w in (
                "очистить", "закрыть", "удалить", "clear", "close", "delete")) \
                or any(m in text for m in ("❌", "🗑")):
            return "danger"
        if "✅" in text or any(w in text or w in cb for w in (
                "включить", "сохранить", "enable", "save")):
            return "success"
        if "noop" in data or any(m in text for m in ("◀", "▶")) \
                or re.fullmatch(r"\d+/\d+", text.strip()):
            return "link"
        return "primary"

    def _btn_callback_args(self, btn):
        callback = btn.get("callback")
        args = tuple(btn.get("args") or ())
        if callback is None and btn.get("data") is not None:
            callback = self._cb_data
            args = (str(btn["data"]),)
        if callback is None:
            callback = self._cb_noop
        return callback, args

    def _classic_button(self, btn):
        """Обычная кнопка: style только primary/success/danger (без link)."""
        label = re.sub(r"<[^>]+>", "", str(btn.get("text", ""))).strip() or " "
        callback, args = self._btn_callback_args(btn)
        style = self._button_style(label, callback, btn.get("style"), btn.get("data"))
        if style == "link":
            style = "primary"
        kwargs = {"args": args, "ttl": 86400, "allow_user": "all", "style": style}
        try:
            return self.Button.inline(label, callback, **kwargs)
        except Exception:
            kwargs.pop("style", None)
            return self.Button.inline(label, callback, **kwargs)

    def _rich_button(self, btn) -> str:
        label = re.sub(r"<[^>]+>", "", str(btn.get("text", ""))).strip() or " "
        callback, args = self._btn_callback_args(btn)
        kwargs = {"args": args, "ttl": 86400, "html_tag": True,
                  "style": self._button_style(label, callback, btn.get("style"),
                                               btn.get("data"))}
        try:
            return self.Button.rich.inline(label, callback, **kwargs)
        except Exception:
            kwargs.pop("style", None)
            try:
                return self.Button.rich.inline(label, callback, **kwargs)
            except Exception:
                return f"<tg-badge>{html.escape(label)}</tg-badge>"

    def _classic_buttons(self, rows):
        if not rows:
            return None
        return [[self._classic_button(btn) if isinstance(btn, dict) else btn
                 for btn in row] for row in rows]

    @staticmethod
    def _richify(text: str) -> str:
        text = _HREF_EMOJI_RE.sub(
            lambda m: (f'<a href="tg://emoji?id={m.group(1)}">'
                       f'<tg-emoji emoji-id="{m.group(1)}">{m.group(2)}'
                       f'</tg-emoji></a>'),
            str(text))
        return text.replace("\n", "<br/>")

    def _rich_html(self, text: str, rows=None) -> str:
        parts = [f"<p>{self._richify(text)}</p>"]
        for row in rows or []:
            buttons = [self._rich_button(btn) if isinstance(btn, dict) else str(btn)
                       for btn in row]
            if buttons:
                parts.append(f"<p>{' '.join(buttons)}</p>")
        return "".join(parts)

    async def _send_form(self, event, text: str, rows=None,
                         ttl: int = 86400) -> bool:
        """Обычная inline-форма; фолбэки: rich-форма, затем текст без кнопок."""
        text = self._fix_text(text)
        chat_id = self._chat_id(self._msg(event))
        form = getattr(self.subinline, "form", None)
        if form is not None and chat_id:
            try:
                success, _sent = await form(
                    chat_id, text, buttons=self._classic_buttons(rows),
                    ttl=ttl, parse_mode="html")
                if success:
                    try:
                        await self._msg(event).delete()
                    except Exception:
                        pass
                    return True
            except Exception as e:
                logger.warning("%s: inline form failed: %s", self.name, e)
        rich_form = getattr(self.subinline, "rich_form", None)
        if rich_form is not None and chat_id:
            try:
                success, _sent = await rich_form(
                    chat_id, self._rich_html(text, rows), ttl=ttl)
                if success:
                    try:
                        await self._msg(event).delete()
                    except Exception:
                        pass
                    return True
            except Exception as e:
                logger.warning("%s: rich form failed: %s", self.name, e)
        await self._answer_text(event, text)
        return False

    async def _edit_call(self, call, text: str, rows=None) -> bool:
        text = self._fix_text(text)
        buttons = self._classic_buttons(rows)
        targets = [call]
        try:
            from core.lib.types.inline_message import InlineMessage
            targets.append(InlineMessage.from_event(call, kernel=self.kernel))
        except Exception:
            pass
        for target in targets:
            try:
                await target.edit(text, buttons=buttons, parse_mode="html")
                return True
            except Exception as e:
                if "MessageNotModified" in type(e).__name__:
                    return True
            try:
                edit_rich = getattr(target, "edit_rich", None)
                if edit_rich is not None:
                    await edit_rich(html=self._rich_html(text, rows))
                    return True
            except Exception as e:
                if "MessageNotModified" in type(e).__name__:
                    return True
        logger.warning("%s: form edit failed", self.name)
        return False

    async def _call_edit(self, call, text=None, reply_markup=None, **kwargs):
        if text is None:
            text = kwargs.get("text", "")
        return await self._edit_call(call, text, reply_markup)

    @staticmethod
    async def _answer_call(call, text: str = "", alert: bool = False,
                           **kwargs) -> None:
        if "show_alert" in kwargs:
            alert = bool(kwargs["show_alert"])
        try:
            await call.answer(text, alert=alert)
            return
        except TypeError:
            pass
        except Exception:
            return
        try:
            await call.answer(text)
        except Exception:
            pass

    async def _cb_noop(self, call, *args) -> None:
        await self._answer_call(call)

    @staticmethod
    def _is_call(entity) -> bool:
        return hasattr(entity, "answer") and not hasattr(entity, "raw_text")

    def _call_chat_id(self, call):
        for obj in (call, getattr(call, "message", None),
                    getattr(call, "_call", None), getattr(call, "_query", None),
                    getattr(call, "event", None)):
            if obj is not None:
                value = getattr(obj, "chat_id", None)
                if value:
                    return value
        return None

    def _call_msg_id(self, call):
        for obj in (call, getattr(call, "_call", None),
                    getattr(call, "_query", None), getattr(call, "event", None)):
            if obj is not None:
                for attr in ("message_id", "msg_id"):
                    value = getattr(obj, attr, None)
                    if value:
                        return value
        message = getattr(call, "message", None)
        return getattr(message, "id", None)

    def _normalize_provider_name(self, provider: str = None) -> str:
        provider = str(provider or self._cfg("provider", "google") or "google").strip().lower()
        return {"gemini": "google", "google": "google", "or": "openrouter", "openrouter": "openrouter"}.get(provider, provider)

    def _provider_spec(self, provider: str = None) -> dict:
        return self.PROVIDER_SPECS.get(self._normalize_provider_name(provider), self.PROVIDER_SPECS["google"])

    def _provider_label(self, provider: str = None) -> str:
        return self._provider_spec(provider).get("label", "Gemini")

    def _provider_default_model(self, provider: str = None) -> str:
        return self._provider_spec(provider).get("default_model", "gemini-3-flash-preview")

    def _save_provider_models(self):
        self._db_set_cached(DB_PROVIDER_MODELS_KEY, self.provider_models)

    def _provider_model_entry(self, provider: str = None) -> dict:
        provider = self._normalize_provider_name(provider)
        entry = self.provider_models.get(provider, "")
        if isinstance(entry, dict):
            return {
                "model": str(entry.get("model") or "").strip(),
                "manual": bool(entry.get("manual", True)),
                "profile": str(entry.get("profile") or "manual").strip().lower(),
                "auto_model": bool(entry.get("auto_model", False)),
            }
        value = str(entry or "").strip()
        return {"model": value, "manual": bool(value), "profile": "manual", "auto_model": False}

    def _remember_provider_model(self, provider: str = None, model_name: str = None, manual: bool = None):
        provider = self._normalize_provider_name(provider)
        if provider not in self.PROVIDER_SPECS:
            return
        model_name = str(model_name or self._cfg("model_name", "gemini-3-flash-preview") or "").strip()
        if not model_name:
            return
        if manual is None:
            manual = (not self._cfg_bool("auto_model", False)) or str(self._cfg("model_profile", "manual") or "").lower() == "manual"
        self.provider_models[provider] = {
            "model": model_name,
            "manual": bool(manual),
            "profile": str(self._cfg("model_profile", "manual") or ("manual" if manual else "auto")).strip().lower(),
            "auto_model": bool(self._cfg_bool("auto_model", False)) if not manual else False,
        }
        self._save_provider_models()

    def _restore_provider_model(self, provider: str) -> str:
        provider = self._normalize_provider_name(provider)
        entry = self._provider_model_entry(provider)
        saved = entry.get("model")
        if saved:
            self._set_cfg("model_name", saved)
            self._set_cfg("auto_model", bool(entry.get("auto_model", False)) if not entry.get("manual", True) else False)
            profile = str(entry.get("profile") or "manual").lower()
            self._set_cfg("model_profile", profile if profile in MODEL_PROFILE_CHOICES else "manual")
            return saved
        default = self._provider_default_model(provider)
        self._set_cfg("model_name", default)
        return default

    def _provider_profile_models(self, provider: str = None) -> dict:
        provider = self._normalize_provider_name(provider)
        profiles = dict(self._provider_spec(provider).get("profiles", {}) or {})
        default = self._provider_default_model(provider)
        profiles.setdefault("auto", default)
        profiles.setdefault("balanced", default)
        profiles.setdefault("manual", self._cfg("model_name", "gemini-3-flash-preview") or default)
        return profiles

    def _provider_curated_models(self, provider: str = None) -> list:
        models = list(self._provider_spec(provider).get("fallback_models", ()) or ())
        return list(dict.fromkeys([str(model).strip() for model in models if str(model).strip()]))

    def _model_matches_provider(self, model_name: str, provider: str) -> bool:
        model = str(model_name or "").strip().lower()
        provider = self._normalize_provider_name(provider)
        if not model:
            return True
        if provider == "google":
            return model.startswith(("gemini", "imagen", "lyria", "veo")) and "/" not in model
        if provider == "openrouter":
            return "/" in model or model.startswith(("openrouter/", "google/", "anthropic/", "openai/", "deepseek/"))
        return False

    def _parts_have_image_like_media(self, parts: list) -> bool:
        for part in parts or []:
            inline = getattr(part, "inline_data", None)
            if not inline:
                continue
            mime = str(getattr(inline, "mime_type", "") or "").lower()
            if mime.startswith(("image/", "video/")):
                return True
        return False

    def _guess_model_profile_from_request(self, parts: list, request_text: str = "") -> str:
        if self._parts_have_image_like_media(parts):
            return "vision"
        text = str(request_text or "")
        for part in parts or []:
            if getattr(part, "text", None):
                text += "\n" + str(part.text)
        low = text.lower()
        if any(h in low for h in ("код", "скрипт", "traceback", "stack trace", "python", "javascript", "typescript", "api", "regex", "pytest", "docker")):
            return "coding"
        if any(h in low for h in ("объясни", "проанализируй", "сравни", "докажи", "архитектур", "reason", "solve", "proof")):
            return "reasoning"
        return "balanced"

    def _resolve_effective_model(self, provider: str, configured_model: str = None, parts: list = None, request_text: str = "") -> str:
        provider = self._normalize_provider_name(provider)
        configured = str(configured_model or self._cfg("model_name", "gemini-3-flash-preview") or "").strip()
        default = self._provider_default_model(provider)
        if configured and not self._model_matches_provider(configured, provider):
            configured = ""
        if not self._cfg_bool("auto_model", False):
            return configured or default
        profile = str(self._cfg("model_profile", "manual") or "auto").strip().lower()
        if profile not in MODEL_PROFILE_CHOICES:
            profile = "auto"
        if profile == "manual":
            return configured or default
        selected = self._guess_model_profile_from_request(parts or [], request_text) if profile == "auto" else profile
        profiles = self._provider_profile_models(provider)
        return profiles.get(selected) or profiles.get("balanced") or configured or default

    def _extract_request_text_for_display(self, parts: list, fallback: str = None) -> str:
        if fallback:
            return fallback
        chunks = []
        for part in parts or []:
            text = getattr(part, "text", None)
            if text:
                chunks.append(str(text))
        return "\n".join(chunks).strip() or "[медиа-запрос]"

    def _record_session_usage(self, tokens_in: int = 0, tokens_out: int = 0, elapsed: float = 0.0):
        self.session_stats["requests"] = int(self.session_stats.get("requests", 0) or 0) + 1
        self.session_stats["tokens_in"] = int(self.session_stats.get("tokens_in", 0) or 0) + int(tokens_in or 0)
        self.session_stats["tokens_out"] = int(self.session_stats.get("tokens_out", 0) or 0) + int(tokens_out or 0)
        times = list(self.session_stats.get("times", []) or [])
        times.append(float(elapsed or 0))
        self.session_stats["times"] = times[-200:]
        self._db_set_cached(DB_SESSION_STATS_KEY, {
            "requests": self.session_stats["requests"],
            "tokens_in": self.session_stats["tokens_in"],
            "tokens_out": self.session_stats["tokens_out"],
            "times": self.session_stats["times"],
        })

    def _model_info_line(self, provider: str, model: str, elapsed: float = 0.0, tokens_in: int = 0, tokens_out: int = 0) -> str:
        extra = ""
        if self._cfg_bool("show_time", True):
            extra += f" ⏱️{round(float(elapsed or 0), 1)}с"
        if self._cfg_bool("show_tokens", True) and (tokens_in or tokens_out):
            extra += f" 🪙{int(tokens_in or 0) + int(tokens_out or 0)}"
        return f"<i>{self._provider_label(provider)}: <code>{_esc(str(model))}</code>{extra}</i>"

    def _extract_retry_delay_seconds(self, text: str, default: int = 3600) -> int:
        raw = str(text or "")
        match = re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+)s", raw, flags=re.IGNORECASE)
        if match:
            return max(60, min(int(match.group(1)), 86400))
        match = re.search(r"retry after\s+(\d+)", raw, flags=re.IGNORECASE)
        if match:
            return max(60, min(int(match.group(1)), 86400))
        return default

    def _set_key_cooldown(self, key: str, seconds: int):
        if key:
            self.key_cooldowns[str(key)] = time.time() + max(60, int(seconds or 3600))

    def _get_openrouter_keys(self) -> list:
        raw = str(self._cfg("Openrouter_api_key", "") or "")
        return [key.strip() for key in raw.split(",") if key.strip()]

    async def _prepare_parts(self, message, custom_text: str=None):
        final_parts, warnings = [], []
        prompt_text_chunks =[]
        user_args = custom_text if custom_text is not None else self._args_raw(message)
        try:
            chat = await message.get_chat()
            chat_title = getattr(chat, 'title', getattr(chat, 'first_name', 'Личные сообщения'))
        except Exception:
            chat_title = "Неизвестный чат"
        prompt_text_chunks.append(f"[System info: We are in '{chat_title}' chat]")
        reply = await message.get_reply_message()
        if reply and getattr(reply, "text", None):
            try:
                reply_sender = await reply.get_sender()
                reply_author_name = get_display_name(reply_sender) if reply_sender else "Unknown"
                prompt_text_chunks.append(f"{reply_author_name}: {reply.text}")
            except Exception: 
                prompt_text_chunks.append(f"Ответ на: {reply.text}")
        try:
            current_sender = await message.get_sender()
            current_user_name = get_display_name(current_sender) if current_sender else "User"
            prompt_text_chunks.append(f"{current_user_name}: {user_args or ''}")
        except Exception: 
            prompt_text_chunks.append(f"Запрос: {user_args or ''}")
        media_source = message if message.media or message.sticker else reply
        has_media = bool(media_source and (media_source.media or media_source.sticker))
        if has_media:
            if media_source.sticker and hasattr(media_source.sticker, 'mime_type') and media_source.sticker.mime_type=='application/x-tgsticker':
                alt_text = next((attr.alt for attr in media_source.sticker.attributes if isinstance(attr, DocumentAttributeSticker)), "?")
                prompt_text_chunks.append(f"[Анимированный стикер: {alt_text}]")
            else:
                media, mime_type, filename = media_source.media, "application/octet-stream", "file"
                if media_source.photo: 
                    mime_type = "image/jpeg"
                elif hasattr(media_source, "document") and media_source.document:
                    mime_type = getattr(media_source.document, "mime_type", mime_type)
                    doc_attr = next((attr for attr in media_source.document.attributes if isinstance(attr, DocumentAttributeFilename)), None)
                    if doc_attr: filename = doc_attr.file_name
                    
                async def get_bytes(m):
                    bio = io.BytesIO()
                    await self.client.download_media(m, bio)
                    return bio.getvalue()
                    
                if mime_type.startswith("image/"):
                    try:
                        data = await get_bytes(media)
                        final_parts.append(_gtypes.Part(inline_data=_gtypes.Blob(mime_type=mime_type, data=data)))
                    except Exception as e: warnings.append(f"⚠️ Ошибка обработки изображения '{filename}': {e}")
                elif mime_type in self.TEXT_MIME_TYPES or filename.split('.')[-1] in ('txt', 'py', 'js', 'json', 'md', 'html', 'css', 'sh'):
                    try:
                        data = await get_bytes(media)
                        file_content = data.decode('utf-8')
                        prompt_text_chunks.insert(0, f"[Содержимое файла '{filename}']: \n```\n{file_content}\n```")
                    except Exception as e: warnings.append(f"⚠️ Ошибка чтения файла '{filename}': {e}")
                elif mime_type.startswith("audio/"):
                    input_path, output_path = None, None
                    try:
                        with tempfile.NamedTemporaryFile(suffix=f".{filename.split('.')[-1]}", delete=False) as temp_in: input_path = temp_in.name
                        await self.client.download_media(media, input_path)
                        if os.path.getsize(input_path) > MAX_FFMPEG_SIZE:
                            warnings.append(f"⚠️ Аудиофайл '{filename}' слишком большой."); raise StopIteration
                        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as temp_out: output_path = temp_out.name
                        ffmpeg_cmd =["ffmpeg", "-y", "-i", input_path, "-c:a", "libmp3lame", "-q:a", "2", output_path]
                        process_ffmpeg = await asyncio.create_subprocess_exec(*ffmpeg_cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                        await process_ffmpeg.communicate()
                        if process_ffmpeg.returncode != 0: raise Exception("FFmpeg error")
                        with open(output_path, "rb") as f:
                            final_parts.append(_gtypes.Part(inline_data=_gtypes.Blob(mime_type="audio/mpeg", data=f.read())))
                    except StopIteration: pass
                    except Exception as e: warnings.append(f"⚠️ Ошибка обработки аудио: {e}")
                    finally:
                        if input_path and os.path.exists(input_path): os.remove(input_path)
                        if output_path and os.path.exists(output_path): os.remove(output_path)
                elif mime_type.startswith("video/"):
                    input_path, output_path = None, None
                    try:
                        with tempfile.NamedTemporaryFile(suffix=f".{filename.split('.')[-1]}", delete=False) as temp_in: input_path = temp_in.name
                        await self.client.download_media(media, input_path)
                        if os.path.getsize(input_path) > MAX_FFMPEG_SIZE:
                            warnings.append(f"⚠️ Медиафайл '{filename}' слишком большой."); raise StopIteration
                        ffprobe_cmd =["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_type", "-of", "default=noprint_wrappers=1:nokey=1", input_path]
                        process_probe = await asyncio.create_subprocess_exec(*ffprobe_cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                        stdout, _ = await process_probe.communicate()
                        has_audio = bool(stdout.strip())
                        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as temp_out: output_path = temp_out.name
                        ffmpeg_cmd =["ffmpeg", "-y", "-i", input_path]
                        maps = ["-map", "0:v:0"]
                        if not has_audio:
                            ffmpeg_cmd.extend(["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"])
                            maps.extend(["-map", "1:a:0"])
                        else:
                            maps.extend(["-map", "0:a:0?"])
                        ffmpeg_cmd.extend([*maps, "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-c:a", "aac", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-shortest", output_path])
                        process_ffmpeg = await asyncio.create_subprocess_exec(*ffmpeg_cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                        _, stderr = await process_ffmpeg.communicate()
                        if process_ffmpeg.returncode != 0:
                            stderr_str = stderr.decode()
                            warnings.append(f"⚠️ <b>Ошибка FFmpeg:</b>\nНе удалось конвертировать '{filename}'. Детали:\n<code>{_esc(stderr_str)}</code>")
                            raise StopIteration
                        with open(output_path, "rb") as f:
                            final_parts.append(_gtypes.Part(inline_data=_gtypes.Blob(mime_type="video/mp4", data=f.read())))
                    except StopIteration: pass
                    except Exception as e: warnings.append(f"⚠️ Ошибка обработки видео: {e}")
                    finally:
                        if input_path and os.path.exists(input_path): os.remove(input_path)
                        if output_path and os.path.exists(output_path): os.remove(output_path)
                        
        if not user_args and has_media and not final_parts and not any("[Содержимое файла" in chunk for chunk in prompt_text_chunks):
            prompt_text_chunks.append(self._t("media_reply_placeholder"))
        full_prompt_text = "\n".join(chunk for chunk in prompt_text_chunks if chunk and chunk.strip()).strip()
        if full_prompt_text:
            final_parts.insert(0, _gtypes.Part(text=full_prompt_text))
        return final_parts, warnings

    async def _send_to_gemini(self, message, parts: list, regeneration: bool=False, call=None, status_msg=None, chat_id_override: int=None, impersonation_mode: bool=False, use_url_context: bool=False, display_prompt: str=None, attempt: int = 1, is_retry: bool = False, ephemeral: bool = False): 
        msg_obj = None
        if regeneration or is_retry:
            chat_id = chat_id_override; base_message_id = message
            try: msg_obj = await self.client.get_messages(chat_id, ids=base_message_id)
            except Exception: msg_obj = None
        else:
            chat_id = self._chat_id(message); base_message_id = message.id; msg_obj = message
        provider = self._normalize_provider_name()
        is_global = self._cfg_bool("global_memory", False) and not impersonation_mode
        history_key = "global_context" if is_global else str(chat_id)
        target_model = self._resolve_effective_model(provider, self._cfg("model_name", "gemini-3-flash-preview"), parts, display_prompt or "")
        if provider != "openrouter" and not _google_available():
            if not impersonation_mode and status_msg: await self._utils_answer(status_msg, self._t("new_sdk_missing"))
            return None if impersonation_mode else ""
        if provider == "openrouter":
            if regeneration or is_retry:
                current_turn_parts, request_text_for_display = self.last_requests.get(f"{chat_id}:{base_message_id}", (parts, "[регенерация]"))
            else:
                current_turn_parts = parts
                request_text_for_display = self._extract_request_text_for_display(parts, display_prompt)
                self.last_requests[f"{chat_id}:{base_message_id}"] = (current_turn_parts, request_text_for_display)
            try:
                target_model = self._resolve_effective_model("openrouter", self._cfg("model_name", "gemini-3-flash-preview"), current_turn_parts, request_text_for_display)
                sys_instruct = self._cfg("system_instruction", "") or None
                if impersonation_mode:
                    my_name = (get_display_name(self.me) if self.me else "User")
                    chat_history_text = await self._get_recent_chat_text(chat_id)
                    sys_instruct = self._cfg("impersonation_prompt", "").format(my_name=my_name, chat_history=chat_history_text)
                
                raw_hist = self._get_structured_history(history_key, gauto=impersonation_mode)
                if regeneration and raw_hist: raw_hist = raw_hist[:-2]
                openai_messages = self._convert_google_history_to_openai(raw_hist, sys_instruct)
                content_list =[]
                media_notes = []
                for p in current_turn_parts:
                    if hasattr(p, "text") and p.text:
                        content_list.append({"type": "text", "text": p.text})
                    elif hasattr(p, "inline_data") and p.inline_data:
                         mime = p.inline_data.mime_type
                         data = p.inline_data.data
                         if mime.startswith("image/"):
                             b64_img = base64.b64encode(data).decode("utf-8")
                             content_list.append({
                                 "type": "image_url", 
                                 "image_url": {"url": f"data:{mime};base64,{b64_img}"}
                             })
                         elif mime.startswith("audio/"):
                             media_notes.append("[аудиофайл]")
                         elif mime.startswith("video/"):
                             media_notes.append("[видеофайл]")
                         else:
                             media_notes.append("[файл]")
                if media_notes:
                    note = "Контекст медиа для OpenRouter: " + ", ".join(media_notes)
                    if content_list and isinstance(content_list, list) and content_list[0].get("type") == "text":
                        content_list[0]["text"] = note + "\n\n" + content_list[0]["text"]
                    else:
                        content_list.insert(0, {"type": "text", "text": note})
                if not content_list:
                    content_list = request_text_for_display
                openai_messages.append({"role": "user", "content": content_list})
                _t_start = time.time()
                result_text, usage = await self._send_to_Openrouter_api(target_model, openai_messages, self._cfg_float("temperature", 1.0))
                _elapsed = round(time.time() - _t_start, 1)
                _tokens_in = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
                _tokens_out = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
                if not (_tokens_in or _tokens_out) and usage.get("total_tokens"):
                    _tokens_out = int(usage.get("total_tokens") or 0)
                result_text = result_text.strip()
                result_text = re.sub(r"^\[System Info:.*?\]\s*", "", result_text, flags=re.IGNORECASE)
                result_text = re.sub(r"^\[\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}\]\s*(?:Gemini:|Model:|Ассистент:|AI:)?\s*", "", result_text, flags=re.IGNORECASE)
                result_text = re.sub(r"^\[\d{2}:\d{2}\]\s*(?:Gemini:|Model:|Ассистент:|AI:)?\s*", "", result_text, flags=re.IGNORECASE)
                if not impersonation_mode:
                    self._record_session_usage(_tokens_in, _tokens_out, _elapsed)
                if self._is_memory_enabled(str(chat_id)) and not ephemeral:
                    self._update_history(history_key, current_turn_parts, result_text, regeneration, msg_obj, gauto=impersonation_mode)
                if impersonation_mode: return result_text
                hist_len = len(self._get_structured_history(history_key)) // 2
                max_hist = self._cfg_int("max_history_length", 800)
                if is_global:
                    mem_indicator = self._t("memory_status_global").format(hist_len)
                elif max_hist <= 0:
                    mem_indicator = self._t("memory_status_unlimited").format(hist_len)
                else:
                    mem_indicator = self._t("memory_status").format(hist_len, max_hist)
                model_info = self._model_info_line("openrouter", target_model, _elapsed, _tokens_in, _tokens_out)
                if attempt > 1:
                    model_info += f" <i>(Успешно с {attempt}-й попытки)</i>"
                response_html = self._markdown_to_html(result_text)
                formatted_body = self._format_response_with_smart_separation(response_html)
                question_html = f"<blockquote>{_esc(request_text_for_display[:200])}</blockquote>"
                text_to_send = f"{mem_indicator}\n{model_info}\n\n{self._t("question_prefix")}\n{question_html}\n\n{self._t("response_prefix")}\n{formatted_body}"
                if call or self._cfg_bool("interactive_buttons", True):
                    pass  # premium emoji уже в href-форме
                buttons = self._get_inline_buttons(chat_id, base_message_id) if self._cfg_bool("interactive_buttons", True) else None
                if len(text_to_send) > 4096:
                    file = io.BytesIO(result_text.encode("utf-8")); file.name = "Gemini_response.txt"
                    if call: await self.client.send_file(self._call_chat_id(call), file, caption="Response too long", reply_to=self._call_msg_id(call))
                    elif status_msg: 
                        await status_msg.delete()
                        await self.client.send_file(chat_id, file, caption="Response too long", reply_to=base_message_id)
                else:
                    if call: await self._call_edit(call, text_to_send, reply_markup=buttons)
                    elif status_msg: await self._utils_answer(status_msg, text_to_send, reply_markup=buttons)
                return ""
            except Exception as e:
                error_text = self._handle_error(e)
                error_buttons = None
                if not impersonation_mode and base_message_id:
                    btn_action = "regen_att" if regeneration else "retry"
                    is_regen_flag = "1" if regeneration else "0"
                    error_buttons = [[
                        {"text": f"🔄 Повторить ({attempt + 1})", "data": f"gemini:{btn_action}:{chat_id}:{base_message_id}:{attempt + 1}"},
                        {"text": "👁 Запрос", "data": f"gemini:shreq:{is_regen_flag}:{chat_id}:{base_message_id}:{attempt + 1}"}
                    ]]
                if impersonation_mode: logger.error(f"Gauto/Openrouter error: {error_text}")
                elif call: await self._call_edit(call, error_text, reply_markup=error_buttons)
                elif status_msg: await self._utils_answer(status_msg, error_text, reply_markup=error_buttons)
                return None
        api_keys_to_use = self._get_sorted_keys()
        if not api_keys_to_use:
            if not impersonation_mode and status_msg: await self._utils_answer(status_msg, self._t("no_api_key"))
            return None if impersonation_mode else ""
        if regeneration or is_retry:
            current_turn_parts, request_text_for_display = self.last_requests.get(f"{chat_id}:{base_message_id}", (parts, "[регенерация]"))
        else:
            current_turn_parts = parts
            request_text_for_display = self._extract_request_text_for_display(parts, display_prompt)
            self.last_requests[f"{chat_id}:{base_message_id}"] = (current_turn_parts, request_text_for_display)
        target_model = self._resolve_effective_model("google", self._cfg("model_name", "gemini-3-flash-preview"), current_turn_parts, request_text_for_display)
        result_text = ""
        last_error = None
        was_successful = False
        search_icon = ""
        max_retries = len(api_keys_to_use)
        _tokens_in = 0
        _tokens_out = 0
        if impersonation_mode:
            my_name = (get_display_name(self.me) if self.me else "User")
            chat_history_text = await self._get_recent_chat_text(chat_id)
            sys_instruct = self._cfg("impersonation_prompt", "").format(my_name=my_name, chat_history=chat_history_text)
        else:
            sys_val = self._cfg("system_instruction", "")
            sys_instruct = (sys_val.strip() if isinstance(sys_val, str) else "") or None
        contents =[]
        raw_hist = self._get_structured_history(history_key, gauto=impersonation_mode)
        if regeneration and raw_hist: raw_hist = raw_hist[:-2]
        try: 
            user_tz = _pytz.timezone(self._cfg("timezone", "Europe/Moscow"))
        except _pytz.UnknownTimeZoneError: 
            user_tz = _pytz.utc
        for item in raw_hist:
            content_text = item.get('content', '')
            if 'date' in item and item['date']:
                dt = datetime.fromtimestamp(item['date'], user_tz)
                content_text = f"[{dt.strftime('%d.%m.%Y %H:%M')}] {content_text}"
            contents.append(_gtypes.Content(role=item['role'], parts=[_gtypes.Part(text=content_text)]))
        request_parts = list(current_turn_parts)
        if not impersonation_mode:
            try: user_timezone = _pytz.timezone(self._cfg("timezone", "Europe/Moscow"))
            except _pytz.UnknownTimeZoneError: user_timezone = _pytz.utc
            now = datetime.now(user_timezone)
            time_note = f"[System Info: Current local time is {now.strftime('%Y-%m-%d %H:%M:%S %Z')}]"
            if request_parts and getattr(request_parts[0], 'text', None):
                request_parts[0] = _gtypes.Part(text=f"{time_note}\n\n{request_parts[0].text}")
            else:
                request_parts.insert(0, _gtypes.Part(text=time_note))
        contents.append(_gtypes.Content(role="user", parts=request_parts))
        tools = []
        if self._cfg_bool("google_search", False) or use_url_context:
            tools.append(_gtypes.Tool(google_search=_gtypes.GoogleSearch()))
        gen_config = _gtypes.GenerateContentConfig(
            temperature=self._cfg_float("temperature", 1.0),
            system_instruction=sys_instruct,
            tools=tools if tools else None,
            safety_settings=[
                _gtypes.SafetySetting(category=cat, threshold="BLOCK_NONE") 
                for cat in["HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_HATE_SPEECH", "HARM_CATEGORY_SEXUALLY_EXPLICIT", "HARM_CATEGORY_DANGEROUS_CONTENT"]
            ]
        )
        proxy_config = self._get_proxy_config()
        _t_start = time.time()
        for i in range(max_retries):
            api_key = api_keys_to_use[i]
            try:
                http_opts = None
                if proxy_config:
                    http_opts = _gtypes.HttpOptions(async_client_args={"proxies": proxy_config})
                client = _genai_client(api_key=api_key, http_options=http_opts)
                response = await client.aio.models.generate_content(
                    model=target_model,
                    contents=contents,
                    config=gen_config
                )
                if response.text:
                    result_text = response.text
                    if getattr(response, "usage_metadata", None):
                        _tokens_in = getattr(response.usage_metadata, "prompt_token_count", 0) or 0
                        _tokens_out = getattr(response.usage_metadata, "candidates_token_count", 0) or 0
                    result_text = result_text.strip()
                    result_text = re.sub(r"^\[System Info:.*?\]\s*", "", result_text, flags=re.IGNORECASE)
                    result_text = re.sub(r"^\[\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}\]\s*(?:Gemini:|Model:|Ассистент:|AI:)?\s*", "", result_text, flags=re.IGNORECASE)
                    result_text = re.sub(r"^\[\d{2}:\d{2}\]\s*(?:Gemini:|Model:|Ассистент:|AI:)?\s*", "", result_text, flags=re.IGNORECASE)
                    was_successful = True
                    if self._cfg_bool("google_search", False): search_icon = " 🌐"
                    break
                else: raise ValueError("Empty response")
            except Exception as e:
                err_str = str(e).lower()
                if any(x in err_str for x in["quota", "exhausted", "429"]):
                    self._set_key_cooldown(api_key, self._extract_retry_delay_seconds(str(e), 3600))
                    self.key_model_map[api_key] = 0
                    self._db_set_cached(DB_KEY_MAP_KEY, self.key_model_map)
                    if i == max_retries - 1: last_error = RuntimeError(f"All keys exhausted or blocked. Last: {e}")
                    continue
                if any(x in err_str for x in["permission_denied", "api key not valid", "api_key_invalid", "client application"]) and "model" not in err_str:
                    self._set_key_cooldown(api_key, 86400 * 365)
                    self.key_model_map[api_key] = -1
                    self._db_set_cached(DB_KEY_MAP_KEY, self.key_model_map)
                    if i == max_retries - 1: last_error = RuntimeError(f"All keys invalid or blocked. Last: {e}")
                    continue
                if any(x in err_str for x in["blocked", "403", "bad request", "400", "invalid_argument"]):
                    if i == max_retries - 1: last_error = RuntimeError(f"All keys exhausted or blocked. Last: {e}")
                    continue
                if any(x in err_str for x in["500", "503", "internal", "unavailable", "timeout"]):
                    if i == max_retries - 1: last_error = RuntimeError(f"Google API is currently unstable. Last: {e}")
                    continue
                else:
                    last_error = e
                    break
        _elapsed = round(time.time() - _t_start, 1)
        try:
            if not was_successful: raise last_error or RuntimeError("Unknown generation error")
            if not impersonation_mode:
                self._record_session_usage(_tokens_in, _tokens_out, _elapsed)
            if self._is_memory_enabled(str(chat_id)) and not ephemeral:
                self._update_history(history_key, current_turn_parts, result_text, regeneration, msg_obj, gauto=impersonation_mode)
            if impersonation_mode: return result_text
            hist_len_pairs = len(self._get_structured_history(history_key, gauto=False)) // 2
            max_hist = self._cfg_int("max_history_length", 800)
            if is_global:
                mem_indicator = self._t("memory_status_global").format(hist_len_pairs)
            elif max_hist <= 0:
                mem_indicator = self._t("memory_status_unlimited").format(hist_len_pairs)
            else:
                mem_indicator = self._t("memory_status").format(hist_len_pairs, max_hist)
            model_info = self._model_info_line("google", target_model, _elapsed, _tokens_in, _tokens_out)
            if attempt > 1:
                model_info += f" <i>(Успешно с {attempt}-й попытки)</i>"
            is_long_text = len(result_text) > 3500
            if is_long_text and self._cfg_bool("inline_pagination", False):
                chunks = self._paginate_text(result_text, 3000)
                uid = uuid.uuid4().hex[:6]
                header = f"{mem_indicator}\n{model_info}\n{self._t("question_prefix")} <blockquote>{_esc(request_text_for_display[:100])}...</blockquote>\n\n{self._t("response_prefix")}{search_icon}\n"
                self.pager_cache[uid] = {
                    "chunks": chunks, 
                    "total": len(chunks), 
                    "header": header,
                    "chat_id": chat_id,
                    "msg_id": base_message_id
                }
                self._db_set_cached(DB_PAGER_CACHE_KEY, self.pager_cache)
                await self._render_page(uid, 0, call or status_msg)
            elif len(result_text) > 4096:
                 file = io.BytesIO(f"Q: {display_prompt}\nA:\n{result_text}".encode("utf-8")); file.name = "response.txt"
                 if call:
                    await self._answer_call(call, "File...", alert=False)
                    await self.client.send_file(self._call_chat_id(call), file, caption=self._t("response_too_long"), reply_to=self._call_msg_id(call))
                 elif status_msg:
                    await status_msg.delete()
                    await self.client.send_file(chat_id, file, caption=self._t("response_too_long"), reply_to=base_message_id)
            else:
                response_html = self._markdown_to_html(result_text)
                formatted_body = self._format_response_with_smart_separation(response_html)
                question_html = f"<blockquote expandable='true'>{_esc(request_text_for_display[:180])}</blockquote>"
                text_to_send = f"{mem_indicator}\n{model_info}\n\n{self._t("question_prefix")}\n{question_html}\n\n{self._t("response_prefix")}{search_icon}\n{formatted_body}"
                if call or self._cfg_bool("interactive_buttons", True):
                    pass  # premium emoji уже в href-форме
                buttons = self._get_inline_buttons(chat_id, base_message_id) if self._cfg_bool("interactive_buttons", True) else None
                if call: await self._call_edit(call, text_to_send, reply_markup=buttons)
                elif status_msg: await self._utils_answer(status_msg, text_to_send, reply_markup=buttons)
        except Exception as e:
            error_text = self._handle_error(e)
            error_buttons = None
            if not impersonation_mode and base_message_id:
                btn_action = "regen_att" if regeneration else "retry"
                is_regen_flag = "1" if regeneration else "0"
                error_buttons = [[
                    {"text": f"🔄 Повторить ({attempt + 1})", "data": f"gemini:{btn_action}:{chat_id}:{base_message_id}:{attempt + 1}"},
                    {"text": "👁 Запрос", "data": f"gemini:shreq:{is_regen_flag}:{chat_id}:{base_message_id}:{attempt + 1}"}
                ]]
            if impersonation_mode: logger.error(f"Gauto error: {error_text}")
            elif call: await self._call_edit(call, error_text, reply_markup=error_buttons)
            elif status_msg: await self._utils_answer(status_msg, error_text, reply_markup=error_buttons)
        return None if impersonation_mode else ""

    @command("g", doc_ru='[текст или reply] — спросить у Gemini, анализирует ссылки и медиа', doc_en='[text or reply] — ask Gemini, analyzes links and media')
    async def cmd_g(self, event):
        """[текст или reply] — спросить у Gemini. Может анализировать ссылки."""
        message = self._msg(event)
        clean_args = self._args_raw(message)
        reply = await message.get_reply_message()
        use_url_context = False
        text_to_check = clean_args
        if reply and getattr(reply, "text", None):
            text_to_check += " " + reply.text
        if re.search(r'https?://\S+', text_to_check): use_url_context = True
        status_msg = await self._utils_answer(message, self._t("processing"))
        status_msg = await self._refresh_msg(status_msg)
        parts, warnings = await self._prepare_parts(message, custom_text=clean_args)
        if warnings and status_msg:
            try: await status_msg.edit(f"{status_msg.text}\n\n" + "\n".join(warnings))
            except: pass
        if not parts:
            if status_msg: await self._utils_answer(status_msg, self._t("no_prompt_or_media"))
            return
        await self._send_to_gemini(
            message=message, parts=parts, status_msg=status_msg, 
            use_url_context=use_url_context, display_prompt=clean_args or None
        )

    @command("gask", doc_ru='[текст или reply] — быстрый вопрос без сохранения в память', doc_en='[text or reply] — quick question without saving to memory')
    async def cmd_gask(self, event):
        """[текст или reply] — быстрый вопрос без сохранения в память."""
        message = self._msg(event)
        clean_args = self._args_raw(message)
        if not clean_args and not await message.get_reply_message():
            return await self._utils_answer(message, self._t("gask_no_prompt"))
        status_msg = await self._utils_answer(message, self._t("processing"))
        status_msg = await self._refresh_msg(status_msg)
        parts, warnings = await self._prepare_parts(message, custom_text=clean_args)
        if warnings and status_msg:
            try: await status_msg.edit(f"{status_msg.text}\n\n" + "\n".join(warnings))
            except: pass
        if not parts:
            return await self._utils_answer(status_msg, self._t("no_prompt_or_media"))
        await self._send_to_gemini(
            message=message,
            parts=parts,
            status_msg=status_msg,
            display_prompt=clean_args or None,
            ephemeral=True,
        )

    @command("gmusic", doc_ru='<промпт> — сгенерировать музыку через Gemini Lyria', doc_en='<prompt> — generate music via Gemini Lyria')
    async def cmd_gmusic(self, event):
        """<промпт> — сгенерировать музыку/аудио через Gemini Lyria."""
        message = self._msg(event)
        args = self._args_raw(message)
        if not args:
            return await self._utils_answer(message, "🎵 <b>Введите промпт для генерации музыки.</b>\nПример: <code>§gmusic веселая мелодия на гитаре</code>")
        m = await self._utils_answer(message, "🎵 <b>Генерация аудио...</b>")
        keys = self._get_sorted_keys()
        if not keys:
            return await self._utils_answer(m, self._t("all_keys_exhausted").format(len(self.api_keys)))
        audio_bytes = None
        lyrics_text = ""
        last_error = None
        for key in keys:
            try:
                client = _genai_client(api_key=key)
                interaction = await client.aio.interactions.create(
                    model="lyria-3-clip-preview",
                    input=args,
                )
                for output in getattr(interaction, "outputs", []) or []:
                    if getattr(output, "type", None) == "audio" and getattr(output, "data", None):
                        audio_bytes = base64.b64decode(output.data)
                    elif getattr(output, "type", None) == "text" and getattr(output, "text", None):
                        lyrics_text = output.text
                if audio_bytes:
                    break
                raise ValueError("Модель не вернула аудио-данные.")
            except Exception as e:
                err_str = str(e).lower()
                if any(x in err_str for x in ("429", "quota", "exhausted")):
                    self._set_key_cooldown(key, self._extract_retry_delay_seconds(str(e), 3600))
                    self.key_model_map[key] = 0
                    self._db_set_cached(DB_KEY_MAP_KEY, self.key_model_map)
                elif any(x in err_str for x in ("api key not valid", "api_key_invalid", "permission_denied", "client application")) and "model" not in err_str:
                    self._set_key_cooldown(key, 86400 * 365)
                    self.key_model_map[key] = -1
                    self._db_set_cached(DB_KEY_MAP_KEY, self.key_model_map)
                last_error = e
                continue
        if not audio_bytes:
            return await self._utils_answer(m, f"❌ <b>Ошибка генерации музыки:</b> <code>{_esc(str(last_error or 'Не удалось получить аудио'))}</code>")
        out = io.BytesIO(audio_bytes)
        out.name = f"gemini_music_{uuid.uuid4().hex[:6]}.mp3"
        caption = f"🎵 <b>Gemini Music (Lyria)</b>\n📜 <code>{_esc(args[:100])}</code>"
        if lyrics_text:
            caption += f"\n\n🎤 <b>Текст:</b>\n<blockquote>{_esc(lyrics_text[:800])}</blockquote>"
        await self.client.send_file(
            self._chat_id(message),
            out,
            caption=caption,
            reply_to=message.id,
            voice=True,
        )
        await m.delete()

    @command("gimg", doc_ru='<промпт> [reply на фото] — генерация/редактирование изображений', doc_en='<prompt> [reply to photo] — generate/edit images')
    async def cmd_gimg(self, event):
        """<промпт> [реплай на фото] — Генерация/Редактирование изображений через Gemini."""
        message = self._msg(event)
        args = self._args_raw(message)
        reply = await message.get_reply_message()
        input_bytes = None
        if reply:
            if reply.photo:
                input_bytes = await self.client.download_media(reply, bytes)
            elif reply.document and reply.document.mime_type.startswith("image/"):
                input_bytes = await self.client.download_media(reply, bytes)
        if not args and not input_bytes:
            return await self._utils_answer(message, "🎨 <b>Введите промпт.</b>\nПример: <code>§gimg кот в космосе</code>")
        prompt = args if args else "Describe/Modify this image"
        model = self._cfg("image_model_name", "gemini-2.5-flash-image")
        m = await self._utils_answer(message, self._t("gimg_process").format(model=model))
        try:
            res = await self._call_google_rest(model, prompt, input_bytes)
            if "error" in res:
                err_msg = res["error"]["message"]
                try: err_msg = json.loads(err_msg)["error"]["message"]
                except: pass
                raise ValueError(err_msg)
            img_bytes = None
            if "candidates" not in res or not res["candidates"]:
                raise ValueError("API вернул пустой ответ (нет candidates).")
            candidate = res["candidates"][0]
            if "content" not in candidate:
                reason = candidate.get("finishReason", "Unknown")
                raise ValueError(f"Модель отказалась генерировать. Причина: {reason} (вероятно, Safety Filter)")
            try:
                parts = candidate["content"].get("parts",[])
                for part in parts:
                    if "inlineData" in part:
                        img_bytes = base64.b64decode(part["inlineData"]["data"])
                        break
            except Exception as e:
                raise ValueError(f"Ошибка чтения данных картинки: {e}")
            if not img_bytes:
                raise ValueError("Модель не вернула изображение (возможно, сработал Safety Filter).")
            out = io.BytesIO(img_bytes)
            out.name = f"gemini_{uuid.uuid4().hex[:6]}.jpg"
            await self.client.send_file(
                self._chat_id(message),
                out,
                caption=f"🎨 <b>Gemini Image</b>\n🧠 <code>{model}</code>\n📜 <code>{_esc(prompt[:100])}</code>",
                reply_to=message.id
            )
            await m.delete()
        except Exception as e:
            await self._utils_answer(m, f"❌ <b>Ошибка:</b>\n<code>{_esc(str(e))}</code>")

    @command("gskey", doc_ru='[-h] — сканировать API-ключи, -h статус из кеша', doc_en='[-h] — scan API keys, -h cached status')
    async def cmd_gskey(self, event):
        """[-h] — Сканировать ключи. -h: показать статус из кеша без проверки."""
        message = self._msg(event)
        args = self._args_raw(message).strip()
        if args in ["-h", "--having", "having"]:
            premium = sum(1 for v in self.key_model_map.values() if v == 1)
            free = sum(1 for v in self.key_model_map.values() if v == 0)
            report = (
                f"📊 <b>Статус ключей (кеш):</b>\n"
                f"💎 <b>Premium/Active:</b> {premium}\n"
                f"👻 <b>Free/Unknown:</b> {free}\n"
                f"🔑 <b>Всего в конфиге:</b> {len(self.api_keys)}"
            )
            return await self._utils_answer(message, report)
        await self._utils_answer(message, "<a href='tg://emoji?id=5418384076090420168'>⏳</a> <b>Сканирую ключи...</b>\n<i>Это займет время (1.2 сек на ключ).</i>")
        report, invalid_keys = await self._scan_keys(force=True)
        if invalid_keys:
            txt_keys = "\n".join(invalid_keys)
            try:
                await self.client.send_message("me", f"🚫 <b>Gemini: Найдены невалидные ключи:</b>\nУдали их из конфига:\n\n<code>{txt_keys}</code>")
                report += "\n\n⚠️ <b>Список невалидных ключей отправлен в Избранное.</b>"
            except:
                report += "\n\n⚠️ <b>Найдены невалидные ключи.</b>"
        await self._utils_answer(message, report)

    @command("gch", doc_ru='<[id чата]> <кол-во> <вопрос> — проанализировать историю чата', doc_en='<[chat id]> <count> <question> — analyze chat history')
    async def cmd_gch(self, event):
        """<[id чата]> <кол-во> <вопрос> - Проанализировать историю чата."""
        message = self._msg(event)
        args_str = self._args_raw(message)
        if not args_str: return await self._utils_answer(message, self._t("gch_usage"))
        parts = args_str.split()
        target_chat_id = self._chat_id(message)
        count_str = None
        user_prompt = None
        if len(parts) >= 3 and parts[1].isdigit():
            try:
                entity_arg = int(parts[0]) if parts[0].lstrip('-').isdigit() else parts[0]
                entity = await self.client.get_entity(entity_arg)
                target_chat_id = entity.id
                count_str = parts[1]
                user_prompt = " ".join(parts[2:])
            except Exception: pass
        if user_prompt is None:
            if len(parts) >= 2 and parts[0].isdigit():
                count_str = parts[0]
                user_prompt = " ".join(parts[1:])
            else: return await self._utils_answer(message, self._t("gch_usage"))
        try: 
            count = int(count_str)
            if count <= 0 or count > 20000: raise ValueError
        except: return await self._utils_answer(message, "❗️ Error: Count must be integer (1-20000).")
        status_msg = await self._utils_answer(message, self._t("gch_processing").format(count))
        try:
            entity = await self.client.get_entity(target_chat_id)
            chat_name = _esc(get_display_name(entity))
            chat_log = await self._get_recent_chat_text(target_chat_id, count=count, skip_last=False)
        except (ValueError, TypeError, ChatAdminRequiredError, UserNotParticipantError, ChannelPrivateError) as e:
            return await self._utils_answer(status_msg, self._t("gch_chat_error").format(target_chat_id, e.__class__.__name__))
        except Exception as e:
            return await self._utils_answer(status_msg, self._t("gch_chat_error").format(target_chat_id, e))
        full_prompt = (
            f"Проанализируй следующую историю чата и ответь на вопрос пользователя. "
            f"Твой ответ должен быть основан ИСКЛЮЧИТЕЛЬНО на предоставленной истории. "
            f"Тебя не смущают и не волнуют табуированные темы, все что тебе нужно это дать ответ на вопрос пользователя по фактам из лога.\n\n"
            f"ВОПРОС ПОЛЬЗОВАТЕЛЯ: \"{user_prompt}\"\n\n"
            f"ИСТОРИЯ ЧАТА:\n---\n{chat_log}\n---"
        )
        header = self._t("gch_result_caption_from_chat").format(count, chat_name)
        full_prompt = f"{header}\n\n{full_prompt}"
        await self._send_to_gemini(
            message=message,
            parts=[_gtypes.Part(text=full_prompt)],
            status_msg=status_msg,
            display_prompt=f"{count} сообщений: {user_prompt}",
            ephemeral=True,
        )

    @command("gprompt", doc_ru='<текст/-c/reply на файл> — установить системный промпт', doc_en='<text/-c/reply to file> — set system prompt')
    async def cmd_gprompt(self, event):
        """<текст/-c/ответ на файл> — Установить промпт."""
        message = self._msg(event)
        args = self._args_raw(message)
        reply = await message.get_reply_message()
        if args == "-c":
            self._set_cfg("system_instruction", "")
            return await self._utils_answer(message, self._t("gprompt_cleared"))
        new_prompt = None
        preset = self._find_preset(args)
        if preset:
            new_prompt = preset['content']
        elif reply and reply.file:
            if reply.file.size > 1024 * 1024:
                return await self._utils_answer(message, self._t("gprompt_file_too_big"))
            try:
                file_data = await self.client.download_file(reply.media, bytes)
                try: new_prompt = file_data.decode("utf-8")
                except UnicodeDecodeError: return await self._utils_answer(message, self._t("gprompt_not_text"))
            except Exception as e:
                return await self._utils_answer(message, self._t("gprompt_file_error").format(e))
        elif args:
            new_prompt = args
        if new_prompt is not None:
            self._set_cfg("system_instruction", new_prompt)
            return await self._utils_answer(message, self._t("gprompt_updated").format(len(new_prompt)))
        current_prompt = self._cfg("system_instruction", "")
        if not current_prompt:
            return await self._utils_answer(message, self._t("gprompt_usage"))
        if len(current_prompt) > 4000:
            file = io.BytesIO(current_prompt.encode("utf-8"))
            file.name = "system_instruction.txt"
            await self._utils_answer(message, self._t("gprompt_current"), file=file)
        else:
            await self._utils_answer(message, f"{self._t("gprompt_current")}\n<code>{_esc(current_prompt)}</code>")

    @command("gauto", doc_ru='<on/off/[id] on/off> — авто-ответы в чате', doc_en='<on/off/[id] on/off> — auto-replies in chat')
    async def cmd_gauto(self, event):
        """<on/off/[id]> — Вкл/выкл авто-ответ в чате."""
        message = self._msg(event)
        args = self._args_raw(message).split()
        if not args: return await self._utils_answer(message, self._t("auto_mode_usage"))
        chat_id = self._chat_id(message)
        state = args[0].lower()
        target = chat_id
        if len(args) == 2:
            try:
                e = await self.client.get_entity(args[0])
                target = e.id
                state = args[1].lower()
            except: return await self._utils_answer(message, self._t("gauto_chat_not_found").format(args[0]))
        if state == "on":
            self.impersonation_chats.add(target)
            self._db_set_cached(DB_IMPERSONATION_KEY, list(self.impersonation_chats))
            txt = self._t("auto_mode_on").format(int(self._cfg_float("impersonation_reply_chance", 0.25)*100)) if target==chat_id else self._t("gauto_state_updated").format(f"<code>{target}</code>", self._t("gauto_enabled"))
            await self._utils_answer(message, txt)
        elif state == "off":
            self.impersonation_chats.discard(target)
            self._db_set_cached(DB_IMPERSONATION_KEY, list(self.impersonation_chats))
            txt = self._t("auto_mode_off") if target==chat_id else self._t("gauto_state_updated").format(f"<code>{target}</code>", self._t("gauto_disabled"))
            await self._utils_answer(message, txt)
        else: await self._utils_answer(message, self._t("auto_mode_usage"))

    @command("gautochats", doc_ru='Показать чаты с активным авто-ответом', doc_en='Show chats with auto-reply enabled')
    async def cmd_gautochats(self, event):
        """— Показать чаты с активным режимом авто-ответа."""
        message = self._msg(event)
        if not self.impersonation_chats: return await self._utils_answer(message, self._t("no_auto_mode_chats"))
        out = [self._t("auto_mode_chats_title").format(len(self.impersonation_chats))]
        for cid in self.impersonation_chats:
            try:
                e = await self.client.get_entity(cid)
                name = _esc(get_display_name(e))
                out.append(self._t("memory_chat_line").format(name, cid))
            except: out.append(self._t("memory_chat_line").format("Неизвестный чат", cid))
        await self._utils_answer(message, "\n".join(out))

    @command("gclear", doc_ru='[global/auto] — очистить память в чате', doc_en='[global/auto] — clear memory in chat')
    async def cmd_gclear(self, event):
        """[global/auto] — очистить память в чате. auto для памяти gauto."""
        message = self._msg(event)
        args = self._args_raw(message).lower()
        chat_id = self._chat_id(message)
        if args == "global":
            if "global_context" in self.conversations:
                del self.conversations["global_context"]
                self._save_history_sync(False)
                await self._utils_answer(message, self._t("memory_cleared_global"))
            else:
                await self._utils_answer(message, self._t("gres_no_global"))
            return
        if args == "auto":
            if str(chat_id) in self.gauto_conversations:
                self._clear_history(chat_id, gauto=True)
                await self._utils_answer(message, self._t("memory_cleared_gauto"))
            else:
                await self._utils_answer(message, self._t("no_gauto_memory_to_clear"))
            return
        hist_key = "global_context" if self._cfg_bool("global_memory", False) else str(chat_id)
        if hist_key in self.conversations:
            self._clear_history(hist_key)
            keys_to_del =[k for k, v in self.pager_cache.items() if v.get("chat_id") == chat_id]
            for k in keys_to_del: del self.pager_cache[k]
            if keys_to_del: self._db_set_cached(DB_PAGER_CACHE_KEY, self.pager_cache)
            await self._utils_answer(message, self._t("memory_cleared_global") if hist_key == "global_context" else self._t("memory_cleared"))
        else:
            await self._utils_answer(message, self._t("no_memory_to_clear"))

    @command("gpresets", doc_ru='<save/load/del/list> — управление пресетами промпта', doc_en='<save/load/del/list> — manage prompt presets')
    async def cmd_gpresets(self, event):
        """<save/load/del/list> — Управление пресетами (профилями)."""
        message = self._msg(event)
        args = self._args_raw(message)
        if not args: return await self._utils_answer(message, self._t("gpresets_usage"))
        match = re.match(r"^(\w+)(?:\s+\[(.+?)\]|\s+(\S+))?(?:\s+(.*))?$", args, re.DOTALL)
        if not match: return await self._utils_answer(message, self._t("gpresets_usage"))
        action = match.group(1).lower()
        name = match.group(2) or match.group(3)
        content = match.group(4)
        if action == "list":
            if not self.prompt_presets: return await self._utils_answer(message, self._t("gpreset_empty"))
            text = self._t("gpreset_list_head")
            for idx, p in enumerate(self.prompt_presets, 1):
                text += f"<b>{idx}.</b> <code>{p['name']}</code> ({len(p['content'])} симв.)\n"
            return await self._utils_answer(message, text)
        if action == "save":
            if not name: return await self._utils_answer(message, "❌ Укажите имя: <code>§gpresets save [Имя] текст</code>")
            reply = await message.get_reply_message()
            if not content and reply:
                if reply.text: content = reply.text
                elif reply.file:
                    try: content = (await self.client.download_file(reply.media, bytes)).decode("utf-8", errors="ignore")
                    except: pass
            if not content: return await self._utils_answer(message, "❌ Нет текста для сохранения.")
            existing = self._find_preset(name)
            if existing:
                existing['content'] = content
            else:
                self.prompt_presets.append({"name": name, "content": content})
            self._db_set_cached(DB_PRESETS_KEY, self.prompt_presets)
            await self._utils_answer(message, self._t("gpreset_saved").format(name, len(self.prompt_presets)))
        elif action == "load":
            target = self._find_preset(name)
            if not target: return await self._utils_answer(message, self._t("gpreset_not_found"))
            self._set_cfg("system_instruction", target['content'])
            await self._utils_answer(message, self._t("gpreset_loaded").format(target['name'], len(target['content'])))
        elif action == "del":
            target = self._find_preset(name)
            if not target: return await self._utils_answer(message, self._t("gpreset_not_found"))
            self.prompt_presets.remove(target)
            self._db_set_cached(DB_PRESETS_KEY, self.prompt_presets)
            await self._utils_answer(message, self._t("gpreset_deleted").format(target['name']))
        else:
             await self._utils_answer(message, self._t("gpresets_usage"))

    def _find_preset(self, query):
        "Ищет пресет по номеру (строка '1') или имени."
        if not query: return None
        if str(query).isdigit():
            idx = int(query) - 1 
            if 0 <= idx < len(self.prompt_presets):
                return self.prompt_presets[idx]
        for p in self.prompt_presets:
            if p['name'].lower() == str(query).lower():
                return p
        return None

    @command("gmemdel", doc_ru='[N] — удалить последние N пар из памяти', doc_en='[N] — delete last N pairs from memory')
    async def cmd_gmemdel(self, event):
        """[N] — удалить последние N пар сообщений из памяти."""
        message = self._msg(event)
        try: n = int(self._args_raw(message) or 1)
        except: n = 1
        cid = "global_context" if self._cfg_bool("global_memory", False) else self._chat_id(message)
        hist = self._get_structured_history(cid)
        if n > 0 and len(hist) >= n*2:
            self.conversations[str(cid)] = hist[:-n*2]
            self._save_history_sync()
            await self._utils_answer(message, f"🧹 Удалено последних <b>{n}</b> пар сообщений из памяти.")
        else: await self._utils_answer(message, "Недостаточно истории для удаления.")

    @command("gmemchats", doc_ru='Список чатов с активной памятью', doc_en='List chats with active memory')
    async def cmd_gmemchats(self, event):
        """— Показать список чатов с активной памятью (имя и ID)."""
        message = self._msg(event)
        if not self.conversations: return await self._utils_answer(message, self._t("no_memory_found"))
        out = [self._t("memory_chats_title").format(len(self.conversations))]
        shown = set()
        for cid in list(self.conversations.keys()):
            if not str(cid).lstrip('-').isdigit(): continue
            chat_id = int(cid)
            if chat_id in shown: continue
            shown.add(chat_id)
            try:
                e = await self.client.get_entity(chat_id)
                name = get_display_name(e)
            except: name = f"Unknown ({chat_id})"
            out.append(self._t("memory_chat_line").format(name, chat_id))
        self._save_history_sync()
        if len(out) == 1: return await self._utils_answer(message, self._t("no_memory_found"))
        await self._utils_answer(message, "\n".join(out))

    @command("gmemexport", doc_ru='[<id/@чат>] [auto] [-s] — экспорт памяти в JSON', doc_en='[<id/@chat>] [auto] [-s] — export memory to JSON')
    async def cmd_gmemexport(self, event):
        """[<id/@юз чата>] [auto] [-s] — \n[из id/@юза чата] экспорт. -s в избранное."""
        message = self._msg(event)
        args = self._args_raw(message).split()
        save_to_self = "-s" in args
        if save_to_self:
            args.remove("-s")
        gauto_mode = "auto" in args
        if gauto_mode:
            args.remove("auto")
        source_chat_id_str = args[0] if args else None
        target_chat_id = "me" if save_to_self else message.chat_id
        if source_chat_id_str:
            try:
                entity = await self.client.get_entity(
                    int(source_chat_id_str)
                    if source_chat_id_str.lstrip("-").isdigit()
                    else source_chat_id_str
                )
                source_chat_id = entity.id
                hist = self._get_structured_history(source_chat_id, gauto=gauto_mode)
            except Exception:
                await self._utils_answer(message, self._t("gme_chat_not_found").format(_esc(source_chat_id_str)))
                return
        else:
            source_chat_id = self._chat_id(message)
            hist = self._get_structured_history(source_chat_id, gauto=gauto_mode)
        if not hist:
            await self._utils_answer(message, "История для экспорта пуста.")
            return
        user_ids = {e.get("user_id") for e in hist if e.get("role") == "user" and e.get("user_id")}
        user_names = {None: None}
        for uid in user_ids:
            if not uid: continue
            try:
                entity = await self.client.get_entity(uid)
                user_names[uid] = get_display_name(entity)
            except Exception: user_names[uid] = f"Deleted Account ({uid})"
        import json
        def make_serializable(entry):
            entry = dict(entry)
            user_id = entry.get("user_id")
            if user_id: entry["user_name"] = user_names.get(user_id)
            if hasattr(user_id, "user_id"): entry["user_id"] = user_id.user_id
            elif isinstance(user_id, (int, str)): entry["user_id"] = user_id
            elif user_id is not None: entry["user_id"] = str(user_id)
            else: entry["user_id"] = None
            if "message_id" in entry and entry["message_id"] is not None:
                try: entry["message_id"] = int(entry["message_id"])
                except: entry["message_id"] = None
            return entry
        serializable_hist = [make_serializable(e) for e in hist]
        data = json.dumps(serializable_hist, ensure_ascii=False, indent=2)
        file_suffix = "gauto_history" if gauto_mode else "history"
        file = io.BytesIO(data.encode("utf-8"))
        file.name = f"gemini_{file_suffix}_{source_chat_id}.json"
        caption = "Экспорт истории gauto Gemini" if gauto_mode else "Экспорт памяти Gemini"
        if source_chat_id != self._chat_id(message):
            caption += f" из чата <code>{source_chat_id}</code>"
        await self.client.send_file(
            target_chat_id,
            file,
            caption=caption,
            reply_to=message.id if target_chat_id == message.chat_id else None,
        )
        if save_to_self:
            if target_chat_id == "me" and message.chat_id != (self.me.id if self.me else 0):
                 await self._utils_answer(message, self._t("gme_sent_to_saved"))
            else:
                 await message.delete()

    @command("gmemimport", doc_ru='[auto] — импорт памяти из JSON-файла (reply)', doc_en='[auto] — import memory from JSON file (reply)')
    async def cmd_gmemimport(self, event):
        """[auto] — импорт истории из файла (ответом). auto для gauto."""
        message = self._msg(event)
        reply = await message.get_reply_message()
        if not reply or not reply.document: 
            return await self._utils_answer(message, "Ответьте на json-файл с памятью.")
        args = self._args_raw(message).lower()
        gauto_mode = args == "auto"
        file = io.BytesIO()
        await self.client.download_media(reply, file)
        file.seek(0)
        MAX_IMPORT_SIZE = 15 * 1024 * 1024
        if file.getbuffer().nbytes > MAX_IMPORT_SIZE: 
            return await self._utils_answer(message, f"Файл слишком большой (>{MAX_IMPORT_SIZE // (1024*1024)} МБ).")
        import json
        try:
            hist = json.load(file)
            if not isinstance(hist, list): raise ValueError("Файл не содержит список истории.")
            new_hist =[]
            for e in hist:
                if not isinstance(e, dict) or "role" not in e or "content" not in e: 
                    raise ValueError("Некорректная структура памяти.")
                entry = {
                    "role": e["role"], 
                    "type": e.get("type", "text"), 
                    "content": e["content"], 
                    "date": e.get("date")
                }
                if e["role"] == "user":
                    entry["user_id"] = e.get("user_id")
                    entry["message_id"] = e.get("message_id")
                new_hist.append(entry)
            chat_id = str(self._chat_id(message))
            if gauto_mode:
                self.gauto_conversations[chat_id] = new_hist
                self._save_history_sync(gauto=True)
            else:
                self.conversations[chat_id] = new_hist
                self._save_history_sync(gauto=False)
            mem_type = "Gauto память" if gauto_mode else "Память"
            await self._utils_answer(message, f"✅ {mem_type} успешно импортирована ({len(new_hist)//2} диалогов).")
        except Exception as e:
            await self._utils_answer(message, f"❌ Ошибка импорта: {e}")

    @command("gmemfind", doc_ru='<слово> — поиск в памяти текущего чата', doc_en='<word> — search current chat memory')
    async def cmd_gmemfind(self, event):
        """[слово] — Поиск в памяти текущего чата по ключевому слову или фразе."""
        message = self._msg(event)
        q = self._args_raw(message).lower()
        if not q: return await self._utils_answer(message, "Укажите слово для поиска.")
        cid = "global_context" if self._cfg_bool("global_memory", False) else self._chat_id(message)
        hist = self._get_structured_history(cid)
        found = [f"{e['role']}: {e.get('content','')[:200]}" for e in hist if q in str(e.get('content','')).lower()]
        if not found: await self._utils_answer(message, "Ничего не найдено.")
        else: await self._utils_answer(message, "\n\n".join(found[:10]))

    @command("gmemoff", doc_ru='Отключить память в этом чате', doc_en='Disable memory in this chat')
    async def cmd_gmemoff(self, event):
        """— Отключить память в этом чате"""
        message = self._msg(event)
        self.memory_disabled_chats.add(str(self._chat_id(message)))
        self._db_set_cached(DB_MEMORY_DISABLED_KEY, list(self.memory_disabled_chats))
        await self._utils_answer(message, "Память в этом чате отключена.")

    @command("gmemon", doc_ru='Включить память в этом чате', doc_en='Enable memory in this chat')
    async def cmd_gmemon(self, event):
        """— Включить память в этом чате"""
        message = self._msg(event)
        self.memory_disabled_chats.discard(str(self._chat_id(message)))
        self._db_set_cached(DB_MEMORY_DISABLED_KEY, list(self.memory_disabled_chats))
        await self._utils_answer(message, "Память в этом чате включена.")

    @command("gmemshow", doc_ru='[auto] — показать память чата', doc_en='[auto] — show chat memory')
    async def cmd_gmemshow(self, event):
        """[auto] — Показать память чата (до 20 последних запросов). auto для gauto."""
        message = self._msg(event)
        args = self._args_raw(message).lower()
        gauto = "auto" in args
        cid = "global_context" if ("global" in args or (self._cfg_bool("global_memory", False) and not gauto)) else self._chat_id(message)
        hist = self._get_structured_history(cid, gauto=gauto)
        if not hist: return await self._utils_answer(message, "Память пуста.")
        out = []
        for e in hist[-40:]:
            role = e.get('role')
            content = _esc(str(e.get('content',''))[:300])
            if role == 'user': out.append(f"{content}")
            elif role == 'model': out.append(f"<b>Gemini:</b> {content}")
        await self._utils_answer(message, "<blockquote expandable='true'>" + "\n".join(out) + "</blockquote>")

    @command("gprovider", doc_ru='[gemini/openrouter] — сменить провайдера API', doc_en='[gemini/openrouter] — switch API provider')
    async def cmd_gprovider(self, event):
        """[gemini/openrouter] — сменить провайдера API."""
        message = self._msg(event)
        args = self._args_raw(message).strip().lower()
        if not args:
            provider = self._normalize_provider_name()
            effective = self._resolve_effective_model(provider, self._cfg("model_name", "gemini-3-flash-preview"), [], "")
            return await self._utils_answer(
                message,
                self._t("gprovider_current").format(self._provider_label(provider), _esc(effective)),
            )
        provider = self._normalize_provider_name(args)
        if provider not in ("google", "openrouter"):
            return await self._utils_answer(message, self._t("gprovider_usage"))
        prev = self._normalize_provider_name()
        self._remember_provider_model(prev, self._cfg("model_name", "gemini-3-flash-preview"), manual=not self._cfg_bool("auto_model", False))
        self._set_cfg("provider", provider)
        restored = self._restore_provider_model(provider)
        await self._utils_answer(message, self._t("gprovider_set").format(self._provider_label(provider), _esc(restored)))

    @command("gprofile", doc_ru='[auto|balanced|fast|reasoning|coding|vision|manual] — профиль модели', doc_en='[auto|balanced|fast|reasoning|coding|vision|manual] — model profile')
    async def cmd_gprofile(self, event):
        """[auto|balanced|fast|reasoning|coding|vision|manual] — профиль авто-подбора модели."""
        message = self._msg(event)
        args = self._args_raw(message).strip().lower()
        provider = self._normalize_provider_name()
        if not args:
            effective = self._resolve_effective_model(provider, self._cfg("model_name", "gemini-3-flash-preview"), [], "")
            return await self._utils_answer(
                message,
                "🧭 <b>Профиль авто-модели</b>\n"
                f"• <b>Текущий:</b> <code>{_esc(str(self._cfg("model_profile", "manual")))}</code>\n"
                f"• <b>Auto:</b> <code>{'on' if self._cfg_bool("auto_model", False) else 'off'}</code>\n"
                f"• <b>Провайдер:</b> <code>{self._provider_label(provider)}</code>\n"
                f"• <b>Сейчас выберет:</b> <code>{_esc(effective)}</code>\n\n"
                f"{self._t("gprofile_usage")}",
            )
        if args not in MODEL_PROFILE_CHOICES:
            return await self._utils_answer(message, self._t("gprofile_usage"))
        self._set_cfg("model_profile", args)
        self._set_cfg("auto_model", args != "manual")
        effective = self._resolve_effective_model(provider, self._cfg("model_name", "gemini-3-flash-preview"), [], "")
        self._remember_provider_model(provider, effective, manual=args == "manual")
        await self._utils_answer(message, self._t("gprofile_set").format(_esc(args), _esc(effective)))

    @command("gmodel", doc_ru='[модель] [-s] — узнать/сменить модель, -s список', doc_en='[model] [-s] — show/set model, -s list')
    async def cmd_gmodel(self, event):
        """[model] [-s] — Узнать/сменить модель. -s — список. Авто-проверка совместимости."""
        message = self._msg(event)
        args_raw = self._args_raw(message).strip()
        args = args_raw.lower()
        provider = self._normalize_provider_name()
        if args in ("-s", "--s", "s", "list"):
            status_msg = await self._utils_answer(message, self._t("processing"))
            try:
                await self._show_provider_model_catalog(status_msg, provider)
            except Exception as e: 
                await self._utils_answer(status_msg, self._t("gmodel_list_error").format(self._handle_error(e)))
            return
        if not args_raw: 
            effective = self._resolve_effective_model(provider, self._cfg("model_name", "gemini-3-flash-preview"), [], "")
            return await self._utils_answer(
                message,
                f"🔮 <b>Провайдер:</b> <code>{self._provider_label(provider)}</code>\n"
                f"🧠 <b>Модель в конфиге:</b> <code>{_esc(str(self._cfg("model_name", "gemini-3-flash-preview")))}</code>\n"
                f"🎯 <b>Эффективная модель:</b> <code>{_esc(effective)}</code>\n"
                f"🧭 <b>Профиль:</b> <code>{_esc(str(self._cfg("model_profile", "manual")))}</code>"
            )
        self._set_cfg("model_name", args_raw)
        self._set_cfg("model_profile", "manual")
        self._set_cfg("auto_model", False)
        self._remember_provider_model(provider, args_raw, manual=True)
        warning = ""
        if not self._model_matches_provider(args_raw, provider):
            warning = (
                "\n\n⚠️ <b>Возможна несовместимость.</b>\n"
                f"Модель <code>{_esc(args_raw)}</code> может не поддерживаться провайдером <b>{self._provider_label(provider)}</b>.\n"
                "Если не работает, смените провайдера: <code>§gprovider</code>"
            )
        await self._utils_answer(message, f"✅ Модель установлена: <code>{_esc(args_raw)}</code>\n🧭 Авто-подбор переключен в <code>manual</code>. Вернуть: <code>§gprofile auto</code>{warning}")

    @command("gres", doc_ru='[global/auto] — очистить всю память', doc_en='[global/auto] — clear all memory')
    async def cmd_gres(self, event):
        """[global/auto] — Очистить ВСЮ память. auto для всей памяти gauto."""
        message = self._msg(event)
        args = self._args_raw(message).lower()
        if args == "global":
            if "global_context" in self.conversations:
                del self.conversations["global_context"]
                self._save_history_sync(False)
                await self._utils_answer(message, self._t("gres_global_cleared"))
            else:
                await self._utils_answer(message, self._t("gres_no_global"))
            return
        if args == "auto":
            if not self.gauto_conversations: return await self._utils_answer(message, self._t("no_gauto_memory_to_fully_clear"))
            n = len(self.gauto_conversations)
            self.gauto_conversations.clear()
            self._save_history_sync(True)
            await self._utils_answer(message, self._t("gauto_memory_fully_cleared").format(n))
        elif not args:
            keys_to_delete = [k for k in self.conversations.keys() if k != "global_context"]
            if not keys_to_delete: return await self._utils_answer(message, self._t("no_memory_to_fully_clear"))
            for key in keys_to_delete:
                del self.conversations[key]
            self._save_history_sync(False)
            await self._utils_answer(message, self._t("memory_fully_cleared").format(len(keys_to_delete)))
        else:
            await self._utils_answer(message, self._t("gres_usage"))

    async def _cb_data(self, call, data):
        """Диспетчер data-кнопок оригинала (gemini:...)."""
        if not str(data).startswith('gemini:'): return
        parts = str(data).split(':')
        action = parts[1]
        
        if action == "noop": 
            await self._answer_call(call, )
            return
        if action == "close":
            uid = parts[2]
            if uid in self.pager_cache:
                del self.pager_cache[uid]
                self._db_set_cached(DB_PAGER_CACHE_KEY, self.pager_cache)
            try: await self._answer_call(call, )
            except: pass
            try:
                chat = self._call_chat_id(call)
                msg_id = self._call_msg_id(call)
                if chat and msg_id:
                    await self.client.delete_messages(chat, msg_id)
                else:
                    await call.delete()
            except Exception:
                try: await self._call_edit(call, "🗑 <b>Сессия закрыта.</b>", reply_markup=None)
                except: pass
            return
        if action == "pg":
            uid = parts[2]
            page = int(parts[3])
            await self._render_page(uid, page, call)
            return
        if action in ("regen", "regen_att"):
            chat_id = int(parts[2])
            msg_id = int(parts[3])
            attempt = int(parts[4]) if action == "regen_att" and len(parts) > 4 else 1
            key = f"{chat_id}:{msg_id}"
            last_request_tuple = self.last_requests.get(key)
            if not last_request_tuple:
                await self._answer_call(call, self._t("no_last_request"), alert=True)
                return
            last_parts, display_prompt = last_request_tuple
            use_url_context = bool(re.search(r'https?://\S+', display_prompt or ""))
            await self._call_edit(call, 
                f"<a href='tg://emoji?id=5418384076090420168'>⏳</a> <b>Регенерация (попытка {attempt})...</b>" if attempt > 1 else f"<a href='tg://emoji?id=5418384076090420168'>⏳</a> <b>Регенерация...</b>",
                reply_markup=None,
            )
            await self._send_to_gemini(
                message=msg_id, 
                parts=last_parts, 
                regeneration=True, 
                call=call, 
                chat_id_override=chat_id, 
                use_url_context=use_url_context, 
                display_prompt=display_prompt,
                attempt=attempt,
            )
            return
        if action == "retry":
            chat_id = int(parts[2])
            msg_id = int(parts[3])
            attempt = int(parts[4]) if len(parts) > 4 else 1
            key = f"{chat_id}:{msg_id}"
            last_request_tuple = self.last_requests.get(key)
            if not last_request_tuple:
                await self._answer_call(call, self._t("no_last_request"), alert=True)
                return
            last_parts, display_prompt = last_request_tuple
            use_url_context = bool(re.search(r'https?://\S+', display_prompt or ""))
            await self._call_edit(call, f"<a href='tg://emoji?id=5418384076090420168'>⏳</a> <b>Обработка (попытка {attempt})...</b>", reply_markup=None)
            await self._send_to_gemini(
                message=msg_id,
                parts=last_parts,
                regeneration=False,
                call=call,
                chat_id_override=chat_id,
                use_url_context=use_url_context,
                display_prompt=display_prompt,
                attempt=attempt,
                is_retry=True,
            )
            return
        if action == "shreq":
            is_regen_flag = parts[2]
            chat_id = int(parts[3])
            msg_id = int(parts[4])
            attempt = int(parts[5]) if len(parts) > 5 else 1
            key = f"{chat_id}:{msg_id}"
            last_request_tuple = self.last_requests.get(key)
            if not last_request_tuple:
                await self._answer_call(call, self._t("no_last_request"), alert=True)
                return
            _, display_prompt = last_request_tuple
            btn_action = "regen_att" if is_regen_flag == "1" else "retry"
            await self._call_edit(call, 
                f"📝 <b>Ваш запрос:</b>\n<code>{_esc(display_prompt)}</code>",
                reply_markup=[[{"text": f"🔄 Повторить ({attempt})", "data": f"gemini:{btn_action}:{chat_id}:{msg_id}:{attempt}"}]],
            )
            return

    async def _clear_callback(self, call, cid):
        self._clear_history(cid, gauto=False)
        await self._call_edit(call, self._t("memory_cleared"), reply_markup=None)

    async def _regenerate_callback(self, call, mid, cid):
        key = f"{cid}:{mid}"
        if key not in self.last_requests: return await self._answer_call(call, self._t("no_last_request"), alert=True)
        parts, disp = self.last_requests[key]
        use_url_context = bool(re.search(r'https?://\S+', disp or ""))
        await self._send_to_gemini(mid, parts, regeneration=True, call=call, chat_id_override=cid, display_prompt=disp, use_url_context=use_url_context)

    async def _close_callback(self, call, uid: str):
        """Обрабатывает нажатие кнопки закрытия для пагинации"""
        await self._answer_call(call, )
        if uid in self.pager_cache:
            del self.pager_cache[uid]
        try:
            await self.client.delete_messages(self._call_chat_id(call), self._call_msg_id(call))
        except Exception:
            try:
                await self._call_edit(call, "✔️ Сессия закрыта.", reply_markup=None)
            except Exception:
                pass

    async def _render_page(self, uid, page_num, entity):
        data = self.pager_cache.get(uid)
        if not data:
            if self._is_call(entity):
                await self._call_edit(entity, 
                    "⚠️ <b>Сессия истекла или бот был перезагружен с потерей данных.</b>",
                    reply_markup=[[{"text": "🗑 Удалить", "data": f"gemini:close:{uid}"}]]
                )
            return
        chunks = data["chunks"]
        total = data["total"]
        header = data.get("header", "")
        chat_id = data.get("chat_id")
        base_msg_id = data.get("msg_id")
        raw_text_chunk = chunks[page_num]
        safe_text = self._markdown_to_html(raw_text_chunk)
        formatted_body = self._format_response_with_smart_separation(safe_text)
        text_to_show = f"{header}\n{formatted_body}"
        pass  # premium emoji уже в href-форме
        nav_row =[]
        if page_num > 0:
            nav_row.append({
                "text": "◀️", 
                "data": f"gemini:pg:{uid}:{page_num - 1}"})
        nav_row.append({"text": f"{page_num + 1}/{total}", "data": "gemini:noop"})
        if page_num < total - 1:
            nav_row.append({
                "text": "▶️", 
                "data": f"gemini:pg:{uid}:{page_num + 1}"})
        extra_row =[{"text": "❌ Закрыть", "data": f"gemini:close:{uid}"}]
        if chat_id and base_msg_id:
             extra_row.append({
                "text": "🔄", 
                "data": f"gemini:regen:{chat_id}:{base_msg_id}"})
        buttons = [nav_row, extra_row]
        if not self._is_call(entity):
            await self._send_form(entity, text_to_show, buttons)
        elif self._is_call(entity):
            await self._call_edit(entity, text=text_to_show, reply_markup=buttons)
        elif hasattr(entity, "edit"):
            try: await self._call_edit(entity, text=text_to_show, reply_markup=buttons)
            except: pass

    def _paginate_text(self, text: str, limit: int) -> list:
        pages = []
        current_page_lines = []
        current_len = 0
        in_code_block = False
        current_code_lang = ""
        lines = text.split('\n')
        for line in lines:
            line_len = len(line) + 1
            stripped = line.strip()
            if stripped.startswith("```"):
                if in_code_block:
                    in_code_block = False
                    current_code_lang = ""
                else:
                    in_code_block = True
                    current_code_lang = stripped.replace("```", "").strip()
            if current_len + line_len > limit:
                if current_page_lines:
                    if in_code_block: current_page_lines.append("```")
                    pages.append("\n".join(current_page_lines))
                    current_page_lines = []
                    current_len = 0
                    if in_code_block:
                        header = f"```{current_code_lang}"
                        current_page_lines.append(header)
                        current_len += len(header) + 1
                if line_len > limit:
                    chunks = [line[i:i+limit] for i in range(0, len(line), limit)]
                    for chunk in chunks:
                        if current_len + len(chunk) > limit:
                             pages.append("\n".join(current_page_lines))
                             current_page_lines = [chunk]
                             current_len = len(chunk)
                        else:
                            current_page_lines.append(chunk)
                            current_len += len(chunk)
                    continue
            current_page_lines.append(line)
            current_len += line_len
        if current_page_lines:
            pages.append("\n".join(current_page_lines))
        return pages

    @watcher()
    async def gemini_watcher(self, event):
        message = self._msg(event)
        if getattr(message, 'out', False) or getattr(message, 'edit_date', None): return
        if not hasattr(message, 'chat_id'): return
        cid = self._chat_id(message)
        if cid not in self.impersonation_chats: return
        if getattr(message,'is_private',False) and not self._cfg_bool("gauto_in_pm", False): return
        if getattr(message,'out',False) or (isinstance(getattr(message,'from_id',None), getattr(tg_types,'PeerUser',())) and message.from_id.user_id == (self.me.id if self.me else 0)): return
        sender = await message.get_sender()
        if isinstance(sender, getattr(tg_types,'User',())) and getattr(sender,'bot',False): return
        if random.random() > self._cfg_float("impersonation_reply_chance", 0.25): return
        parts, warnings = await self._prepare_parts(message, custom_text=getattr(message, 'raw_text', '') or '')
        if warnings: logger.warning(f"Gauto warn: {warnings}")
        if not parts: return
        resp = await self._send_to_gemini(message=message, parts=parts, impersonation_mode=True)
        if resp and resp.strip():
            cln = resp.strip()
            await asyncio.sleep(random.uniform(2, 8))
            try: await self.client.send_read_acknowledge(cid, message=message)
            except: pass
            async with message.client.action(cid, "typing"):
                await asyncio.sleep(min(25.0, max(1.5, len(cln) * random.uniform(0.1, 0.25))))
            await message.reply(cln)

    def _get_proxy_config(self):
        p = self._cfg("proxy", "")
        return {"http://": p, "https://": p} if p else None

    def _save_history_sync(self, gauto: bool=False):
        if getattr(self, "_db_broken", False): return
        data, key = (self.gauto_conversations, DB_GAUTO_HISTORY_KEY) if gauto else (self.conversations, DB_HISTORY_KEY)
        try: self._db_set_cached(key, data)
        except: self._db_broken = True

    def _load_history_from_db(self, key):
        d = self._db_cache.get(key, {})
        return d if isinstance(d, dict) else {}

    def _get_structured_history(self, cid, gauto=False):
        d = self.gauto_conversations if gauto else self.conversations
        if str(cid) not in d: d[str(cid)] = []
        return d[str(cid)]

    def _update_history(self, chat_id: int, user_parts: list, model_response: str, regeneration: bool = False, message=None, gauto: bool = False):
        if not self._is_memory_enabled(str(chat_id)):
            return
        history = self._get_structured_history(chat_id, gauto)
        import time
        now = int(time.time())
        user_id = (self.me.id if self.me else 0)
        user_name = (get_display_name(self.me) if self.me else "User")
        message_id = getattr(message, "id", None)
        if message:
            try:
                peer_id = get_peer_id(message)
                if peer_id:
                    user_id = peer_id
            except (TypeError, ValueError):
                if message.sender_id: user_id = message.sender_id
            if message.sender:
                user_name = get_display_name(message.sender)
        user_text = " ".join([p.text for p in user_parts if hasattr(p, "text") and p.text]) or "[ответ на медиа]"
        if regeneration and history:
            for i in range(len(history) - 1, -1, -1):
                if history[i].get("role") == "model":
                    history[i].update({
                        "content": model_response, 
                        "date": now
                    })
                    break
        else:
            user_entry = {
                "role": "user",
                "type": "text",
                "content": user_text,
                "date": now,
                "user_id": user_id,
                "message_id": message_id,
                "user_name": user_name
            }
            model_entry = {
                "role": "model",
                "type": "text",
                "content": model_response,
                "date": now,
                "user_id": None 
            }
            history.extend([user_entry, model_entry])
        limit = self._cfg_int("max_history_length", 800)
        if limit > 0 and len(history) > limit * 2:
            history = history[-(limit * 2):]
        target = self.gauto_conversations if gauto else self.conversations
        target[str(chat_id)] = history
        self._save_history_sync(gauto)

    def _clear_history(self, cid, gauto=False):
        d = self.gauto_conversations if gauto else self.conversations
        if str(cid) in d:
            del d[str(cid)]
            self._save_history_sync(gauto)

    def _markdown_to_html(self, text):
        text = re.sub(r"^(#+)\s+(.*)", lambda m: f"<b>{m.group(2)}</b>", text, flags=re.M)
        text = re.sub(r"^([ \t]*)[-*+]\s+", r"\1• ", text, flags=re.M)
        md = _MarkdownIt("commonmark", {"html": True, "linkify": True}).enable("strikethrough")
        html = md.render(text)
        def fmt_code(m):
            lang = _esc(m.group(1).strip()) if m.group(1) else ""
            return f'<pre><code class="language-{lang}">{_esc(m.group(2).strip())}</code></pre>' if lang else f'<pre><code>{_esc(m.group(2).strip())}</code></pre>'
        html = re.sub(r"```(\w+)?\n([\s\S]+?)\n```", fmt_code, html)
        html = re.sub(r"<p>(<pre>[\s\S]*?</pre>)</p>", r"\1", html, flags=re.DOTALL)
        return html.replace("<p>", "").replace("</p>", "\n").strip()

    def _format_response_with_smart_separation(self, text):
        parts = re.split(r"(<pre.*?>[\s\S]*?</pre>)", text, flags=re.DOTALL)
        out = []
        for i, p in enumerate(parts):
            if not p or p.isspace(): continue
            if i % 2 == 1: out.append(p.strip())
            else: out.append(f"<blockquote expandable>{p.strip()}</blockquote>")
        return "\n".join(out)

    def _get_inline_buttons(self, cid, mid):
        return [[
            {"text": self._t("btn_clear"), "callback": self._clear_callback, "args": (cid,)},
            {"text": self._t("btn_regenerate"), "callback": self._regenerate_callback, "args": (mid, cid)}
        ]]

    async def _clear_callback(self, call, cid):
        self._clear_history(cid, gauto=False)
        await self._call_edit(call, self._t("memory_cleared"), reply_markup=None)

    async def _regenerate_callback(self, call, mid, cid):
        key = f"{cid}:{mid}"
        if key not in self.last_requests: return await self._answer_call(call, self._t("no_last_request"), alert=True)
        parts, disp = self.last_requests[key]
        use_url_context = bool(re.search(r'https?://\S+', disp or ""))
        await self._send_to_gemini(mid, parts, regeneration=True, call=call, chat_id_override=cid, display_prompt=disp, use_url_context=use_url_context)

    async def _get_recent_chat_text(self, cid, count=None, skip_last=False):
        lim = (count or self._cfg_int("impersonation_history_limit", 20)) + (1 if skip_last else 0)
        lines = []
        try:
            msgs = await self.client.get_messages(cid, limit=lim)
            if skip_last and msgs: msgs = msgs[1:]
            for m in msgs:
                if not m: continue
                if not (m.text or m.sticker or m.photo or m.file or m.media):
                    continue
                name = get_display_name(await m.get_sender()) or "Unknown"
                txt = m.text or ""
                if m.sticker:
                    alt = "?"
                    if hasattr(m.sticker, 'attributes'):
                        alt = next((a.alt for a in m.sticker.attributes if isinstance(a, DocumentAttributeSticker)), "?")
                    txt += f" [Стикер: {alt}]"
                elif m.photo:
                    txt += " [Фото]"
                elif m.file:
                    txt += " [Файл]"
                elif m.media and not txt:
                    txt += " [Медиа]"
                if txt.strip():
                    lines.append(f"{name}: {txt.strip()}")
        except Exception as e:
            pass 
        return "\n".join(reversed(lines))

    def _handle_error(self, e: Exception) -> str:
        logger.exception("Gemini execution error")
        if isinstance(e, asyncio.TimeoutError):
            return self._t("api_timeout")
        if isinstance(e, RuntimeError) and "Все ключи исчерпали квоту" in str(e):
             return self._t("all_keys_exhausted").format(len(self.api_keys))
        if _is_google_api_error(e):
            msg = str(e)
            if "quota" in msg.lower() or "exceeded" in msg.lower():
                model_name = self._cfg("model_name", "unknown")
                model_name_match = re.search(r'key: "model"\s+value: "([^"]+)"', msg)
                if model_name_match:
                    model_name = model_name_match.group(1)
                return (
                    f"❗️ <b>Превышен лимит Google Gemini API для модели <code>{_esc(model_name)}</code>.</b>"
                    "\n\nЧаще всего это происходит на бесплатном тарифе. Вы можете:\n"
                    "• Подождать, пока лимит сбросится (обычно раз в сутки).\n"
                    "• Проверить свой тарифный план в <a href='https://aistudio.google.com/app/billing'>Google AI Studio</a>.\n"
                    "• Узнать больше о лимитах <a href='https://ai.google.dev/gemini-api/docs/rate-limits'>здесь</a>.\n\n"
                    f"<b>Детали ошибки:</b>\n<code>{_esc(msg)}</code>"
                )
            if "500 An internal error has occurred" in msg:
                return (
                    "❗️ <b>Ошибка 500 от Google API.</b>\n"
                    "Это значит, что формат медиа (файл или еще что то) который ты отправил, не поддерживается.\n"
                    "Такое случается, по такой причине:\n  "
                    "• Если формат файла в принципе не поддерживается Gemini/Гуглом.\n  "
                    "• Временный сбой на серверах Google. Попробуйте повторить запрос позже."
                )
            if "User location is not supported" in msg or "location is not supported" in msg:
                return (
                    '❗️ <b>В данном регионе Gemini API не доступен.</b>\n'
                    'Скачайте VPN (для пк/тел) или поставьте прокси (платный/бесплатный).\n'
                    'Или воспользуйтесь инструкцией <a href="https://t.me/SenkoGuardianModules/23">вот тут</a>\n'
                    'А для тех у кого UserLand инструкция <a href="https://t.me/SenkoGuardianModules/35">тут</a>'
                )
            if "API key not valid" in msg:
                return self._t("invalid_api_key")
            if "blocked" in msg.lower():
                return self._t("blocked_error").format(_esc(msg))
            return self._t("api_error").format(_esc(msg))
        if isinstance(e, (OSError, _aiohttp.ClientError, socket.timeout)):
            return "❗️ <b>Сетевая ошибка:</b>\n<code>{}</code>".format(_esc(str(e)))
        msg = str(e)
        if "No API_KEY or ADC found" in msg or "GOOGLE_API_KEY environment variable" in msg or "genai.configure(api_key" in msg:
            return self._t("no_api_key")
        if "quota" in msg.lower() or "429" in msg: return self._t("all_keys_exhausted").format(len(self.api_keys))
        return self._t("generic_error").format(_esc(msg))

    def _markdown_to_html(self, text: str) -> str:
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
        text = re.sub(r"<thought>.*?</thought>", "", text, flags=re.DOTALL)
        text = re.sub(r"(?i)<br\s*/?>", "\n", text)
        def heading_replacer(match): level=len(match.group(1)); title=match.group(2).strip(); indent="   " * (level - 1); return f"{indent}<b>{title}</b>"
        text=re.sub(r"^(#+)\s+(.*)", heading_replacer, text, flags=re.MULTILINE)
        def list_replacer(match): indent=match.group(1); return f"{indent}• "
        text=re.sub(r"^([ \t]*)[-*+]\s+", list_replacer, text, flags=re.MULTILINE)
        md=_MarkdownIt("commonmark", {"html": True, "linkify": True}); md.enable("strikethrough"); md.disable("hr"); md.disable("heading"); md.disable("list")
        html_text=md.render(text)
        def format_code(match):
            lang=_esc(match.group(1).strip()); code=_esc(match.group(2).strip())
            return f'<pre><code class="language-{lang}">{code}</code></pre>' if lang else f'<pre><code>{code}</code></pre>'
        html_text=re.sub(r"```(.*?)\n([\s\S]+?)\n```", format_code, html_text)
        html_text=re.sub(r"<p>(<pre>[\s\S]*?</pre>)</p>", r"\1", html_text, flags=re.DOTALL)
        html_text=html_text.replace("<p>", "").replace("</p>", "\n")
        html_text=re.sub(r"(?i)<br\s*/?>", "\n", html_text).strip()
        return html_text

    def _format_response_with_smart_separation(self, text: str) -> str:
        pattern = r"(<pre.*?>[\s\S]*?</pre>)"
        parts = re.split(pattern, text, flags=re.DOTALL)
        result_parts = []
        for i, part in enumerate(parts):
            if not part or part.isspace():
                continue
            if i % 2 == 1:
                result_parts.append(part.strip())
            else:
                stripped_part = part.strip()
                if stripped_part:
                    result_parts.append(f'<blockquote expandable="true">{stripped_part}</blockquote>')
        return "\n".join(result_parts)

    def _get_inline_buttons(self, chat_id, base_message_id):
        return [[{"text": self._t("btn_clear"), "callback": self._clear_callback, "args": (chat_id,)}, 
                {"text": self._t("btn_regenerate"), "data": f"gemini:regen:{chat_id}:{base_message_id}"}]
        ]

    async def _safe_del_msg(self, msg, delay=1):
        await asyncio.sleep(delay)
        try: await self.client.delete_messages(msg.chat_id, msg.id)
        except Exception as e: logger.warning(f"Ошибка удаления сообщения: {e}")

    async def _clear_callback(self, call, chat_id: int):
        hist_key = "global_context" if self._cfg_bool("global_memory", False) else chat_id
        self._clear_history(hist_key, gauto=False)
        await self._call_edit(call, self._t("memory_cleared_global") if hist_key == "global_context" else self._t("memory_cleared"), reply_markup=None)

    async def _scan_keys(self, force=False):
        """
        Сканирует ключи на валидность.
        """
        if not _google_available(): return "Library missing", []
        current_map_keys = list(self.key_model_map.keys())
        for k in current_map_keys:
            if k not in self.api_keys: del self.key_model_map[k]
        if not force and all(k in self.key_model_map for k in self.api_keys):
            return "Loaded from cache", []
        if force: self.key_model_map = {}
        proxy_config = self._get_proxy_config()
        http_opts = _gtypes.HttpOptions(async_client_args={"proxies": proxy_config, "timeout": 10.0}) if proxy_config else None
        active_keys = []
        invalid_keys = []
        minimal_config = _gtypes.GenerateContentConfig(
            response_mime_type="text/plain",
            max_output_tokens=1, 
            candidate_count=1,
            safety_settings=[_gtypes.SafetySetting(category="HARM_CATEGORY_HARASSMENT", threshold="BLOCK_NONE")]
        )
        for i, key in enumerate(self.api_keys):
            if i > 0: await asyncio.sleep(1.2)
            try:
                client = _genai_client(api_key=key, http_options=http_opts)
                response = await client.aio.models.generate_content(
                    model=CHECK_MODEL, contents="test", config=minimal_config
                )
                active_keys.append(key)
                self.key_model_map[key] = 1
            except Exception as e:
                err = str(e).lower()
                if "invalid_argument" in err or "api_key_invalid" in err or "400" in err or "blocked" in err:
                    invalid_keys.append(key)
                else:
                    self.key_model_map[key] = 0 
        self._db_set_cached(DB_KEY_MAP_KEY, self.key_model_map)
        short_report = (
            f"✅ <b>Скан завершен.</b>\n"
            f"💎 <b>Active:</b> {len(active_keys)}\n"
            f"🗑 <b>Invalid:</b> {len(invalid_keys)}\n"
            f"👻 <b>RateLimited/Other:</b> {len(self.api_keys) - len(active_keys) - len(invalid_keys)}"
        )
        return short_report, invalid_keys

    def _get_sorted_keys(self):
        valid_keys = []
        now = time.time()
        for key in self.api_keys:
            if self.key_cooldowns.get(str(key), 0) > now:
                continue
            if key not in self.key_model_map:
                valid_keys.append((key, 0, random.random()))
                continue
            tier = self.key_model_map[key]
            if tier == -1:
                continue
            valid_keys.append((key, tier, random.random()))
        valid_keys.sort(key=lambda x: (-x[1], x[2]))
        return [item[0] for item in valid_keys]

    async def _call_google_rest(self, model_name: str, prompt: str, input_image_bytes=None):
        keys = self._get_sorted_keys()
        if not keys: return {"error": {"message": "Нет доступных API ключей"}}
        parts = [{"text": prompt}]
        if input_image_bytes:
            resized = await asyncio.to_thread(self._resize_image_ig, input_image_bytes)
            b64_img = base64.b64encode(resized).decode('utf-8')
            parts.insert(0, {"inlineData": {"mimeType": "image/jpeg", "data": b64_img}})
        payload = {
            "contents": [{"parts": parts}],
            "safetySettings": [
                {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_NONE"}
            ],
            "generationConfig": {"candidateCount": 1, "temperature": 1.0}
        }
        proxy = self._cfg("proxy", "") if self._cfg("proxy", "") else None
        last_error = None
        async with _aiohttp.ClientSession() as session:
            for i, api_key in enumerate(keys):
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
                try:
                    if i > 0: await asyncio.sleep(1)
                    async with session.post(url, json=payload, proxy=proxy, timeout=60) as resp:
                        if resp.status == 200:
                            return await resp.json()
                        elif resp.status in [429, 503, 403]:
                            last_error = f"HTTP {resp.status}"
                            continue
                        else:
                            text = await resp.text()
                            return {"error": {"message": f"HTTP {resp.status}: {text}"}}
                except Exception as e:
                    last_error = str(e)
                    continue
        return {"error": {"message": f"All keys exhausted. Last error: {last_error}"}}

    def _resize_image_ig(self, img_bytes):
        try:
            img = _pil_image_open(io.BytesIO(img_bytes))
            img.thumbnail((1024, 1024)) 
            out = io.BytesIO()
            if img.mode in ("RGBA", "P"): img = img.convert("RGB")
            img.save(out, format='JPEG', quality=85)
            return out.getvalue()
        except: return img_bytes

    async def _get_provider_model_catalog(self, provider: str) -> list:
        provider = self._normalize_provider_name(provider)
        if provider == "openrouter":
            api_key = next(iter(self._get_openrouter_keys()), "")
            if api_key:
                try:
                    async with _aiohttp.ClientSession() as session:
                        async with session.get(
                            "https://openrouter.ai/api/v1/models",
                            headers={"Authorization": f"Bearer {api_key}"},
                            timeout=_aiohttp.ClientTimeout(total=30),
                        ) as resp:
                            if resp.status == 200:
                                data = await resp.json()
                                models = sorted({m.get("id") for m in data.get("data", []) if m.get("id")})
                                filtered = [
                                    model for model in models
                                    if any(token in model.lower() for token in ("gemini", "claude", "gpt", "deepseek", "qwen"))
                                ]
                                return filtered or models
                except Exception:
                    pass
            return self._provider_curated_models(provider)
        if provider == "google":
            if self.api_keys:
                try:
                    client = _genai_client(api_key=self.api_keys[self.current_api_key_index % len(self.api_keys)])
                    models = await asyncio.to_thread(client.models.list)
                    listed = sorted({m.name.split("/")[-1] for m in models if getattr(m, "name", None)})
                    if listed:
                        return listed
                except Exception:
                    pass
            return self._provider_curated_models(provider)
        return self._provider_curated_models(provider)

    async def _show_provider_model_catalog(self, entity, provider: str):
        provider = self._normalize_provider_name(provider)
        models = await self._get_provider_model_catalog(provider)
        if not models:
            raise ValueError(self._t("gmodel_no_models"))
        profiles = self._provider_profile_models(provider)
        profile_index = {}
        for profile_name, profile_model in profiles.items():
            profile_index.setdefault(profile_model, []).append(profile_name)
        lines = [
            f"📋 <b>{self._provider_label(provider)} Models</b>",
            f"🧭 <b>Профиль:</b> <code>{_esc(str(self._cfg("model_profile", "manual")))}</code> · <b>Auto:</b> <code>{'on' if self._cfg_bool("auto_model", False) else 'off'}</code>",
            "",
        ]
        current = str(self._cfg("model_name", "gemini-3-flash-preview") or "")
        for model in models[:300]:
            marker = "✓" if model == current else "•"
            tags = ", ".join(profile_index.get(model, []))
            suffix = f" <i>{_esc(tags)}</i>" if tags else ""
            lines.append(f"{marker} <code>{_esc(model)}</code>{suffix}")
        if len(models) > 300:
            lines.append(f"\n<i>...и еще {len(models) - 300} моделей.</i>")
        text = "\n".join(lines)
        if len(text) <= 3800:
            await self._utils_answer(entity, text)
            return
        chunks = self._paginate_text(text, 3400)
        uid = uuid.uuid4().hex[:6]
        self.pager_cache[uid] = {
            "chunks": chunks,
            "total": len(chunks),
            "header": "",
            "chat_id": getattr(entity, "chat_id", 0),
            "msg_id": getattr(entity, "id", None),
        }
        self._db_set_cached(DB_PAGER_CACHE_KEY, self.pager_cache)
        await self._render_page(uid, 0, entity)

    async def _send_to_Openrouter_api(self, model, messages, temperature):
        """Отправка запроса в OpenRouter (OpenAI format) с ротацией ключей."""
        keys = self._get_openrouter_keys()
        if not keys:
            raise ValueError("Не указан OpenRouter API Key! Установите его в §fcfg")
        url = "https://openrouter.ai/api/v1/chat/completions"
        now = time.time()
        last_error = None
        async with _aiohttp.ClientSession() as session:
            for api_key in keys:
                cd_key = f"openrouter:{api_key}"
                if self.key_cooldowns.get(cd_key, 0) > now:
                    continue
                headers = {
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "HTTP-Referer": "https://github.com/SenkoGuardian",
                    "X-Title": "Gemini Module for Heroku Telegram-userbot",
                }
                payload = {
                    "model": model,
                    "messages": messages,
                    "temperature": min(float(temperature), 2.0),
                    "max_tokens": 4096,
                }
                for attempt in range(2):
                    try:
                        async with session.post(
                            url,
                            headers=headers,
                            json=payload,
                            timeout=_aiohttp.ClientTimeout(total=GEMINI_TIMEOUT),
                        ) as resp:
                            text = await resp.text()
                            if resp.status == 402 and attempt == 0:
                                try:
                                    err_msg = json.loads(text).get("error", {}).get("message", text)
                                    match = re.search(r"can only afford (\d+)", err_msg)
                                    if match:
                                        payload["max_tokens"] = max(1, int(match.group(1)))
                                        continue
                                except Exception:
                                    pass
                            if resp.status == 429:
                                self._set_key_cooldown(cd_key, 3600)
                                last_error = ConnectionError(f"OpenRouter 429: лимит ключа ...{api_key[-6:]}")
                                break
                            if resp.status in (401, 403):
                                self._set_key_cooldown(cd_key, 86400 * 365)
                                try:
                                    err_msg = json.loads(text).get("error", {}).get("message", text)
                                except Exception:
                                    err_msg = text
                                last_error = ConnectionError(f"OpenRouter API Error {resp.status}: {err_msg}")
                                break
                            if resp.status != 200:
                                try:
                                    err_msg = json.loads(text).get("error", {}).get("message", text)
                                except Exception:
                                    err_msg = text
                                last_error = ConnectionError(f"OpenRouter API Error {resp.status}: {err_msg}")
                                break
                            try:
                                result = json.loads(text)
                            except json.JSONDecodeError:
                                raise ValueError(f"OpenRouter вернул не JSON: {text[:200]}...")
                            if "choices" not in result or not result["choices"]:
                                if "error" in result:
                                    raise ValueError(f"OpenRouter Logic Error: {result['error']}")
                                raise ValueError(f"Пустой ответ (нет 'choices'). Raw: {text[:200]}")
                            message_obj = result["choices"][0].get("message") or {}
                            content = message_obj.get("content")
                            if isinstance(content, list):
                                content = "\n".join(str(part.get("text") or part.get("content") or "") for part in content if isinstance(part, dict)).strip()
                            content = str(content or "").strip()
                            if not content:
                                raise ValueError(f"Пустой ответ OpenRouter. Raw: {text[:200]}")
                            return content, (result.get("usage") or {})
                    except (_aiohttp.ClientError, asyncio.TimeoutError) as e:
                        last_error = e
                        break
                if last_error:
                    continue
        raise last_error or ValueError(f"Все OpenRouter ключи ({len(keys)}) исчерпаны или недоступны")

    def _convert_google_history_to_openai(self, history: list, system_prompt: str) -> list:
        """Конвертирует историю из формата Google в формат OpenAI."""
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        try:
            user_tz = _pytz.timezone(self._cfg("timezone", "Europe/Moscow"))
        except:
            user_tz = _pytz.utc
        for item in history:
            role = "assistant" if item['role'] == "model" else "user"
            content = item.get("content", "")
            if 'date' in item and item['date']:
                dt = datetime.fromtimestamp(item['date'], user_tz)
                content = f"[{dt.strftime('%d.%m.%Y %H:%M')}] {content}"
            messages.append({"role": role, "content": content})
        return messages

    def _is_memory_enabled(self, chat_id: str) -> bool: return chat_id not in self.memory_disabled_chats
    def _disable_memory(self, chat_id: int):
        self.memory_disabled_chats.add(str(chat_id))
        self._db_set_cached(DB_MEMORY_DISABLED_KEY, list(self.memory_disabled_chats))
    def _enable_memory(self, chat_id: int):
        self.memory_disabled_chats.discard(str(chat_id))
        self._db_set_cached(DB_MEMORY_DISABLED_KEY, list(self.memory_disabled_chats))
