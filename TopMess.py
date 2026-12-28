# meta developer: @Scp079Modules && ported to mcub by @rootslop
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/TopMess_banner.jpeg
# requires: matplotlib numpy
# License: MIT - You can modify this file but must keep author credit

# name: TopMess
# author: @Scp079Modules && ported to mcub by @rootslop
# version: 2.0.3
# description: Топ пользователей чата по количеству сообщений с графиком (нативный порт под MCUB)
"""
TopMess — нативный MCUB-fork порт модуля топа сообщений.

Команды (префикс свой, динамический):
  top [12h|1d|7d|2w|1m|1y] — топ пользователей чата (без аргументов
      за всё время; русские ч/д/н/м/г тоже принимаются);
  chatcfg — меню настроек топа для текущего чата (rich-форма);
  topcfg — глобальное меню настроек;
  blockuser [реплай/@username/ID] [-c] — в чёрный список топа
      (-c — только в этом чате);
  unblockuser [реплай/@username/ID|all] [-c] — убрать из чёрного
      списка;
  blocklist — показать чёрный список.

Фильтры типов сообщений (все/фото/видео/голосовые/кружочки/GIF/
файлы/аудио/ссылки), отображение имени (username/полное/оба),
настройки отдельно по чатам (db модуля), график matplotlib.

Конфиг (все значения строками, как принято в MCUB):
  active_filters — фильтры через запятую, напр. "all" или
      "photo,video";
  name_display — username / fullname / both;
  top_limit — сколько пользователей в топе (1-50);
  blocked_users — ID через запятую.

matplotlib/numpy импортируются лениво: без них модуль грузится,
топ отдаётся текстом без графика.

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import io
import json
import logging
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from telethon.errors import FloodWaitError
from telethon.tl.functions.messages import SearchRequest
from telethon.tl.types import (
    InputMessagesFilterDocument,
    InputMessagesFilterEmpty,
    InputMessagesFilterGif,
    InputMessagesFilterMusic,
    InputMessagesFilterPhotos,
    InputMessagesFilterRoundVideo,
    InputMessagesFilterUrl,
    InputMessagesFilterVideo,
    InputMessagesFilterVoice,
    PeerChannel,
    PeerChat,
    PeerUser,
)

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import ConfigValue, ModuleConfig, String

logger = logging.getLogger(__name__)


def _ce(emoji_id: str, char: str) -> str:
    """Премиум-эмодзи в href-форме (реальные ID)."""
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


# ID 💬/🕒 — из оригинала, остальные — Material Expressive.
EMOJI = {
    "chat": _ce("5323538339062628165", "💬"),
    "clock": _ce("5780543148782522693", "🕒"),
    "check": _ce("5118861066981344121", "✅"),
    "warning": _ce("5348171325124943057", "🔺"),
    "error": _ce("5352826511328061481", "✖️"),
    "settings": _ce("5348038425951904524", "🎚️"),
    "shield": _ce("5350363386238512939", "🔘"),
    "link": _ce("5352830479877843657", "🌐"),
    "folder": _ce("5352954217885639975", "💭"),
    "sparkle": _ce("5352775628850505976", "💫"),
}
# Rich-форма игнорирует href, там нужен tg-emoji внутри ссылки.
_HREF_EMOJI_RE = re.compile(
    r'<a\s+href=["\']tg://emoji\?id=(\d+)["\']\s*>(.*?)</a>', re.S)


def _rich_emoji(text: str) -> str:
    return _HREF_EMOJI_RE.sub(
        lambda m: (f'<a href="tg://emoji?id={m.group(1)}">'
                   f'<tg-emoji emoji-id="{m.group(1)}">{m.group(2)}</tg-emoji></a>'),
        text or "")


FILTER_TYPES = {
    "all": ("💬 Все сообщения", InputMessagesFilterEmpty),
    "photo": ("🖼 Фото", InputMessagesFilterPhotos),
    "video": ("🎬 Видео", InputMessagesFilterVideo),
    "voice": ("🎤 Голосовые", InputMessagesFilterVoice),
    "round": ("⏺ Кружочки", InputMessagesFilterRoundVideo),
    "gif": ("👾 GIF", InputMessagesFilterGif),
    "document": ("📄 Файлы", InputMessagesFilterDocument),
    "music": ("🎵 Аудио", InputMessagesFilterMusic),
    "url": ("🔗 Ссылки", InputMessagesFilterUrl),
}

NAME_MODES = {
    "username": "Только username",
    "fullname": "Только фулл имя",
    "both": "Оба сразу",
}

TIME_RE = re.compile(r"^(\d+)([hdwmyчднмг])$", re.IGNORECASE)


class TopMess(ModuleBase):
    name = "TopMess"
    version = "2.0.2"
    author = "@Scp079Modules && ported to mcub by @rootslop"
    description = {
        "ru": "Топ пользователей чата по количеству сообщений с графиком",
        "en": "Top chat users by message count with a chart",
    }

    # MCUB-конфиг: всё строками, списки — через запятую, парсим сами.
    config = ModuleConfig(
        ConfigValue(
            "active_filters", "all",
            description="Глобальные фильтры типов сообщений через запятую: all, photo, video, voice, round, gif, document, music, url",
            validator=String()),
        ConfigValue(
            "name_display", "username",
            description="Отображение имени: username, fullname или both",
            validator=String()),
        ConfigValue(
            "top_limit", "20",
            description="Максимум пользователей в топе (1-50)",
            validator=String()),
        ConfigValue(
            "blocked_users", "",
            description="Глобальный чёрный список: ID пользователей через запятую",
            validator=String()),
    )

    _ui_texts = {
        "ru": {
            "cmd_top": "[12h|1d|7d|2w|1m|1y] — топ пользователей чата (без аргументов — за всё время)",
            "cmd_chatcfg": "Меню настроек топа для текущего чата",
            "cmd_topcfg": "Глобальное меню настроек топа",
            "cmd_blockuser": "[реплай/@username/ID] [-c] — добавить в чёрный список топа (-c — только этот чат)",
            "cmd_unblockuser": "[реплай/@username/ID|all] [-c] — убрать из чёрного списка топа",
            "cmd_blocklist": "Показать чёрный список топа",
        },
        "en": {
            "cmd_top": "[12h|1d|7d|2w|1m|1y] — top users in the chat (no args = all time)",
            "cmd_chatcfg": "Top settings menu for the current chat",
            "cmd_topcfg": "Global top settings menu",
            "cmd_blockuser": "[reply/@username/ID] [-c] — add to the top blocklist (-c = this chat only)",
            "cmd_unblockuser": "[reply/@username/ID|all] [-c] — remove from the top blocklist",
            "cmd_blocklist": "Show the top blocklist",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._chat_configs: dict[str, dict] = {}
        self._me_id = None

    # ---------- helpers ----------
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

    def _args(self, event) -> str:
        try:
            return (self.args_raw(event) or "").strip()
        except Exception:
            message = event if isinstance(getattr(event, "message", None), (str, type(None))) else event.message
            raw = (getattr(event, "raw_text", None)
                   or getattr(message, "raw_text", "") or "")
            parts = str(raw).split(maxsplit=1)
            return parts[1].strip() if len(parts) > 1 else ""

    async def _answer(self, event, text: str) -> None:
        try:
            await self.edit(event, text, as_html=True)
        except Exception as e:
            if "MessageNotModified" not in type(e).__name__:
                logger.debug("TopMess edit failed: %s", e)

    def _cfg(self, key: str) -> str:
        try:
            return str(self.config.get(key) or "").strip()
        except Exception:
            return ""

    async def _set_config(self, key: str, value: str) -> None:
        try:
            self.config[key] = value
        except Exception:
            pass
        try:
            clean = {k: v for k, v in self.config.to_dict().items()
                     if v is not None}
            await self.kernel.save_module_config(self.name, clean)
        except Exception:
            pass

    def _cfg_filters(self) -> list:
        raw = self._cfg("active_filters").replace(";", ",").replace(" ", ",")
        filters = [f.strip().lower() for f in raw.split(",")
                   if f.strip().lower() in FILTER_TYPES]
        return filters or ["all"]

    def _cfg_name_mode(self) -> str:
        mode = self._cfg("name_display").lower()
        return mode if mode in NAME_MODES else "username"

    def _cfg_top_limit(self) -> int:
        try:
            return max(1, min(50, int(float(self._cfg("top_limit")))))
        except (TypeError, ValueError):
            return 20

    def _cfg_blocked(self) -> list:
        ids = []
        for part in self._cfg("blocked_users").replace(";", ",").split(","):
            part = part.strip()
            if part.lstrip("-").isdigit():
                ids.append(int(part))
        return ids

    def _ui(self) -> dict:
        return {
            "top": "Топ пользователей по количеству сообщений",
            "topchat": f"{EMOJI['chat']} <b>Топ пользователей в</b>",
            "msgcount": "Количество сообщений",
            "loading": f"{EMOJI['clock']} <b>Подсчет сообщений начался, пожалуйста подождите...</b>",
            "loading_progress": f"{EMOJI['clock']} <b>Подсчет сообщений... ({{done}}/{{total}})</b>",
            "private_chat": f"{EMOJI['chat']} <b>Количество сообщений в личном чате с</b>",
            "user_blocked": f"{EMOJI['shield']} <b>Пользователь</b> <code>{{uid}}</code> <b>добавлен в чёрный список.</b>",
            "already_blocked": f"{EMOJI['warning']} <b>Пользователь</b> <code>{{uid}}</code> <b>уже в чёрном списке.</b>",
            "user_unblocked": f"{EMOJI['check']} <b>Пользователь</b> <code>{{uid}}</code> <b>убран из чёрного списка.</b>",
            "not_blocked": f"{EMOJI['warning']} <b>Пользователя</b> <code>{{uid}}</code> <b>нет в чёрном списке.</b>",
            "blocklist_cleared": f"{EMOJI['check']} <b>Чёрный список очищен.</b>",
            "no_user": f"{EMOJI['error']} <b>Ответьте на сообщение или укажите username / ID.</b>",
            "bad_time": (
                f"{EMOJI['error']} <b>Неверный формат периода.</b> Примеры: "
                "<code>12h</code>, <code>1d</code>, <code>7d</code>, <code>2w</code>, "
                "<code>1m</code>, <code>1y</code> (или без аргументов — за всё время)."
            ),
            "chat_cfg_title": (
                f"{EMOJI['settings']} <b>Настройки топа для этого чата</b>\n"
                "<i>Нажимайте на кнопки, чтобы включать или выключать типы сообщений.\n"
                "Режим конфига: {mode}\n"
                "Отображение имени: <b>{name_mode}</b></i>"
            ),
            "global_cfg_title": (
                f"{EMOJI['link']} <b>Глобальные настройки топа</b>\n"
                "<i>Используются по умолчанию во всех чатах, где не задан свой конфиг:\n"
                "Отображение имени: <b>{name_mode}</b></i>"
            ),
            "name_cfg_title": (
                f"{EMOJI['folder']} <b>Отображение имени ({{scope}})</b>\n"
                "<i>Выберите, как показывать пользователей в списке и на графике:</i>"
            ),
        }

    # ---------- state (db, json) ----------
    async def _load_state(self) -> None:
        try:
            raw = await self.db.db_get(self.name, "chat_configs")
            data = json.loads(raw) if isinstance(raw, str) and raw.strip() else {}
        except Exception:
            data = {}
        self._chat_configs = data if isinstance(data, dict) else {}

    async def _save_state(self) -> None:
        try:
            await self.db.db_set(
                self.name, "chat_configs",
                json.dumps(self._chat_configs, ensure_ascii=False))
        except Exception:
            logger.warning("TopMess state save failed")

    # ---------- lifecycle ----------
    async def on_load(self) -> None:
        await super().on_load()
        try:
            self.kernel.store_module_config_schema(self.name, self.config)
        except Exception:
            pass
        await self._load_state()
        try:
            me = await self.client.get_me()
            self._me_id = getattr(me, "id", None)
        except Exception:
            pass

    async def on_unload(self) -> None:
        await super().on_unload()

    # ---------- settings logic ----------
    @staticmethod
    def _parse_time_filter(raw_arg: str):
        """Парсит период вроде 12h, 7d, 2w, 1m, 1y (и русские ч/д/н/м/г).
        Возвращает (min_date, label) или (None, None) при ошибке."""
        match = TIME_RE.match((raw_arg or "").strip())
        if not match:
            return None, None
        amount = int(match.group(1))
        unit = match.group(2).lower()
        if amount <= 0:
            return None, None
        unit_map = {
            "h": (timedelta(hours=amount), f"{amount}ч"),
            "ч": (timedelta(hours=amount), f"{amount}ч"),
            "d": (timedelta(days=amount), f"{amount}д"),
            "д": (timedelta(days=amount), f"{amount}д"),
            "w": (timedelta(weeks=amount), f"{amount}н"),
            "н": (timedelta(weeks=amount), f"{amount}н"),
            "m": (timedelta(days=amount * 30), f"{amount}м"),
            "м": (timedelta(days=amount * 30), f"{amount}м"),
            "y": (timedelta(days=amount * 365), f"{amount}г"),
            "г": (timedelta(days=amount * 365), f"{amount}г"),
        }
        delta, label = unit_map[unit]
        return datetime.now(timezone.utc) - delta, label

    def _get_chat_settings(self, chat_id: int) -> dict:
        settings = self._chat_configs.get(str(chat_id), {})
        return dict(settings) if isinstance(settings, dict) else {}

    async def _save_chat_settings(self, chat_id: int, settings: dict) -> None:
        if not settings:
            self._chat_configs.pop(str(chat_id), None)
        else:
            self._chat_configs[str(chat_id)] = settings
        await self._save_state()

    def _get_effective_config(self, chat_id: int):
        chat_cfg = self._get_chat_settings(chat_id)
        is_custom = "active_filters" in chat_cfg or "name_display" in chat_cfg

        eff_filters = chat_cfg.get("active_filters", self._cfg_filters())
        eff_filters = [f for f in (eff_filters or []) if f in FILTER_TYPES]
        if not eff_filters:
            eff_filters = ["all"]

        eff_name_mode = chat_cfg.get("name_display", self._cfg_name_mode())
        if eff_name_mode not in NAME_MODES:
            eff_name_mode = "username"

        global_blocked = set(self._cfg_blocked())
        chat_blocked = set()
        for uid in chat_cfg.get("blocked_users", []) or []:
            try:
                chat_blocked.add(int(uid))
            except (TypeError, ValueError):
                continue
        return eff_filters, eff_name_mode, global_blocked.union(chat_blocked), is_custom

    @staticmethod
    def _format_user_names(user, mode: str):
        first = getattr(user, "first_name", "") or ""
        last = getattr(user, "last_name", "") or ""
        full_name = f"{first} {last}".strip()
        username = getattr(user, "username", None)
        uname_str = f"@{username}" if username else ""
        fallback = full_name or uname_str or f"User_{user.id}"

        if mode == "username":
            val = uname_str if uname_str else fallback
            return val, val
        if mode == "fullname":
            val = full_name if full_name else fallback
            return val, val
        if mode == "both":
            if full_name and uname_str:
                return f"{full_name} ({uname_str})", f"{full_name}\n{uname_str}"
            return fallback, fallback
        return fallback, fallback

    async def _resolve_target_user(self, event, raw_arg):
        """Извлекает user_id из реплая, @username или числового ID."""
        message = event if isinstance(getattr(event, "message", None), (str, type(None))) else event.message
        try:
            reply = await message.get_reply_message()
        except Exception:
            reply = None
        if reply and getattr(reply, "sender_id", None):
            return reply.sender_id
        if raw_arg:
            try:
                clean_target = raw_arg.lstrip("@")
                if clean_target.lstrip("-").isdigit():
                    return int(clean_target)
                entity = await self.client.get_entity(raw_arg)
                return entity.id
            except Exception:
                return None
        return None

    # ---------- rich menu (как FirstComment) ----------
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
        kwargs = {"args": tuple(args or ()), "ttl": 86400,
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

    @staticmethod
    async def _cb_answer(call, text: str = "", alert: bool = False) -> None:
        try:
            await call.answer(text, alert=alert)
        except Exception:
            try:
                await call.answer(text)
            except Exception:
                pass

    async def _cb_close(self, call) -> None:
        await self._cb_answer(call)
        try:
            await call.delete()
        except Exception:
            pass

    async def _edit_call(self, call, text: str) -> bool:
        try:
            edit_rich = getattr(call, "edit_rich", None)
            if edit_rich is not None:
                await edit_rich(html=text)
                return True
            from core.lib.types.inline_message import InlineMessage
            await InlineMessage.from_event(
                call, kernel=self.kernel).edit_rich(html=text)
            return True
        except Exception as e:
            if "MessageNotModified" in type(e).__name__:
                return True
            logger.warning("TopMess menu edit failed: %s", e)
            return False

    def _menu_text(self, title: str, rows: list) -> str:
        body = _rich_emoji(title).replace("\n", "<br/>")
        parts = [f"<p>{body}</p>"]
        for row in rows:
            parts.append(f"<p>{' '.join(row)}</p>")
        return "".join(parts)

    def _build_main_rows(self, active_list: list, target_chat_id: int):
        # target_chat_id == 0 — глобальные настройки.
        rows = []
        row = []
        is_all = "all" in active_list
        for key, (label, _cls) in FILTER_TYPES.items():
            enabled = is_all if key == "all" else (not is_all and key in active_list)
            icon = "✅" if enabled else "❌"
            row.append(self._rich_button(
                f"{icon} {label}", self._cb_toggle_filter,
                (key, target_chat_id)))
            if len(row) == 2:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        rows.append([self._rich_button(
            "🏷 Отображение имени", self._cb_open_name_menu,
            (target_chat_id,))])
        control = []
        if target_chat_id:
            control.append(self._rich_button(
                "🔄 Сбросить на глобальный", self._cb_reset_chat,
                (target_chat_id,)))
        control.append(self._rich_button(
            "🗑 Закрыть", self._cb_close, (), style="danger"))
        rows.append(control)
        return rows

    def _build_name_rows(self, current_mode: str, target_chat_id: int):
        rows = []
        for mode_key, label in NAME_MODES.items():
            icon = "✅" if current_mode == mode_key else "❌"
            rows.append([self._rich_button(
                f"{icon} {label}", self._cb_set_name_mode,
                (mode_key, target_chat_id))])
        rows.append([self._rich_button(
            "🔙 Назад", self._cb_back_to_main, (target_chat_id,))])
        return rows

    def _get_main_menu(self, target_chat_id: int):
        """(title, filters) для глобального (0) или чатового меню."""
        ui = self._ui()
        if not target_chat_id:
            filters = self._cfg_filters()
            name_mode = self._cfg_name_mode()
            title = ui["global_cfg_title"].format(
                name_mode=NAME_MODES.get(name_mode, name_mode))
            return title, filters
        filters, name_mode, _blocked, is_custom = \
            self._get_effective_config(target_chat_id)
        mode_str = "индивидуальный (чат)" if is_custom else "глобальный (по умолчанию)"
        title = ui["chat_cfg_title"].format(
            mode=mode_str,
            name_mode=NAME_MODES.get(name_mode, name_mode))
        return title, filters

    def _main_menu_text(self, target_chat_id: int) -> str:
        title, filters = self._get_main_menu(target_chat_id)
        return self._menu_text(
            title, self._build_main_rows(filters, target_chat_id))

    def _name_menu_text(self, target_chat_id: int) -> str:
        if not target_chat_id:
            current_mode = self._cfg_name_mode()
            scope = "Глобально"
        else:
            _f, current_mode, _b, _c = \
                self._get_effective_config(target_chat_id)
            scope = "Этот чат"
        title = self._ui()["name_cfg_title"].format(scope=scope)
        return self._menu_text(
            title, self._build_name_rows(current_mode, target_chat_id))

    async def _send_menu(self, event, target_chat_id: int) -> None:
        text = self._main_menu_text(target_chat_id)
        chat_id = getattr(event, "chat_id", None) or getattr(event, "chat_id", None)
        try:
            rich_form = getattr(self.subinline, "rich_form", None)
            if rich_form is not None and chat_id:
                success, _msg = await rich_form(chat_id, text, ttl=86400)
                if success:
                    try:
                        await event.delete()
                    except Exception:
                        pass
                    return
        except Exception as e:
            logger.warning("TopMess menu form failed: %s", e)
        # Fallback: текстовая подсказка с текущими настройками.
        title, filters = self._get_main_menu(target_chat_id)
        p = self._p()
        await self._answer(
            event,
            title + "\n\n"
            f"Фильтры: <code>{html.escape(', '.join(filters))}</code>\n"
            f"<i>Меню недоступно. Настройки меняются в конфиге модуля, "
            f"топ — командой <code>{p}top</code>.</i>")

    # ---------- menu callbacks ----------
    async def _cb_toggle_filter(self, call, key: str, target_chat_id: int):
        await self._cb_answer(call)
        if key not in FILTER_TYPES:
            return
        if not target_chat_id:
            current = self._cfg_filters()
        else:
            chat_cfg = self._get_chat_settings(target_chat_id)
            current = list(chat_cfg.get("active_filters") or self._cfg_filters())
        current = [f for f in current if f in FILTER_TYPES] or ["all"]

        if key == "all":
            current = ["all"]
        else:
            if "all" in current:
                current.remove("all")
            if key in current:
                current.remove(key)
            else:
                current.append(key)
            subtypes_count = len(FILTER_TYPES) - 1
            if not current or len(current) >= subtypes_count:
                current = ["all"]

        if not target_chat_id:
            await self._set_config("active_filters", ",".join(current))
        else:
            chat_cfg = self._get_chat_settings(target_chat_id)
            chat_cfg["active_filters"] = current
            await self._save_chat_settings(target_chat_id, chat_cfg)
        await self._edit_call(call, self._main_menu_text(target_chat_id))

    async def _cb_open_name_menu(self, call, target_chat_id: int):
        await self._cb_answer(call)
        await self._edit_call(call, self._name_menu_text(target_chat_id))

    async def _cb_set_name_mode(self, call, mode_key: str, target_chat_id: int):
        await self._cb_answer(call)
        if mode_key not in NAME_MODES:
            return
        if not target_chat_id:
            await self._set_config("name_display", mode_key)
        else:
            chat_cfg = self._get_chat_settings(target_chat_id)
            chat_cfg["name_display"] = mode_key
            await self._save_chat_settings(target_chat_id, chat_cfg)
        await self._edit_call(call, self._name_menu_text(target_chat_id))

    async def _cb_back_to_main(self, call, target_chat_id: int):
        await self._cb_answer(call)
        await self._edit_call(call, self._main_menu_text(target_chat_id))

    async def _cb_reset_chat(self, call, target_chat_id: int):
        await self._cb_answer(call)
        if target_chat_id:
            chat_cfg = self._get_chat_settings(target_chat_id)
            chat_cfg.pop("active_filters", None)
            chat_cfg.pop("name_display", None)
            await self._save_chat_settings(target_chat_id, chat_cfg)
        await self._edit_call(call, self._main_menu_text(target_chat_id))

    # ---------- commands: menus & blocklist ----------
    @command("chatcfg",
             doc_ru="Меню настроек топа для текущего чата",
             doc_en="Top settings menu for the current chat")
    async def cmd_chatcfg(self, event) -> None:
        chat_id = getattr(event, "chat_id", None) or getattr(event, "chat_id", None)
        await self._send_menu(event, int(chat_id or 0))

    @command("topcfg",
             doc_ru="Глобальное меню настроек топа",
             doc_en="Global top settings menu")
    async def cmd_topcfg(self, event) -> None:
        await self._send_menu(event, 0)

    @staticmethod
    def _parse_block_args(raw: str):
        args = raw.split() if raw else []
        is_local = False
        if args and args[-1].lower() in ("-c", "chat", "local"):
            is_local = True
            args.pop()
        return (args[0] if args else None), is_local

    @command("blockuser",
             doc_ru="[реплай/@username/ID] [-c] — добавить в чёрный список топа (-c — только этот чат)",
             doc_en="[reply/@username/ID] [-c] — add to the top blocklist (-c = this chat only)")
    async def cmd_blockuser(self, event) -> None:
        ui = self._ui()
        raw_target, is_local = self._parse_block_args(self._args(event))
        target_id = await self._resolve_target_user(event, raw_target)
        if not target_id:
            await self._answer(event, ui["no_user"])
            return
        chat_id = getattr(event, "chat_id", None) or getattr(event, "chat_id", None)
        if is_local and chat_id:
            chat_cfg = self._get_chat_settings(int(chat_id))
            blocked = [int(u) for u in chat_cfg.get("blocked_users", []) or []
                       if str(u).lstrip("-").isdigit()]
            if target_id in blocked:
                await self._answer(
                    event,
                    ui["already_blocked"].format(uid=target_id) + " (в этом чате)")
                return
            blocked.append(target_id)
            chat_cfg["blocked_users"] = blocked
            await self._save_chat_settings(int(chat_id), chat_cfg)
            await self._answer(
                event,
                ui["user_blocked"].format(uid=target_id) + " (в этом чате)")
        else:
            blocked = self._cfg_blocked()
            if target_id in blocked:
                await self._answer(
                    event, ui["already_blocked"].format(uid=target_id))
                return
            blocked.append(target_id)
            await self._set_config(
                "blocked_users", ",".join(str(u) for u in blocked))
            await self._answer(
                event, ui["user_blocked"].format(uid=target_id))

    @command("unblockuser",
             doc_ru="[реплай/@username/ID|all] [-c] — убрать из чёрного списка топа",
             doc_en="[reply/@username/ID|all] [-c] — remove from the top blocklist")
    async def cmd_unblockuser(self, event) -> None:
        ui = self._ui()
        raw_target, is_local = self._parse_block_args(self._args(event))
        chat_id = getattr(event, "chat_id", None) or getattr(event, "chat_id", None)

        if raw_target and raw_target.lower() == "all":
            if is_local and chat_id:
                chat_cfg = self._get_chat_settings(int(chat_id))
                chat_cfg.pop("blocked_users", None)
                await self._save_chat_settings(int(chat_id), chat_cfg)
                await self._answer(
                    event, ui["blocklist_cleared"] + " (для этого чата)")
            else:
                await self._set_config("blocked_users", "")
                await self._answer(
                    event, ui["blocklist_cleared"] + " (глобально)")
            return

        target_id = await self._resolve_target_user(event, raw_target)
        if not target_id:
            await self._answer(event, ui["no_user"])
            return

        if is_local and chat_id:
            chat_cfg = self._get_chat_settings(int(chat_id))
            blocked = [int(u) for u in chat_cfg.get("blocked_users", []) or []
                       if str(u).lstrip("-").isdigit()]
            if target_id not in blocked:
                await self._answer(
                    event,
                    ui["not_blocked"].format(uid=target_id) + " (в этом чате)")
                return
            blocked.remove(target_id)
            if blocked:
                chat_cfg["blocked_users"] = blocked
            else:
                chat_cfg.pop("blocked_users", None)
            await self._save_chat_settings(int(chat_id), chat_cfg)
            await self._answer(
                event,
                ui["user_unblocked"].format(uid=target_id) + " (в этом чате)")
            return

        global_blocked = self._cfg_blocked()
        removed = False
        if target_id in global_blocked:
            global_blocked.remove(target_id)
            await self._set_config(
                "blocked_users", ",".join(str(u) for u in global_blocked))
            removed = True
        if chat_id:
            chat_cfg = self._get_chat_settings(int(chat_id))
            local_blocked = [int(u) for u in chat_cfg.get("blocked_users", []) or []
                             if str(u).lstrip("-").isdigit()]
            if target_id in local_blocked:
                local_blocked.remove(target_id)
                if local_blocked:
                    chat_cfg["blocked_users"] = local_blocked
                else:
                    chat_cfg.pop("blocked_users", None)
                await self._save_chat_settings(int(chat_id), chat_cfg)
                removed = True
        if removed:
            await self._answer(
                event, ui["user_unblocked"].format(uid=target_id))
        else:
            await self._answer(event, ui["not_blocked"].format(uid=target_id))

    @command("blocklist",
             doc_ru="Показать чёрный список топа",
             doc_en="Show the top blocklist")
    async def cmd_blocklist(self, event) -> None:
        chat_id = getattr(event, "chat_id", None) or getattr(event, "chat_id", None)
        global_blocked = self._cfg_blocked()
        chat_blocked = []
        if chat_id:
            chat_blocked = self._get_chat_settings(int(chat_id)).get(
                "blocked_users", []) or []
        g_str = ", ".join(f"<code>{uid}</code>" for uid in global_blocked) or "пусто"
        c_str = ", ".join(f"<code>{uid}</code>" for uid in chat_blocked) or "пусто"
        await self._answer(
            event,
            f"{EMOJI['shield']} <b>Чёрный список топа:</b>\n"
            f"• <b>Глобальный:</b> {g_str}\n"
            f"• <b>В этом чате:</b> {c_str}")

    # ---------- counting ----------
    async def _count_user_messages(self, peer, user, filter_keys: list,
                                   min_date=None) -> int:
        keys_to_query = ["all"] if "all" in filter_keys else filter_keys
        total = 0
        for key in keys_to_query:
            filter_cls = FILTER_TYPES.get(
                key, (None, InputMessagesFilterEmpty))[1]
            while True:
                try:
                    res = await self.client(
                        SearchRequest(
                            peer=peer,
                            q="",
                            filter=filter_cls(),
                            from_id=user,
                            limit=0,
                            min_date=min_date,
                            max_date=None,
                            offset_id=0,
                            add_offset=0,
                            max_id=0,
                            min_id=0,
                            hash=0,
                        )
                    )
                    total += int(getattr(res, "count", 0) or 0)
                    break
                except FloodWaitError as e:
                    await asyncio.sleep(e.seconds + 1)
                except Exception:
                    break
        return total

    @command("top",
             doc_ru="[12h|1d|7d|2w|1m|1y] — топ пользователей чата (без аргументов — за всё время)",
             doc_en="[12h|1d|7d|2w|1m|1y] — top users in the chat (no args = all time)")
    async def cmd_top(self, event) -> None:
        ui = self._ui()
        message = event if isinstance(getattr(event, "message", None), (str, type(None))) else event.message
        raw_arg = self._args(event)
        min_date = None
        time_label = None
        if raw_arg:
            min_date, time_label = self._parse_time_filter(raw_arg)
            if min_date is None:
                await self._answer(event, ui["bad_time"])
                return

        await self._answer(event, ui["loading"])
        client = self.client
        peer_id = getattr(message, "peer_id", None)

        if isinstance(peer_id, PeerUser):
            chat_type = "private"
            chat_id = peer_id.user_id
        elif isinstance(peer_id, (PeerChat, PeerChannel)):
            chat_type = "chat"
            chat_id = getattr(event, "chat_id", None) or message.chat_id
        else:
            await self._answer(
                event, f"{EMOJI['error']} <b>Неподдерживаемый тип чата.</b>")
            return

        eff_filters, eff_name_mode, blocked_ids, _custom = \
            self._get_effective_config(int(chat_id))
        badge_parts = []
        if "all" not in eff_filters:
            badge_parts.append(", ".join(eff_filters))
        if time_label:
            badge_parts.append(f"за {time_label}")
        filter_badge = f" [{'; '.join(badge_parts)}]" if badge_parts else ""
        top_limit = self._cfg_top_limit()

        if chat_type == "chat":
            try:
                users = await client.get_participants(chat_id)
            except Exception as e:
                await self._answer(
                    event,
                    f"{EMOJI['error']} <b>Не удалось получить участников:</b> "
                    f"<code>{html.escape(str(e), quote=False)}</code>")
                return
            users_dict = {}
            entities = {}
            for user in users or []:
                if user.id in blocked_ids or getattr(user, "bot", False):
                    continue
                users_dict[user.id] = self._format_user_names(
                    user, eff_name_mode)
                entities[user.id] = user
            message_count = defaultdict(int)
            total_users = len(users_dict)

            for idx, user_id in enumerate(users_dict, 1):
                cnt = await self._count_user_messages(
                    chat_id, entities[user_id], eff_filters, min_date)
                if cnt > 0:
                    message_count[user_id] = cnt
                if total_users > 25 and idx % 20 == 0:
                    await self._answer(
                        event,
                        ui["loading_progress"].format(
                            done=idx, total=total_users))

            sorted_message_count = sorted(
                message_count.items(), key=lambda item: item[1], reverse=True)
            top_users = sorted_message_count[:top_limit]
            caption_names = [users_dict[uid][0] for uid, _ in top_users]
            chart_names = [users_dict[uid][1] for uid, _ in top_users]
            counts = [count for _, count in top_users]

            chat_title = "Chat"
            try:
                chat = await message.get_chat()
                chat_title = getattr(chat, "title", None) or chat_title
            except Exception:
                chat_title = getattr(
                    getattr(message, "chat", None), "title", None) or chat_title
            caption = (f"{ui['topchat']} "
                       f"<b>{html.escape(str(chat_title), quote=False)}"
                       f"{html.escape(filter_badge, quote=False)}:</b>\n")
            caption += "\n".join(
                f"{i + 1}. {html.escape(user, quote=False)} - {count}"
                for i, (user, count) in enumerate(zip(caption_names, counts)))
            await self._send_chart(
                event, chart_names, counts, caption,
                filter_badge, eff_name_mode)
            return

        # Личный чат: я + собеседник.
        try:
            me = await client.get_me()
            target = await client.get_entity(chat_id)
        except Exception as e:
            await self._answer(
                event,
                f"{EMOJI['error']} <b>Не удалось получить собеседника:</b> "
                f"<code>{html.escape(str(e), quote=False)}</code>")
            return
        participants = [p for p in (me, target) if p.id not in blocked_ids]
        message_counts = []
        for p in participants:
            cnt = await self._count_user_messages(
                chat_id, p, eff_filters, min_date)
            cap_name, ch_name = self._format_user_names(p, eff_name_mode)
            message_counts.append((cap_name, ch_name, cnt))
        sorted_message_counts = sorted(
            message_counts, key=lambda item: item[2], reverse=True)
        caption_names = [item[0] for item in sorted_message_counts]
        chart_names = [item[1] for item in sorted_message_counts]
        counts = [item[2] for item in sorted_message_counts]
        target_display = html.escape(
            self._format_user_names(target, eff_name_mode)[0], quote=False)
        caption = (f"{ui['private_chat']} <b>{target_display}"
                   f"{html.escape(filter_badge, quote=False)}:</b>\n")
        caption += "\n".join(
            f'"{html.escape(user, quote=False)}" - {count}'
            for user, count in zip(caption_names, counts))
        await self._send_chart(
            event, chart_names, counts, caption, filter_badge, eff_name_mode)

    # ---------- chart ----------
    @staticmethod
    def _sanitize_chart_line(text: str, supported_chars: set) -> str:
        normalized = unicodedata.normalize("NFKC", text)
        filtered = "".join(
            ch for ch in normalized
            if ord(ch) in supported_chars
            and unicodedata.category(ch)[0] != "C")
        return re.sub(r"\s+", " ", filtered).strip()

    def _render_chart_png(self, chart_names: list, counts: list,
                          filter_badge: str, name_mode: str):
        """PNG графика или None, если matplotlib/numpy недоступны."""
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            from matplotlib import font_manager
            from matplotlib.colors import LinearSegmentedColormap
            import numpy as np
        except Exception as e:
            logger.warning("TopMess chart deps unavailable: %s", e)
            return None

        ui = self._ui()
        try:
            font_path = font_manager.findfont(font_manager.FontProperties())
            supported_chars = set(
                font_manager.get_font(font_path).get_charmap().keys())
        except Exception:
            supported_chars = set(range(0x110000))

        safe_labels = []
        for raw_label in chart_names:
            cleaned_lines = []
            for line in raw_label.split("\n"):
                clean = self._sanitize_chart_line(line, supported_chars)
                if len(clean) > 22:
                    clean = clean[:19] + "..."
                if clean:
                    cleaned_lines.append(clean)
            safe_labels.append(
                "\n".join(cleaned_lines) if cleaned_lines else "Unknown")

        plt.style.use("dark_background")
        fig = None
        buf = io.BytesIO()
        try:
            row_height = 0.65 if name_mode == "both" else 0.45
            fig, ax = plt.subplots(
                figsize=(10, max(4, len(safe_labels) * row_height)))
            if len(safe_labels) <= 1:
                colors = ["#8A2BE2"]
            else:
                cmap = LinearSegmentedColormap.from_list(
                    "custom_gradient", ["#8A2BE2", "#4B0082"],
                    N=max(len(safe_labels), 2))
                colors = [cmap(i) for i in np.linspace(0, 1, len(safe_labels))]
            y_pos = np.arange(len(safe_labels))
            bars = ax.barh(
                y_pos, counts, height=0.68, color=colors,
                edgecolor="black", linewidth=0.5, alpha=0.85)
            ax.set_yticks(y_pos)
            ax.set_yticklabels(safe_labels)
            for bar in bars:
                bar.set_hatch("///")
            ax.tick_params(
                axis="y", labelsize=9 if name_mode == "both" else 10)
            ax.set_xlabel(ui["msgcount"], fontsize=12, color="white")
            ax.set_title(ui["top"] + filter_badge, fontsize=14,
                         color="white", pad=20)
            ax.invert_yaxis()
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.spines["left"].set_color("#8A2BE2")
            ax.spines["bottom"].set_color("#8A2BE2")
            ax.grid(True, linestyle="--", alpha=0.6, color="gray")

            max_count = max(counts) if counts else 1
            offset = max(max_count * 0.015, 0.5)
            ax.set_xlim(0, max_count * 1.12)
            for i, bar in enumerate(bars):
                if i < 3:
                    bar.set_color("#FFD700")
                    ax.text(
                        bar.get_width() + offset,
                        bar.get_y() + bar.get_height() / 2,
                        f"#{i + 1}", va="center", ha="left",
                        color="#FFD700", fontsize=12, fontweight="bold")
            fig.savefig(buf, format="png", bbox_inches="tight", dpi=100)
            buf.seek(0)
            buf.name = "top.png"
            return buf
        except Exception:
            logger.exception("TopMess chart render failed")
            buf.close()
            return None
        finally:
            if fig is not None:
                fig.clear()
                plt.close(fig)

    async def _send_chart(self, event, chart_names: list, counts: list,
                          caption: str, filter_badge: str,
                          name_mode: str) -> None:
        if not chart_names:
            await self._answer(
                event, caption + "\n<i>Нет данных для отображения</i>")
            return
        buf = await asyncio.to_thread(
            self._render_chart_png, chart_names, counts,
            filter_badge, name_mode)
        if buf is None:
            await self._answer(
                event,
                caption + "\n<i>График недоступен (нет matplotlib/numpy).</i>")
            return
        chat_id = getattr(event, "chat_id", None) or getattr(event, "chat_id", None)
        try:
            await self.client.send_file(
                chat_id, buf, caption=caption, parse_mode="html",
                force_document=False)
        except Exception as e:
            logger.exception("TopMess send_file failed")
            await self._answer(
                event,
                caption + f"\n<i>График не отправился: "
                f"{html.escape(str(e), quote=False)}</i>")
            return
        finally:
            buf.close()
        try:
            await event.delete()
        except Exception:
            pass
