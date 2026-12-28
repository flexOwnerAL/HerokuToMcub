# meta developer: @Scp079Modules && ported to mcub by @rootslop
# meta banner: https://raw.githubusercontent.com/hikariatama/assets/master/FileTools.jpg
# requires: pypdf

# name: FileTools
# author: @Scp079Modules && ported to mcub by @rootslop
# version: 1.0.3
# description: Инструменты для работы с файлами: чтение текста, просмотр PDF и конвертация (нативный порт под MCUB)
"""
FileTools — нативный MCUB-fork порт файловых инструментов.

Команды (префикс свой, динамический; все — ответом на файл):
  rf   — читать текстовый файл по страницам (rich-форма, навигация)
  rpdf — просмотр PDF: картинками через pymupdf, если есть,
         иначе текстом через pypdf
  conv — конвертация: ffmpeg (картинки/аудио/видео), LibreOffice
         (документы в PDF), pandoc, текст в txt/md/html/json,
         безопасная распаковка ZIP

Сессии с TTL и лимитами размера/страниц — как в оригинале.
Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from telethon.tl.types import Message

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
    "name": "FileTools",
    "no_reply": "❌ <b>Ответь на сообщение с файлом</b>",
    "no_file": "❌ <b>В реплае нет файла</b>",
    "downloading": "⏳ <b>Скачиваю файл…</b>",
    "rendering": "⏳ <b>Обрабатываю PDF…</b>",
    "converting": "⏳ <b>Конвертирую…</b>",
    "deleted": "🗑 <b>Удалено</b>",
    "expired": "❌ Сессия устарела",
    "unsupported_pdf": "❌ <b>Это не PDF</b>",
    "empty": "❌ <b>Файл пустой</b>",
    "reply_needed": "❌ <b>Используй команду ответом на файл</b>",
    "conv_done": "✅ <b>Готово:</b> <code>{}</code>",
    "conv_fail": "❌ <b>Конвертация не удалась</b>\n<code>{}</code>",
    "deps_missing": "❌ <b>Нет доступных конвертаций</b>\n<code>{}</code>",
    "choose_conv": "✨ <b>Конвертация файла</b>\n\nВыбери формат для <code>{}</code>",
    "too_many_pages": "❌ <b>Слишком много страниц</b> (лимит 50)",
    "file_too_big": "❌ <b>Файл слишком большой</b> (лимит 80 МБ)",
    "no_pdf_engine": (
        "❌ <b>Нет движка для PDF</b>\n\n"
        "Установи:\n"
        "• <code>pip install pymupdf</code> (с картинками)\n"
        "• <code>pip install pypdf</code> (только текст)"
    ),
}
_UI_EN = {}
_apply_premium(_UI_RU)



class _SafetyLimitError(RuntimeError):
    """Отказ от обработки файла из-за превышения защитных лимитов."""


class FileTools(ModuleBase):
    name = "FileTools"
    version = "1.0.2"
    author = "@Scp079Modules && ported to mcub by @rootslop"
    description = {
        "ru": "Инструменты для работы с файлами: чтение текста, просмотр PDF и конвертация",
        "en": "File tools: text reading, PDF viewing and conversion",
    }

    _ui_texts = {
        "ru": {
            "cmd_rf": "[reply] — читать текстовый файл по страницам",
            "cmd_rpdf": "[reply] — просмотр PDF по страницам",
            "cmd_conv": "[reply] — конвертировать файл в другой формат",
        },
        "en": {
            "cmd_rf": "[reply] — read a text file page by page",
            "cmd_rpdf": "[reply] — view a PDF page by page",
            "cmd_conv": "[reply] — convert a file to another format",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)
    _CFG_TYPES = {}
    _CFG_DEFAULTS = {}
    SESSION_TTL = 50 * 60
    MAX_PDF_PAGES = 50
    MAX_FILE_SIZE = 80 * 1024 * 1024
    MAX_TEXT_FILE_SIZE = 10 * 1024 * 1024
    MAX_PDF_RENDERED_SIZE = 200 * 1024 * 1024
    MAX_SESSIONS = 30
    MAX_ZIP_FILES = 2000
    MAX_ZIP_UNPACKED = 200 * 1024 * 1024
    MAX_ZIP_RATIO = 100
    MAX_PDF_PIXELS = 25_000_000
    MAX_CONCURRENT_CONVERSIONS = 2


    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._state: dict = {}
        self._me_id = None
        self._save_task = None
        self._sessions: Dict[str, dict] = {}
        self._tmpdirs: List[str] = []
        self._cleaner_task: Optional[asyncio.Task] = None
        self._conversion_semaphore = asyncio.Semaphore(self.MAX_CONCURRENT_CONVERSIONS)
        self._session_locks: Dict[str, asyncio.Lock] = {}
        self._unloading = False

    async def on_load(self) -> None:
        await self._on_load_common()
        self._unloading = False
        self._cleaner_task = asyncio.create_task(self._session_cleaner())

    async def on_unload(self) -> None:
        """Дожидается операций с сессиями, прежде чем удалять их временные файлы."""
        self._unloading = True
        if self._cleaner_task:
            self._cleaner_task.cancel()
            try:
                await self._cleaner_task
            except asyncio.CancelledError:
                pass
            self._cleaner_task = None
        for sid in list(self._sessions):
            lock = self._session_locks.get(sid)
            if lock is not None:
                try:
                    await lock.acquire()
                except asyncio.CancelledError:
                    raise
                try:
                    self._kill_session(sid, delete_media=False)
                finally:
                    if lock.locked():
                        lock.release()
            else:
                self._kill_session(sid, delete_media=False)
        for td in list(self._tmpdirs):
            shutil.rmtree(td, ignore_errors=True)
        self._tmpdirs.clear()
        self._sessions.clear()
        self._session_locks.clear()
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

    async def _session_cleaner(self):
        """Удаляет просроченные сессии только после получения их блокировки."""
        while True:
            try:
                await asyncio.sleep(30)
                now = time.time()
                for sid in list(self._sessions):
                    lock = self._session_locks.get(sid)
                    if lock is None:
                        # Повреждённая запись реестра: удаляем только если сессия ещё существует.
                        if sid in self._sessions:
                            self._kill_session(sid)
                        continue

                    # Не проверяем lock.locked() отдельно: это создаёт race condition.
                    # Захват блокировки делает проверку и удаление атомарными относительно callback.
                    try:
                        await asyncio.wait_for(lock.acquire(), timeout=0.05)
                    except asyncio.TimeoutError:
                        continue
                    try:
                        session = self._sessions.get(sid)
                        if session and now - session.get("created", 0) > self.SESSION_TTL:
                            self._kill_session(sid)
                    finally:
                        if lock.locked():
                            lock.release()
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("session cleaner")

    def _kill_session(self, sid: str, delete_media: bool = True):
        session = self._sessions.pop(sid, None)
        self._session_locks.pop(sid, None)
        if not session:
            return
        media_id = session.get("media_msg_id")
        chat_id = session.get("chat_id")
        if delete_media and media_id and chat_id:
            try:
                asyncio.create_task(self.client.delete_messages(chat_id, [media_id]))
            except Exception:
                pass
        td = session.get("info", {}).get("tmpdir")
        if td and os.path.isdir(td):
            shutil.rmtree(td, ignore_errors=True)
            if td in self._tmpdirs:
                try:
                    self._tmpdirs.remove(td)
                except ValueError:
                    pass

    def _new_session(self, **kwargs) -> str:
        now = time.time()
        for old_sid in list(self._sessions):
            old_lock = self._session_locks.get(old_sid)
            if (not old_lock or not old_lock.locked()) and now - self._sessions[old_sid].get("created", 0) > self.SESSION_TTL:
                self._kill_session(old_sid)
        if len(self._sessions) >= self.MAX_SESSIONS:
            raise RuntimeError("Слишком много активных сессий. Закройте старые и повторите попытку.")
        sid = uuid.uuid4().hex
        kwargs["created"] = time.time()
        self._sessions[sid] = kwargs
        self._session_locks[sid] = asyncio.Lock()
        return sid

    def _cleanup_info(self, info: Optional[dict]):
        """Безопасно удаляет временные файлы, принадлежащие одной операции."""
        if not info:
            return
        td = info.get("tmpdir")
        if td and td in self._tmpdirs:
            shutil.rmtree(td, ignore_errors=True)
            try:
                self._tmpdirs.remove(td)
            except ValueError:
                pass

    def _get_session(self, sid: str) -> Optional[dict]:
        """Возвращает живую сессию; удаление просроченных выполняет cleaner под lock."""
        session = self._sessions.get(sid)
        if not session:
            return None
        if time.time() - session.get("created", 0) > self.SESSION_TTL:
            return None
        session["created"] = time.time()
        return session

    async def _acquire_session(self, sid: str, timeout: float = 0.05):
        """Неблокирующий захват сессии. Возвращает (session, lock) или None."""
        if self._unloading:
            return None
        lock = self._session_locks.get(sid)
        if lock is None:
            return None
        try:
            await asyncio.wait_for(lock.acquire(), timeout=timeout)
        except asyncio.TimeoutError:
            return None

        session = self._sessions.get(sid)
        if self._unloading or session is None:
            lock.release()
            return None
        if time.time() - session.get("created", 0) > self.SESSION_TTL:
            self._kill_session(sid)
            lock.release()
            return None

        session["created"] = time.time()
        return session, lock

    # ─────────────────── Команды ───────────────────

    @command("rf", doc_ru="[reply] — читать текстовый файл по страницам",
             doc_en="[reply] — read a text file page by page")
    async def cmd_rf(self, event) -> None:
        message = self._msg(event)
        """Читает текстовый файл из реплая и показывает его по страницам с кнопками навигации"""
        reply = await message.get_reply_message()
        if not reply:
            return await self._answer(message, self._s("reply_needed"))
        if not getattr(reply, "file", None):
            return await self._answer(message, self._s("no_file"))

        status = await self._answer(message, self._s("downloading"))
        info = None
        sid = None
        try:
            info = await self._download_reply(reply)
            if info["size"] > self.MAX_FILE_SIZE:
                self._cleanup_info(info)
                return await self._edit_msg(status, self._s("file_too_big"))

            if info["size"] > self.MAX_TEXT_FILE_SIZE:
                self._cleanup_info(info)
                return await self._edit_msg(status, "❌ <b>Текстовый файл слишком большой</b> (лимит 10 МБ)")
            text, encoding = self._read_text_file(info["path"])
            if not text.strip():
                self._cleanup_info(info)
                return await self._edit_msg(status, self._s("empty"))

            pages = self._split_text(text)
            sid = self._new_session(
                mode="text",
                info=info,
                pages=pages,
                encoding=encoding,
                current=0,
                chat_id=message.chat_id,
            )

            await self._send_form(
                message=status,
                text=self._render_text_page(sid),
                reply_markup=self._text_markup(sid),
                force_me=True,
                silent=True,
            )
        except Exception as e:
            logger.exception("RF")
            if sid:
                self._kill_session(sid)
            else:
                self._cleanup_info(info)
            await self._edit_msg(status, f"❌ <b>Ошибка</b>\n<code>{html.escape(str(e)[:450])}</code>")

    @command("rpdf", doc_ru="[reply] — просмотр PDF по страницам",
             doc_en="[reply] — view a PDF page by page")
    async def cmd_rpdf(self, event) -> None:
        message = self._msg(event)
        """Открывает PDF из реплая. Показывает страницы картинками (если есть pymupdf) или текстом"""
        reply = await message.get_reply_message()
        if not reply:
            return await self._answer(message, self._s("reply_needed"))
        if not getattr(reply, "file", None):
            return await self._answer(message, self._s("no_file"))

        status = await self._answer(message, self._s("rendering"))
        info = None
        sid = None
        try:
            info = await self._download_reply(reply)
            if info["size"] > self.MAX_FILE_SIZE:
                self._cleanup_info(info)
                return await self._edit_msg(status, self._s("file_too_big"))

            ext = info["ext"].lower()
            mime = (info.get("mime") or "").lower()
            if ext != ".pdf" and "pdf" not in mime:
                self._cleanup_info(info)
                return await self._edit_msg(status, self._s("unsupported_pdf"))
            with open(info["path"], "rb") as pdf_file:
                if pdf_file.read(5) != b"%PDF-":
                    self._cleanup_info(info)
                    return await self._edit_msg(status, self._s("unsupported_pdf"))

            result = await asyncio.get_running_loop().run_in_executor(
                None, self._process_pdf, info["path"]
            )

            if result is None:
                self._cleanup_info(info)
                return await self._edit_msg(status, self._s("no_pdf_engine"))

            mode, data = result
            if mode == "error":
                self._cleanup_info(info)
                if "50 страниц" in data:
                    return await self._edit_msg(status, self._s("too_many_pages"))
                return await self._edit_msg(status, f"❌ <b>PDF не обработан</b>\n<code>{html.escape(str(data)[:400])}</code>")
            chat_id = message.chat_id

            if mode == "image":
                if len(data) > self.MAX_PDF_PAGES:
                    self._cleanup_info(info)
                    return await self._edit_msg(status, self._s("too_many_pages"))

                first_msg = await self.client.send_file(
                    chat_id,
                    data[0],
                    caption=self._pdf_simple_caption(info["name"], 1, len(data), info["size"]),
                    parse_mode="html",
                )

                sid = self._new_session(
                    mode="pdf",
                    info=info,
                    images=data,
                    current=0,
                    chat_id=chat_id,
                    media_msg_id=first_msg.id,
                )

                await self._send_form(
                    message=status,
                    text=f"📕 <b>{html.escape(info['name'])}</b>\nСтраница <b>1/{len(data)}</b>",
                    reply_markup=self._pdf_markup(sid),
                    force_me=True,
                    silent=True,
                )
            else:
                pages = data
                if not any(p.strip() for p in pages):
                    self._cleanup_info(info)
                    return await self._edit_msg(status, self._s("empty"))

                sid = self._new_session(
                    mode="text",
                    info=info,
                    pages=pages,
                    encoding="pdf-text",
                    current=0,
                    chat_id=chat_id,
                )

                await self._send_form(
                    message=status,
                    text=self._render_text_page(sid),
                    reply_markup=self._text_markup(sid),
                    force_me=True,
                    silent=True,
                )

        except Exception as e:
            logger.exception("RPDF")
            if sid:
                self._kill_session(sid)
            else:
                self._cleanup_info(info)
            await self._edit_msg(status, f"❌ <b>Ошибка PDF</b>\n<code>{html.escape(str(e)[:500])}</code>")

    @command("conv", doc_ru="[reply] — конвертировать файл в другой формат",
             doc_en="[reply] — convert a file to another format")
    async def cmd_conv(self, event) -> None:
        message = self._msg(event)
        """Конвертирует файл из реплая (документы, картинки, аудио, видео, архивы)"""
        reply = await message.get_reply_message()
        if not reply:
            return await self._answer(message, self._s("reply_needed"))
        if not getattr(reply, "file", None):
            return await self._answer(message, self._s("no_file"))

        status = await self._answer(message, self._s("downloading"))
        info = None
        sid = None
        try:
            info = await self._download_reply(reply)
            if info["size"] > self.MAX_FILE_SIZE:
                self._cleanup_info(info)
                return await self._edit_msg(status, self._s("file_too_big"))

            options = self._detect_conversions(info)
            if not options:
                self._cleanup_info(info)
                return await self._edit_msg(status, 
                    self._s("deps_missing").format("для этого типа файла нет конвертаций")
                )

            sid = self._new_session(
                mode="conv",
                info=info,
                options=options,
                chat_id=message.chat_id,
            )

            await self._send_form(
                message=status,
                text=self._s("choose_conv").format(html.escape(info["name"]))
                     + "\n\n" + self._conv_info_text(sid),
                reply_markup=self._conv_markup(sid),
                force_me=True,
                silent=True,
            )
        except Exception as e:
            logger.exception("CONV")
            if sid:
                self._kill_session(sid)
            else:
                self._cleanup_info(info)
            await self._edit_msg(status, f"❌ <b>Ошибка</b>\n<code>{html.escape(str(e)[:450])}</code>")

    # ─────────────────── Callbacks ───────────────────

    async def _close(self, call, sid: str):
        acquired = await self._acquire_session(sid)
        if not acquired:
            if sid not in self._sessions:
                return await self._cb_answer(call, self._s("expired"), show_alert=True)
            return await self._cb_answer(call, "Сначала дождитесь завершения операции", show_alert=True)
        session, lock = acquired
        try:
            # Удаляем запись и временные данные, пока эксклюзивная блокировка удерживается.
            self._kill_session(sid)
        finally:
            if lock.locked():
                lock.release()
        try:
            await self._cb_delete_call(call)
        except Exception:
            try:
                await self._edit_form(call, self._s("deleted"))
            except Exception:
                pass

    async def _text_nav(self, call, sid: str, delta: int):
        acquired = await self._acquire_session(sid)
        if not acquired:
            if sid not in self._sessions:
                return await self._cb_answer(call, self._s("expired"), show_alert=True)
            return await self._cb_answer(call, "Дождитесь завершения текущей операции", show_alert=True)
        session, lock = acquired
        try:
            total = len(session["pages"])
            session["current"] = (session["current"] + delta) % total
            await self._edit_form(call, 
                text=self._render_text_page(sid),
                reply_markup=self._text_markup(sid),
            )
        finally:
            if lock.locked():
                lock.release()

    async def _pdf_nav(self, call, sid: str, delta: int):
        acquired = await self._acquire_session(sid)
        if not acquired:
            if sid not in self._sessions:
                return await self._cb_answer(call, self._s("expired"), show_alert=True)
            return await self._cb_answer(call, "Дождитесь завершения текущей операции", show_alert=True)
        session, lock = acquired
        try:
            total = len(session["images"])
            next_index = (session["current"] + delta) % total
            path = session["images"][next_index]
            chat_id = session["chat_id"]

            # Сначала отправляем новую страницу; старую удаляем только после успеха.
            new_msg = await self.client.send_file(
                chat_id,
                path,
                caption=self._pdf_simple_caption(
                    session["info"]["name"], next_index + 1, total, session["info"]["size"]
                ),
                parse_mode="html",
            )
            old_id = session.get("media_msg_id")
            session["current"] = next_index
            session["media_msg_id"] = new_msg.id
            if old_id:
                try:
                    await self.client.delete_messages(chat_id, [old_id])
                except Exception:
                    logger.warning("Не удалось удалить предыдущую страницу PDF: %s", old_id)

            await self._edit_form(call, 
                text=f"📕 <b>{html.escape(session['info']['name'])}</b>\nСтраница <b>{next_index + 1}/{total}</b>",
                reply_markup=self._pdf_markup(sid),
            )
        finally:
            if lock.locked():
                lock.release()

    async def _show_info(self, call, sid: str):
        session = self._get_session(sid)
        if not session:
            return await self._cb_answer(call, self._s("expired"), show_alert=True)
        await self._cb_answer(call, self._short_info(session), show_alert=True)

    async def _do_convert(self, call, sid: str, target: str):
        acquired = await self._acquire_session(sid)
        if not acquired:
            if sid not in self._sessions:
                return await self._cb_answer(call, self._s("expired"), show_alert=True)
            return await self._cb_answer(call, "Операция уже выполняется", show_alert=True)
        session, lock = acquired
        try:
            allowed_targets = {item.get("to") for item in session.get("options", [])}
            if target not in allowed_targets:
                return await self._cb_answer(call, "Недопустимый формат конвертации", show_alert=True)

            await self._edit_form(call, self._s("converting"))
            async with self._conversion_semaphore:
                out_path = await asyncio.get_running_loop().run_in_executor(
                    None, self._convert_file, session["info"], target
                )

            # Lock удерживается до отправки результата: close/cleaner не удалят tmpdir раньше.
            if self._sessions.get(sid) is not session:
                raise RuntimeError("Сессия была закрыта")
            chat_id = session.get("chat_id") or self._call_chat_id(call)
            await self.client.send_file(
                chat_id,
                out_path,
                reply_to=session["info"].get("reply_id"),
                caption=self._s("conv_done").format(
                    html.escape(os.path.basename(out_path))
                ),
                parse_mode="html",
            )
            await self._edit_form(call, 
                self._s("choose_conv").format(html.escape(session["info"]["name"]))
                + "\n\n" + self._conv_info_text(sid),
                reply_markup=self._conv_markup(sid),
            )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.exception("Convert failed")
            if self._sessions.get(sid) is session:
                try:
                    await self._edit_form(call, 
                        self._s("conv_fail").format(html.escape(str(e)[:550])),
                        reply_markup=self._conv_markup(sid),
                    )
                except Exception:
                    logger.debug("Не удалось обновить сообщение после ошибки конвертации", exc_info=True)
            else:
                try:
                    await self._edit_form(call, self._s("expired"))
                except Exception:
                    pass
        finally:
            if lock.locked():
                lock.release()

    # ─────────────────── Markup ───────────────────

    def _text_markup(self, sid: str):
        s = self._sessions[sid]
        total = len(s["pages"])
        rows = []
        if total > 1:
            rows.append([
                {"text": "◀️", "callback": self._text_nav, "args": (sid, -1)},
                {"text": f"{s['current']+1}/{total}", "callback": self._show_info, "args": (sid,)},
                {"text": "▶️", "callback": self._text_nav, "args": (sid, 1)},
            ])
        rows.append([
            {"text": "ℹ️", "callback": self._show_info, "args": (sid,)},
            {"text": "🗑", "callback": self._close, "args": (sid,)},
        ])
        return rows

    def _pdf_markup(self, sid: str):
        s = self._sessions[sid]
        total = len(s["images"])
        rows = []
        if total > 1:
            rows.append([
                {"text": "◀️", "callback": self._pdf_nav, "args": (sid, -1)},
                {"text": f"{s['current']+1}/{total}", "callback": self._show_info, "args": (sid,)},
                {"text": "▶️", "callback": self._pdf_nav, "args": (sid, 1)},
            ])
        rows.append([
            {"text": "ℹ️", "callback": self._show_info, "args": (sid,)},
            {"text": "🗑", "callback": self._close, "args": (sid,)},
        ])
        return rows

    def _conv_markup(self, sid: str):
        s = self._sessions[sid]
        rows = []
        row = []
        for opt in s["options"]:
            row.append({
                "text": f"🔄 {opt['to'].upper()}",
                "callback": self._do_convert,
                "args": (sid, opt["to"]),
            })
            if len(row) == 2:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        rows.append([{"text": "ℹ️", "callback": self._show_info, "args": (sid,)}])
        rows.append([{"text": "🗑 Закрыть", "callback": self._close, "args": (sid,)}])
        return rows

    # ─────────────────── Helpers ───────────────────

    async def _download_reply(self, reply) -> dict:
        """Скачивает файл в изолированную временную директорию с проверками размера."""
        media = getattr(reply, "file", None)
        declared_size = getattr(media, "size", None)
        if declared_size is not None:
            try:
                if int(declared_size) > self.MAX_FILE_SIZE:
                    raise ValueError("Файл слишком большой (лимит 80 МБ)")
            except (TypeError, ValueError):
                if isinstance(declared_size, (int, float)) and declared_size > self.MAX_FILE_SIZE:
                    raise ValueError("Файл слишком большой (лимит 80 МБ)")

        td = tempfile.mkdtemp(prefix="ft_")
        self._tmpdirs.append(td)
        try:
            downloaded = await reply.download_media(file=td)
            if not downloaded:
                raise RuntimeError("Telegram не вернул путь к скачанному файлу")
            path = os.path.realpath(str(downloaded))
            root = os.path.realpath(td)
            if os.path.commonpath((root, path)) != root:
                raise RuntimeError("Некорректный путь загруженного файла")
            if not os.path.isfile(path):
                raise RuntimeError("Скачанный файл не найден")

            size = os.path.getsize(path)
            if size <= 0:
                raise ValueError("Файл пустой")
            if size > self.MAX_FILE_SIZE:
                raise ValueError("Файл слишком большой (лимит 80 МБ)")

            original_name = os.path.basename(path)
            # Убираем управляющие символы и опасные разделители из отображаемого имени.
            name = "".join(ch for ch in original_name if ch.isprintable() and ch not in "\\/")[:180] or "file"
            ext = Path(name).suffix[:16]
            mime = (
                getattr(media, "mime_type", None)
                or mimetypes.guess_type(name)[0]
                or "application/octet-stream"
            )
            return {
                "path": path,
                "name": name,
                "ext": ext,
                "mime": str(mime)[:128],
                "size": size,
                "reply_id": getattr(reply, "id", None),
                "tmpdir": td,
            }
        except Exception:
            self._cleanup_info({"tmpdir": td})
            raise

    def _safe_extract_zip(self, src: str, destination: str):
        """Распаковка ZIP с защитой от path traversal, symlink и ZIP-бомб."""
        root = Path(destination).resolve()
        os.makedirs(root, exist_ok=True)
        total_size = 0
        entries = []

        with zipfile.ZipFile(src, "r") as archive:
            infos = archive.infolist()
            if len(infos) > self.MAX_ZIP_FILES:
                raise RuntimeError("В архиве слишком много файлов")

            for info in infos:
                name = info.filename.replace("\\", "/")
                member = Path(name)
                if (not name or not member.parts or name.startswith("/") or member.is_absolute()
                        or ".." in member.parts or ":" in member.parts[0]):
                    raise RuntimeError("Архив содержит небезопасный путь")
                mode = (info.external_attr >> 16) & 0xFFFF
                if (mode & 0o170000) == 0o120000:
                    raise RuntimeError("Символические ссылки в ZIP запрещены")
                if info.flag_bits & 0x1:
                    raise RuntimeError("Зашифрованные ZIP-файлы не поддерживаются")
                total_size += info.file_size
                if total_size > self.MAX_ZIP_UNPACKED:
                    raise RuntimeError("Распакованный архив превышает лимит 200 МБ")
                if info.file_size and info.compress_size == 0:
                    raise RuntimeError("Подозрительная степень сжатия в ZIP")
                if info.compress_size and info.file_size / info.compress_size > self.MAX_ZIP_RATIO:
                    raise RuntimeError("Подозрительная степень сжатия в ZIP")
                target = (root / member).resolve()
                if os.path.commonpath((str(root), str(target))) != str(root):
                    raise RuntimeError("Архив пытается записать файл за пределами папки")
                entries.append((info, target))

            actual_total = 0
            for info, target in entries:
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                written = 0
                with archive.open(info, "r") as source, open(target, "xb") as output:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        actual_total += len(chunk)
                        if written > info.file_size or actual_total > self.MAX_ZIP_UNPACKED:
                            raise RuntimeError("Некорректный или слишком большой ZIP-архив")
                        output.write(chunk)

    def _read_text_file(self, path: str) -> Tuple[str, str]:
        with open(path, "rb") as f:
            raw = f.read()
        if not raw:
            return "", "unknown"
        for enc in ("utf-8", "utf-16", "utf-16-le", "utf-16-be", "cp1251", "latin-1"):
            try:
                text = raw.decode(enc)
                if "\x00" not in text[:2500]:
                    return text, enc
            except Exception:
                continue
        try:
            import chardet
            guess = chardet.detect(raw).get("encoding")
            if guess:
                return raw.decode(guess, errors="replace"), guess
        except Exception:
            pass
        if b"\x00" in raw[:4096]:
            raise ValueError("Бинарный файл")
        return raw.decode("utf-8", errors="replace"), "utf-8?"

    def _split_text(self, text: str, limit: int = 3500) -> List[str]:
        text = text.replace("\r\n", "\n")
        chunks, cur = [], ""
        for line in text.split("\n"):
            if len(cur) + len(line) + 1 > limit:
                if cur:
                    chunks.append(cur)
                    cur = ""
                while len(line) > limit:
                    chunks.append(line[:limit])
                    line = line[limit:]
            cur += ("\n" if cur else "") + line
        if cur:
            chunks.append(cur)
        return chunks or [text[:limit]]

    def _render_text_page(self, sid: str) -> str:
        s = self._sessions[sid]
        idx = s["current"]
        total = len(s["pages"])
        info = s["info"]

        header = (
            f"📄 <b>{html.escape(info['name'])}</b>\n"
            f"╭ <b>Размер:</b> <code>{self._human(info['size'])}</code>\n"
            f"├ <b>Тип:</b> <code>{html.escape(info['mime'])}</code>\n"
            f"├ <b>Кодировка:</b> <code>{html.escape(s.get('encoding', '?'))}</code>\n"
            f"╰ <b>Страница:</b> <code>{idx + 1}/{total}</code>\n\n"
        )
        return header + f"<pre>{html.escape(s['pages'][idx])}</pre>"

    def _pdf_simple_caption(self, name: str, current: int, total: int, size: int = 0) -> str:
        size_str = f" • {self._human(size)}" if size else ""
        return f"📕 <b>{html.escape(name)}</b>\nСтраница {current}/{total}{size_str}"

    def _conv_info_text(self, sid: str) -> str:
        s = self._sessions[sid]
        info = s["info"]
        lines = [
            f"📦 <b>Файл:</b> <code>{html.escape(info['name'])}</code>",
            f"🧩 <b>Тип:</b> <code>{html.escape(info['mime'])}</code>",
            f"⚖️ <b>Размер:</b> <code>{self._human(info['size'])}</code>",
            "",
            "<b>Доступные конвертации:</b>",
        ]
        for o in s["options"]:
            lines.append(f"• <code>{o['to']}</code> — {o['label']}")
        return "\n".join(lines)

    def _short_info(self, session: dict) -> str:
        info = session["info"]
        parts = [
            f"Файл: {html.escape(info['name'])}",
            f"Размер: {self._human(info['size'])}",
            f"Тип: {html.escape(info['mime'])}",
            f"Расширение: {html.escape(info['ext'] or '—')}",
        ]

        if session["mode"] == "text":
            parts += [
                f"Кодировка: {html.escape(session.get('encoding', '?'))}",
                f"Страниц: {len(session['pages'])}",
                f"Текущая страница: {session['current'] + 1}",
            ]
        elif session["mode"] == "pdf":
            parts += [
                f"Страниц PDF: {len(session['images'])}",
                f"Текущая страница: {session['current'] + 1}",
            ]
        elif session["mode"] == "conv":
            parts.append("Доступные конвертации:")
            for o in session.get("options", [])[:8]:
                parts.append(f"  → {o['to']}")

        return "\n".join(parts)[:3900]

    def _human(self, size: int) -> str:
        """Правильный человекочитаемый размер"""
        if size < 0:
            size = 0
        if size < 1024:
            return f"{size} B"
        for unit in ("KB", "MB", "GB", "TB"):
            size /= 1024.0
            if size < 1024.0 or unit == "TB":
                if size < 10:
                    return f"{size:.2f} {unit}"
                return f"{size:.1f} {unit}"
        return f"{size:.1f} PB"

    def _process_pdf(self, path: str):
        """Возвращает ("image", [paths]), ("text", [pages]), error или None."""
        doc = None
        try:
            import fitz
            doc = fitz.open(path)
            if doc.page_count > self.MAX_PDF_PAGES:
                doc.close()
                raise _SafetyLimitError("PDF содержит больше 50 страниц")
            images = []
            rendered_size = 0
            mat = fitz.Matrix(1.2, 1.2)
            for i, page in enumerate(doc):
                rect = page.rect
                estimated_pixels = int(rect.width * 1.2) * int(rect.height * 1.2)
                if estimated_pixels > self.MAX_PDF_PIXELS:
                    raise _SafetyLimitError("Страница PDF слишком большая для безопасного рендеринга")
                pix = page.get_pixmap(matrix=mat, alpha=False)
                out = os.path.join(os.path.dirname(path), f"p_{i+1:03d}.jpg")
                pix.save(out, output="jpeg", jpg_quality=80)
                rendered_size += os.path.getsize(out)
                if rendered_size > self.MAX_PDF_RENDERED_SIZE:
                    raise _SafetyLimitError("Общий размер изображений PDF превышает лимит 200 МБ")
                images.append(out)
            doc.close()
            doc = None
            if images:
                return "image", images
        except _SafetyLimitError as e:
            if doc is not None:
                doc.close()
            logger.warning("PDF rejected by safety limits: %s", e)
            return "error", str(e)
        except Exception as e:
            if doc is not None:
                try:
                    doc.close()
                except Exception:
                    pass
            logger.debug(f"fitz failed: {e}")

        try:
            from pypdf import PdfReader
            reader = PdfReader(path, strict=True)
            if len(reader.pages) > self.MAX_PDF_PAGES:
                raise _SafetyLimitError("PDF содержит больше 50 страниц")
            pages = []
            extracted_chars = 0
            for page in reader.pages:
                text = (page.extract_text() or "").strip()
                extracted_chars += len(text)
                if extracted_chars > 2_000_000:
                    raise _SafetyLimitError("В PDF слишком много извлекаемого текста")
                pages.append(text or "(пустая страница)")
            if pages:
                return "text", pages
        except _SafetyLimitError as e:
            logger.warning("PDF rejected by safety limits: %s", e)
            return "error", str(e)
        except Exception as e:
            logger.debug(f"pypdf failed: {e}")

        return None

    def _detect_conversions(self, info: dict) -> List[dict]:
        ext = info["ext"].lower().lstrip(".")
        has_ffmpeg = bool(shutil.which("ffmpeg"))
        has_soffice = bool(shutil.which("soffice") or shutil.which("libreoffice"))
        has_pandoc = bool(shutil.which("pandoc"))

        options = []
        office = {"doc", "docx", "odt", "rtf", "ppt", "pptx", "odp", "xls", "xlsx", "ods"}
        textish = {"txt", "md", "json", "xml", "html", "htm", "css", "js", "py", "java", "c", "cpp", "go", "rs", "sh", "php", "sql", "csv", "log", "yaml", "yml"}
        image = {"png", "jpg", "jpeg", "webp", "bmp", "tiff", "gif"}
        audio = {"mp3", "wav", "ogg", "flac", "m4a", "aac"}
        video = {"mp4", "mkv", "avi", "mov", "webm", "flv"}

        if ext in office and has_soffice:
            options.append({"to": "pdf", "label": "→ PDF", "engine": "soffice"})
        if ext in {"docx", "odt", "md", "html", "txt"} and has_pandoc:
            for to in ("html", "md", "txt", "docx"):
                if to != ext:
                    options.append({"to": to, "label": "Pandoc", "engine": "pandoc"})
        if ext in image and has_ffmpeg:
            for to in ("png", "jpg", "webp"):
                if to != ext:
                    options.append({"to": to, "label": "Картинка", "engine": "ffmpeg"})
        if ext in audio and has_ffmpeg:
            for to in ("mp3", "wav", "ogg", "flac"):
                if to != ext:
                    options.append({"to": to, "label": "Аудио", "engine": "ffmpeg"})
        if ext in video and has_ffmpeg:
            for to in ("mp4", "mkv", "webm", "mp3", "gif"):
                if to != ext:
                    options.append({"to": to, "label": "Видео", "engine": "ffmpeg"})
        if ext in textish:
            for to in ("txt", "md", "html", "json"):
                if to != ext:
                    options.append({"to": to, "label": "Текст", "engine": "builtin"})
        if ext == "zip":
            options.append({"to": "unzip", "label": "Распаковать", "engine": "unzip"})

        seen = set()
        uniq = []
        for o in options:
            key = (o["to"], o["engine"])
            if key not in seen:
                seen.add(key)
                uniq.append(o)
        return uniq[:14]

    def _convert_file(self, info: dict, target: str) -> str:
        src = info["path"]
        ext = info["ext"].lower().lstrip(".")
        out_dir = info["tmpdir"]
        stem = Path(src).stem

        if target == "pdf":
            soffice = shutil.which("soffice") or shutil.which("libreoffice")
            if not soffice:
                raise RuntimeError("LibreOffice не найден")
            proc = subprocess.run(
                [soffice, "--headless", "--norestore", "--nodefault", "--nolockcheck", "--convert-to", "pdf", "--outdir", out_dir, src],
                capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL
            )
            if proc.returncode != 0:
                raise RuntimeError((proc.stderr or proc.stdout or "ошибка")[:700])
            out = os.path.join(out_dir, stem + ".pdf")
            if not os.path.isfile(out) or os.path.getsize(out) <= 0:
                raise RuntimeError("PDF не создан или пуст")
            if os.path.getsize(out) > self.MAX_FILE_SIZE * 4:
                raise RuntimeError("Результат конвертации превышает допустимый размер")
            return out

        if shutil.which("pandoc") and target in {"html", "md", "txt", "docx"}:
            out = os.path.join(out_dir, f"{stem}.{target}")
            proc = subprocess.run(["pandoc", src, "-o", out], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
            if proc.returncode != 0:
                raise RuntimeError((proc.stderr or proc.stdout or "pandoc")[:700])
            if not os.path.isfile(out) or os.path.getsize(out) <= 0:
                raise RuntimeError("Pandoc не создал результат")
            if os.path.getsize(out) > self.MAX_FILE_SIZE * 4:
                raise RuntimeError("Результат конвертации превышает допустимый размер")
            return out

        if shutil.which("ffmpeg") and target in {
            "png", "jpg", "webp", "mp3", "wav", "ogg", "flac", "mp4", "mkv", "webm", "gif"
        }:
            out = os.path.join(out_dir, f"{stem}.{target}")
            cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-threads", "2", "-max_pixels", "25000000", "-i", src]
            if target in {"mp3", "wav", "ogg", "flac"}:
                cmd += ["-vn"]
            if target == "gif":
                cmd += ["-vf", "fps=8,scale=480:-1:flags=lanczos"]
            cmd += ["-fs", str(self.MAX_FILE_SIZE * 4), out]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)
            if proc.returncode != 0:
                raise RuntimeError((proc.stderr or proc.stdout or "ffmpeg")[:700])
            if not os.path.isfile(out) or os.path.getsize(out) <= 0:
                raise RuntimeError("FFmpeg не создал результат")
            if os.path.getsize(out) > self.MAX_FILE_SIZE * 4:
                raise RuntimeError("Результат конвертации превышает допустимый размер")
            return out

        if target in {"txt", "md", "html", "json"}:
            text, _ = self._read_text_file(src)
            out = os.path.join(out_dir, f"{stem}.{target}")
            with open(out, "w", encoding="utf-8") as f:
                if target == "json":
                    json.dump({"name": info["name"], "content": text}, f, ensure_ascii=False, indent=2)
                elif target == "html":
                    f.write(f"<html><body><pre>{html.escape(text)}</pre></body></html>")
                elif target == "md":
                    f.write("```\n" + text + "\n```")
                else:
                    f.write(text)
            if os.path.getsize(out) > self.MAX_FILE_SIZE * 4:
                os.remove(out)
                raise RuntimeError("Результат конвертации превышает допустимый размер")
            return out

        if target == "unzip" and ext == "zip":
            folder = os.path.join(out_dir, stem + "_out_" + uuid.uuid4().hex[:8])
            os.makedirs(folder, exist_ok=True)
            try:
                self._safe_extract_zip(src, folder)
            except Exception:
                shutil.rmtree(folder, ignore_errors=True)
                raise
            zip_out = os.path.join(out_dir, stem + "_extracted.zip")
            with zipfile.ZipFile(zip_out, "w", zipfile.ZIP_DEFLATED) as zout:
                for root, _, files in os.walk(folder):
                    for file in files:
                        fp = os.path.join(root, file)
                        zout.write(fp, os.path.relpath(fp, folder))
            if not os.path.isfile(zip_out) or os.path.getsize(zip_out) > self.MAX_FILE_SIZE * 4:
                raise RuntimeError("Результат распаковки слишком большой")
            return zip_out

        raise RuntimeError(f"Конвертация в {target} недоступна")
