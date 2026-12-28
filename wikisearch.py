# meta pic: https://t.me/Scp079ModulesAssets/2
# meta developer: @Scp079Modules && ported to mcub by @rootslop
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/wiki_banner.jpg
# requires: aiohttp

# name: WikiSearch
# author: @Scp079Modules && ported to mcub by @rootslop
# version: 1.0.3
# description: Быстрый поиск статей на Wikipedia с изображениями (нативный порт под MCUB)
"""
WikiSearch — нативный MCUB-fork порт модуля поиска по Wikipedia.

Команды (префикс свой, динамический):
  wiki [lang] <запрос> — статья с картинкой (по умолчанию ru,
                         другой язык: wiki en Linux; можно реплаем)
  wikiclear            — очистить кэш
  wikicache            — статистика кэша

LRU+TTL-кэш результатов и изображений, защита от дублей запросов
(inflight) — как в оригинале.
Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
import tempfile
import time
import urllib.parse
from collections import OrderedDict
from typing import Any

import aiohttp

from core.lib.loader.module_base import ModuleBase, command

logger = logging.getLogger(__name__)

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
    "name": "WikiSearch",
    "no_query": (
        "🚫 <b>Укажите поисковый запрос</b>\n\n"
        "<i>Примеры использования:</i>\n"
        "• <code>{p}wiki Python</code>\n"
        "• <code>{p}wiki Кыргызстан</code>\n"
        "• <code>{p}wiki en Linux</code>\n\n"
        "🇷🇺 По умолчанию поиск в русской Wikipedia\n"
        "🌍 Для другого языка: <code>{p}wiki en запрос</code>"
    ),
    "searching": "🔍 <b>Поиск в {} Wikipedia:</b>\n<code>{}</code>",
    "not_found": (
        "😔 <b>Ничего не найдено</b>\n\n"
        "Запрос: <code>{}</code>\n"
        "Wikipedia: {}\n\n"
        "<i>Попробуйте изменить формулировку или язык</i>"
    ),
    "error": (
        "⚠️ <b>Ошибка при поиске</b>\n\n"
        "<i>Не удалось получить данные. Попробуйте позже</i>"
    ),
    "no_image": "\n\n🖼 <i>Статья не имеет изображения</i>",
    "lang_ru": "русской",
    "lang_en": "английской",
    "cache_cleared": "🧹 <b>Кэш WikiSearch очищен</b>",
    "cache_stats": (
        "🧠 <b>Статистика кэша WikiSearch</b>\n\n"
        "Результаты: <code>{result_size}/{result_max}</code>\n"
        "Изображения: <code>{image_size}/{image_max}</code>\n"
        "Ожидающие запросы: <code>{inflight}</code>\n"
        "TTL результатов: <code>{result_ttl} сек</code>\n"
        "TTL изображений: <code>{image_ttl} сек</code>"
    ),
}
_UI_EN = {}
_apply_premium(_UI_RU)


class WikiSearch(ModuleBase):
    name = "WikiSearch"
    version = "1.0.2"
    author = "@Scp079Modules && ported to mcub by @rootslop"
    description = {
        "ru": "Быстрый поиск статей на Wikipedia с изображениями, LRU+TTL-кэшем и защитой от дублей",
        "en": "Fast Wikipedia article search with images, LRU+TTL cache and duplicate protection",
    }

    _ui_texts = {
        "ru": {
            "cmd_wiki": "[lang] <запрос/reply> — поиск информации на Wikipedia",
            "cmd_wikiclear": "Очистить кэш WikiSearch",
            "cmd_wikicache": "Показать статистику кэша WikiSearch",
        },
        "en": {
            "cmd_wiki": "[lang] <query/reply> — search Wikipedia",
            "cmd_wikiclear": "Clear the WikiSearch cache",
            "cmd_wikicache": "Show WikiSearch cache statistics",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)
    _CFG_TYPES = {}
    _CFG_DEFAULTS = {}
    _SUPPORTED_LANG_RE = re.compile(r"^[a-z]{2,12}$")
    _MAX_TEXT_RESPONSE = 500_000
    _MAX_IMAGE_SIZE = 5 * 1024 * 1024
    _MIN_IMAGE_SIZE = 2 * 1024

    _RESULT_CACHE_TTL = 600
    _IMAGE_CACHE_TTL = 300
    _RESULT_CACHE_MAX = 256
    _IMAGE_CACHE_MAX = 64


    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._state: dict = {}
        self._me_id = None
        self._save_task = None
        self.headers = {
            "User-Agent": "WikiSearchMod/5.0 (+https://wikipedia.org)",
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
        }
        self.timeout = aiohttp.ClientTimeout(total=6)
        self.connector = None
        self.session = None
        self._result_cache = OrderedDict()
        self._image_cache = OrderedDict()
        self._inflight_results = {}
        self._inflight_images = {}

    async def _ensure_session(self) -> None:
        if self.session is None or self.session.closed:
            self.connector = aiohttp.TCPConnector(limit=10, ttl_dns_cache=300)
            self.session = aiohttp.ClientSession(
                headers=self.headers,
                timeout=self.timeout,
                connector=self.connector,
            )

    async def on_load(self) -> None:
        await self._on_load_common()
        await self._ensure_session()

    async def on_unload(self) -> None:
        await self._cleanup_image_cache(remove_files=True)
        session = getattr(self, "session", None)
        if session and not session.closed:
            await session.close()
        await super().on_unload()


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

    def _now(self):
        return time.monotonic()

    def _result_cache_key(self, lang, query):
        return f"{lang}:{query.strip().casefold()}"

    def _image_cache_key(self, url):
        return url.strip()

    def _prune_ordered_cache(self, cache_obj, max_size):
        now = self._now()
        expired_keys = [key for key, value in cache_obj.items() if value[0] <= now]
        removed = []

        for key in expired_keys:
            removed.append(cache_obj.pop(key, None))

        while len(cache_obj) > max_size:
            _, value = cache_obj.popitem(last=False)
            removed.append(value)

        return [item for item in removed if item is not None]

    async def _cleanup_image_cache(self, remove_files=False):
        removed = self._prune_ordered_cache(self._image_cache, self._IMAGE_CACHE_MAX)
        if not remove_files:
            return

        for item in removed:
            if not item:
                continue
            _, payload = item
            path = payload.get("path") if isinstance(payload, dict) else None
            if path and os.path.isfile(path):
                try:
                    os.unlink(path)
                except OSError:
                    logger.debug("Failed to remove cached image file: %s", path)

        for _, payload in list(self._image_cache.values()):
            path = payload.get("path") if isinstance(payload, dict) else None
            if path and os.path.isfile(path):
                try:
                    os.unlink(path)
                except OSError:
                    logger.debug("Failed to remove cached image file: %s", path)

        self._image_cache.clear()

    def _get_result_cache(self, lang, query):
        key = self._result_cache_key(lang, query)
        item = self._result_cache.get(key)
        if not item:
            return None

        expires_at, payload = item
        if expires_at <= self._now():
            self._result_cache.pop(key, None)
            return None

        self._result_cache.move_to_end(key)
        return payload.copy() if isinstance(payload, dict) else payload

    def _set_result_cache(self, lang, query, payload):
        key = self._result_cache_key(lang, query)
        self._result_cache[key] = (
            self._now() + self._RESULT_CACHE_TTL,
            payload.copy() if isinstance(payload, dict) else payload,
        )
        self._result_cache.move_to_end(key)
        self._prune_ordered_cache(self._result_cache, self._RESULT_CACHE_MAX)

    def _get_image_cache(self, url):
        key = self._image_cache_key(url)
        item = self._image_cache.get(key)
        if not item:
            return None

        expires_at, payload = item
        path = payload.get("path") if isinstance(payload, dict) else None

        if expires_at <= self._now() or not path or not os.path.isfile(path):
            self._image_cache.pop(key, None)
            if path and os.path.isfile(path):
                try:
                    os.unlink(path)
                except OSError:
                    logger.debug("Failed to remove expired image file: %s", path)
            return None

        self._image_cache.move_to_end(key)
        return payload.copy()

    async def _set_image_cache(self, url, payload):
        key = self._image_cache_key(url)
        old_item = self._image_cache.pop(key, None)
        if old_item:
            _, old_payload = old_item
            old_path = old_payload.get("path") if isinstance(old_payload, dict) else None
            if old_path and old_path != payload.get("path") and os.path.isfile(old_path):
                try:
                    os.unlink(old_path)
                except OSError:
                    logger.debug("Failed to remove replaced image file: %s", old_path)

        self._image_cache[key] = (self._now() + self._IMAGE_CACHE_TTL, payload.copy())
        self._image_cache.move_to_end(key)

        removed = self._prune_ordered_cache(self._image_cache, self._IMAGE_CACHE_MAX)
        for item in removed:
            _, removed_payload = item
            removed_path = removed_payload.get("path") if isinstance(removed_payload, dict) else None
            if removed_path and os.path.isfile(removed_path):
                try:
                    os.unlink(removed_path)
                except OSError:
                    logger.debug("Failed to remove evicted image file: %s", removed_path)

    async def _request_json(self, url, params=None):
        await self._ensure_session()
        try:
            async with self.session.get(url, params=params) as resp:
                if resp.status != 200:
                    logger.debug("Wikipedia API status %s for %s", resp.status, url)
                    return None

                text = await resp.text()
                if len(text) > self._MAX_TEXT_RESPONSE:
                    logger.warning("Wikipedia response too large: %s bytes", len(text))
                    return None

                return await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            logger.debug("Request error for %s: %s", url, e)
            return None
        except Exception:
            logger.exception("Unexpected error while requesting %s", url)
            return None

    async def _search_titles(self, lang, query):
        api_url = f"https://{lang}.wikipedia.org/w/api.php"
        params = {
            "action": "query",
            "list": "search",
            "srsearch": query,
            "srlimit": 1,
            "utf8": 1,
            "format": "json",
        }
        data = await self._request_json(api_url, params)
        if not data:
            return None

        results = data.get("query", {}).get("search", [])
        if not results:
            return None

        return results[0].get("title")

    async def _get_page_summary(self, lang, title):
        api_url = f"https://{lang}.wikipedia.org/w/api.php"
        params = {
            "action": "query",
            "prop": "extracts|pageimages|info",
            "inprop": "url",
            "exintro": 1,
            "explaintext": 1,
            "redirects": 1,
            "piprop": "thumbnail",
            "pithumbsize": 640,
            "titles": title,
            "format": "json",
        }
        data = await self._request_json(api_url, params)
        if not data:
            return None

        pages = data.get("query", {}).get("pages", {})
        if not pages:
            return None

        page = next(iter(pages.values()), None)
        if not page or "missing" in page:
            return None

        page_title = page.get("title") or title
        fullurl = page.get("fullurl") or (
            f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(page_title.replace(' ', '_'))}"
        )
        extract = (page.get("extract") or "").strip()

        if not extract:
            return None

        return {
            "title": page_title,
            "extract": extract,
            "url": fullurl,
            "image": page.get("thumbnail", {}).get("source"),
        }

    async def _fetch_wiki_result(self, lang, query):
        title = await self._search_titles(lang, query)
        if not title and query != query.strip():
            title = await self._search_titles(lang, query.strip())

        if not title:
            title = query.strip()

        return await self._get_page_summary(lang, title)

    async def _search_wiki(self, lang, query):
        cached = self._get_result_cache(lang, query)
        if cached is not None:
            return cached

        key = self._result_cache_key(lang, query)
        task = self._inflight_results.get(key)

        if task is None:
            task = asyncio.create_task(self._fetch_wiki_result(lang, query))
            self._inflight_results[key] = task

        try:
            result = await task
        finally:
            self._inflight_results.pop(key, None)

        if result:
            self._set_result_cache(lang, query, result)

        return result

    async def _fetch_image_to_file(self, url):
        await self._ensure_session()
        try:
            async with self.session.get(url) as resp:
                if resp.status != 200:
                    return None

                data = await resp.read()
                if not (self._MIN_IMAGE_SIZE < len(data) < self._MAX_IMAGE_SIZE):
                    return None

                content_type = resp.headers.get("content-type", "").lower()
                ext = ".jpg"
                if "png" in content_type:
                    ext = ".png"
                elif "gif" in content_type:
                    ext = ".gif"
                elif "webp" in content_type:
                    ext = ".webp"

                with tempfile.NamedTemporaryFile(delete=False, suffix=ext, prefix="wiki_") as tmp:
                    tmp.write(data)
                    return {"path": tmp.name}
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            logger.debug("Image download error: %s", e)
        except Exception:
            logger.exception("Unexpected image download error")

        return None

    async def _download_image(self, url):
        if not url:
            return None

        cached = self._get_image_cache(url)
        if cached:
            return cached.get("path")

        key = self._image_cache_key(url)
        task = self._inflight_images.get(key)

        if task is None:
            task = asyncio.create_task(self._fetch_image_to_file(url))
            self._inflight_images[key] = task

        try:
            payload = await task
        finally:
            self._inflight_images.pop(key, None)

        if payload and payload.get("path") and os.path.isfile(payload["path"]):
            await self._set_image_cache(url, payload)
            return payload["path"]

        return None

    def _prepare_text(self, text, max_len=900):
        if not text:
            return ""

        text = html.unescape(text)
        text = re.sub(r"\s+", " ", text).strip()

        if len(text) > max_len:
            trimmed = text[:max_len]
            split_pos = max(
                trimmed.rfind(". "),
                trimmed.rfind("! "),
                trimmed.rfind("? "),
                trimmed.rfind(" "),
            )
            if split_pos > int(max_len * 0.6):
                trimmed = trimmed[:split_pos].rstrip()
            text = trimmed + "..."

        safe = html.escape(text, quote=False)
        parts = re.split(r"(?<=[.!?])\s+", safe, maxsplit=1)

        if len(parts) == 2:
            return f"<b>{parts[0]}</b> {parts[1]}"

        return safe

    def _build_caption(self, lang, result):
        article_url = result.get("url") or (
            f"https://{lang}.wikipedia.org/wiki/"
            f"{urllib.parse.quote(result['title'].replace(' ', '_'))}"
        )
        title = html.escape(result["title"], quote=False)
        image_note = "" if result.get("image") else self._s("no_image")

        link_html = (
            f"{EMOJI['link']} <a href='{html.escape(article_url, quote=True)}'>"
            "Читать полностью на Wikipedia</a>"
        )
        base_prefix = f"📖 <b>{title}</b>\n\n"
        base_suffix = f"\n\n{link_html}{image_note}"

        max_extract_len = max(120, 1024 - len(base_prefix) - len(base_suffix) - 32)
        formatted_text = self._prepare_text(result["extract"], max_len=max_extract_len)
        caption = f"{base_prefix}{formatted_text}{base_suffix}"

        if len(caption) > 1024:
            formatted_text = self._prepare_text(result["extract"], max_len=220)
            caption = f"{base_prefix}{formatted_text}{base_suffix}"

        if len(caption) > 1024:
            caption = f"{base_prefix}{link_html}{image_note}"

        return caption[:1024]

    def _parse_args(self, args, reply_text=None):
        source = args.strip() if args else (reply_text.strip() if reply_text else "")
        if not source:
            return "ru", None

        parts = source.split(maxsplit=1)
        lang = "ru"
        query = source

        if len(parts) == 2 and self._SUPPORTED_LANG_RE.fullmatch(parts[0].lower()):
            lang = parts[0].lower()
            query = parts[1].strip()

        return lang, query.strip() or None

    @command("wiki", doc_ru="[lang] <запрос/reply> — поиск информации на Wikipedia",
             doc_en="[lang] <query/reply> — search Wikipedia")
    async def cmd_wiki(self, event) -> None:
        message = self._msg(event)
        """Поиск информации на Wikipedia"""
        status_msg = None

        try:
            args = self._args_raw(message)
            reply = await message.get_reply_message()
            reply_text = reply.text if reply and getattr(reply, "text", None) else None

            lang, query = self._parse_args(args, reply_text)
            if not query:
                await self._answer(message, self._s("no_query").format(p=self._p()))
                return

            lang_names = {
                "ru": self._s("lang_ru"),
                "en": self._s("lang_en"),
            }
            lang_display = lang_names.get(lang, lang)
            safe_query = html.escape(query, quote=False)

            try:
                await message.delete()
            except Exception:
                pass

            status_msg = await self.client.send_message(
                message.chat_id,
                self._s("searching").format(lang_display, safe_query),
                parse_mode="html",
            )

            result = await self._search_wiki(lang, query)
            if not result:
                await status_msg.edit(
                    self._s("not_found").format(
                        safe_query,
                        html.escape(lang_display, quote=False),
                    ),
                    parse_mode="html",
                )
                return

            caption = self._build_caption(lang, result)

            image_path = None
            if result.get("image"):
                image_path = await self._download_image(result["image"])

            if image_path and os.path.isfile(image_path):
                await self.client.send_file(
                    message.chat_id,
                    image_path,
                    caption=caption,
                    parse_mode="html",
                    force_document=False,
                )
            else:
                await self.client.send_message(
                    message.chat_id,
                    caption,
                    parse_mode="html",
                    link_preview=False,
                )

            if status_msg:
                await status_msg.delete()

        except Exception:
            logger.exception("Critical error in wikicmd")
            error_text = self._s("error")
            try:
                if status_msg:
                    await status_msg.edit(error_text, parse_mode="html")
                else:
                    await self.client.send_message(
                        message.chat_id,
                        error_text,
                        parse_mode="html",
                    )
            except Exception:
                logger.exception("Failed to send error message")

    @command("wikiclear", doc_ru="Очистить кэш WikiSearch",
             doc_en="Clear the WikiSearch cache")
    async def cmd_wikiclear(self, event) -> None:
        message = self._msg(event)
        """Очистить кэш WikiSearch"""
        self._result_cache.clear()
        await self._cleanup_image_cache(remove_files=True)
        self._inflight_results.clear()
        self._inflight_images.clear()
        await self._answer(message, self._s("cache_cleared"))

    @command("wikicache", doc_ru="Показать статистику кэша WikiSearch",
             doc_en="Show WikiSearch cache statistics")
    async def cmd_wikicache(self, event) -> None:
        message = self._msg(event)
        """Показать статистику кэша WikiSearch"""
        self._prune_ordered_cache(self._result_cache, self._RESULT_CACHE_MAX)
        await self._cleanup_image_cache(remove_files=False)
        await self._answer(
            message,
            self._s("cache_stats").format(
                result_size=len(self._result_cache),
                result_max=self._RESULT_CACHE_MAX,
                image_size=len(self._image_cache),
                image_max=self._IMAGE_CACHE_MAX,
                inflight=len(self._inflight_results) + len(self._inflight_images),
                result_ttl=self._RESULT_CACHE_TTL,
                image_ttl=self._IMAGE_CACHE_TTL,
            ),
        )
