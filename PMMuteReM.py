# meta developer: @ReMMods, @KaguraReMM && ported to mcub by @rootslop

# meta banner: https://github.com/KaguraReMM/presidential/raw/refs/heads/main/1797797372145.jpg

# name: PMMute
# author: @ReMMods, @KaguraReMM && ported to mcub by @rootslop
# version: 1.2.2
# description: Модуль для мута пользователя в ЛС (нативный порт под MCUB)
"""
PMMute — нативный MCUB-fork порт модуля мута в личных сообщениях.

Что делает: в ЛС замучивает собеседника на заданное время (m/h/d) —
его входящие сообщения сразу удаляются (revoke). Список мутов и
остаток времени — отдельной командой, истёкшие муты чистятся сами.
Состояние хранится в БД MCUB и переживает перезапуск.

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import html
import json
import logging
import re
import time
from typing import Any

from core.lib.loader.module_base import ModuleBase, command, watcher

logger = logging.getLogger(__name__)

TIME_MULTIPLIERS = {"m": 60, "h": 3600, "d": 86400}

# Премиум-эмодзи из оригинала, href-форма.
E_ERR = '<a href="tg://emoji?id=5408830797513784663">🚫</a>'
E_OK = '<a href="tg://emoji?id=5330561907671727296">✅</a>'
E_WARN = '<a href="tg://emoji?id=5409235172979672859">⚠️</a>'
E_MUTE = '<a href="tg://emoji?id=5409003906170651374">🔇</a>'


class PMMute(ModuleBase):
    name = "PMMute"
    version = "1.2.1"
    author = "@ReMMods, @KaguraReMM && ported to mcub by @rootslop"
    description = {
        "ru": "Модуль для мута пользователя в ЛС",
        "en": "Mute a user in private messages",
    }

    _ui_texts = {
        "ru": {
            "cmd_pmute": "<время> (например 2h) - Замутить собеседника в ЛС",
            "cmd_punmute": "Снять мут в ЛС",
            "cmd_pmutelist": "Показать список замученных пользователей",
            "cmd_pmutetime": "Показать доступные форматы времени для мута",
        },
        "en": {
            "cmd_pmute": "<time> (e.g. 2h) - Mute the interlocutor in PM",
            "cmd_punmute": "Unmute in PM",
            "cmd_pmutelist": "Show the list of muted users",
            "cmd_pmutetime": "Show available mute time formats",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # chat_id -> timestamp окончания мута
        self.muted_users: dict[int, float] = {}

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

    @staticmethod
    def _args(event) -> str:
        """Аргументы команды из event.raw_text (всё после команды)."""
        message = event if isinstance(getattr(event, "message", None), (str, type(None))) else event.message
        raw = (
            getattr(event, "raw_text", None)
            or getattr(message, "raw_text", None)
            or getattr(message, "text", "")
            or ""
        )
        parts = str(raw).split(maxsplit=1)
        return parts[1].strip() if len(parts) > 1 else ""

    @staticmethod
    def _message(event):
        inner = getattr(event, "message", None)
        if inner is not None and not isinstance(inner, str) and hasattr(inner, "edit") and hasattr(inner, "id"):
            return inner
        return event

    @classmethod
    def _chat_id(cls, event):
        message = cls._message(event)
        return getattr(event, "chat_id", None) or getattr(message, "chat_id", None)

    @classmethod
    def _is_private(cls, event) -> bool:
        message = cls._message(event)
        is_private = getattr(message, "is_private", None)
        if is_private is None:
            is_private = getattr(event, "is_private", None)
        if is_private is not None:
            return bool(is_private)
        peer = getattr(message, "peer_id", None)
        return type(peer).__name__ == "PeerUser"

    async def _edit(self, event, text: str) -> None:
        try:
            await self.edit(event, text, as_html=True)
        except Exception as e:
            if "MessageNotModified" not in type(e).__name__:
                logger.debug("PMMute edit failed: %s", e)

    # ---------- state ----------
    async def _load_state(self) -> None:
        try:
            raw = await self.db.db_get(self.name, "state")
            data = json.loads(raw) if isinstance(raw, str) and raw.strip() else {}
        except Exception:
            data = {}
        if not isinstance(data, dict):
            data = {}
        muted = data.get("muted_users", {})
        self.muted_users = {}
        if isinstance(muted, dict):
            for key, value in muted.items():
                try:
                    self.muted_users[int(key)] = float(value)
                except (TypeError, ValueError):
                    continue

    async def _save_state(self) -> None:
        try:
            await self.db.db_set(self.name, "state", json.dumps({
                "muted_users": {
                    str(uid): end_ts
                    for uid, end_ts in self.muted_users.items()
                },
            }, ensure_ascii=False))
        except Exception:
            logger.warning("PMMute state save failed")

    # ---------- lifecycle ----------
    async def on_load(self) -> None:
        await super().on_load()
        await self._load_state()

    async def on_unload(self) -> None:
        await super().on_unload()

    # ---------- commands ----------
    @command(
        "pmute",
        doc_ru="<время> (например 2h) - Замутить собеседника в ЛС",
        doc_en="<time> (e.g. 2h) - Mute the interlocutor in PM",
    )
    async def cmd_pmute(self, event) -> None:
        if not self._is_private(event):
            await self._edit(
                event,
                f"{E_ERR} Эта команда работает только в личных сообщениях.")
            return
        arg = self._args(event)
        if not arg:
            await self._edit(
                event,
                f"{E_ERR} Укажите время. Формат: "
                f"<code>{self._p()}pmute 1h</code>, <code>30m</code>, "
                "<code>2d</code>")
            return
        match = re.match(r"(\d+)([mhd])", arg.lower().strip())
        if not match:
            await self._edit(
                event,
                f"{E_ERR} Неверный формат времени. Используйте m, h, d.")
            return
        val, unit = match.groups()
        duration = int(val) * TIME_MULTIPLIERS[unit]
        chat_id = self._chat_id(event)
        self.muted_users[chat_id] = time.time() + duration
        await self._save_state()
        await self._edit(
            event,
            f"{E_OK} Пользователь заглушен на "
            f"<b>{html.escape(arg)}</b>. "
            "Его сообщения будут моментально удаляться.",
        )

    @command(
        "punmute",
        doc_ru="Снять мут в ЛС",
        doc_en="Unmute in PM",
    )
    async def cmd_punmute(self, event) -> None:
        if not self._is_private(event):
            await self._edit(
                event,
                f"{E_ERR} Эта команда работает только в личных сообщениях.")
            return
        chat_id = self._chat_id(event)
        if chat_id in self.muted_users:
            del self.muted_users[chat_id]
            await self._save_state()
            await self._edit(
                event, f"{E_MUTE} Мут снят. Сообщения больше не удаляются.")
        else:
            await self._edit(event, f"{E_WARN} Этот пользователь не в муте.")

    @command(
        "pmutelist",
        doc_ru="Показать список замученных пользователей",
        doc_en="Show the list of muted users",
    )
    async def cmd_pmutelist(self, event) -> None:
        if not self.muted_users:
            await self._edit(
                event, f"{E_WARN} Список замученных пользователей пуст.")
            return
        text = f"{E_MUTE} <b>Список замученных в ЛС:</b>\n\n"
        now = time.time()
        expired = []
        for uid, end_ts in list(self.muted_users.items()):
            if now >= end_ts:
                expired.append(uid)
                continue
            rem = int(end_ts - now)
            mins, secs = divmod(rem, 60)
            hours, mins = divmod(mins, 60)
            days, hours = divmod(hours, 24)
            parts = []
            if days > 0:
                parts.append(f"{days}д")
            if hours > 0:
                parts.append(f"{hours}ч")
            if mins > 0:
                parts.append(f"{mins}м")
            if secs > 0:
                parts.append(f"{secs}с")
            try:
                user = await self.client.get_entity(uid)
                first_name = html.escape(
                    getattr(user, "first_name", None) or "User")
                name = f"<a href='tg://user?id={uid}'>{first_name}</a>"
            except Exception:
                name = f"<code>{uid}</code>"
            text += f"• {name} - осталось: <b>{' '.join(parts)}</b>\n"
        if expired:
            for uid in expired:
                self.muted_users.pop(uid, None)
            await self._save_state()
        if not self.muted_users:
            await self._edit(
                event, f"{E_WARN} Список замученных пользователей пуст.")
            return
        await self._edit(event, text)

    @command(
        "pmutetime",
        doc_ru="Показать доступные форматы времени для мута",
        doc_en="Show available mute time formats",
    )
    async def cmd_pmutetime(self, event) -> None:
        p = self._p()
        text = (
            f"{E_MUTE} <b>Форматы времени для {p}pmute:</b>\n\n"
            f"• <code>m</code> - минуты (пример: <code>1m</code>, <code>30m</code>)\n"
            f"• <code>h</code> - часы (пример: <code>1h</code>, <code>12h</code>)\n"
            f"• <code>d</code> - дни (пример: <code>1d</code>, <code>7d</code>)\n\n"
            f"Число можно указывать любое."
        )
        await self._edit(event, text)

    # ---------- watcher ----------
    @watcher()
    async def pm_mute_watcher(self, event) -> None:
        try:
            chat_id = self._chat_id(event)
            if chat_id not in self.muted_users:
                return
            message = self._message(event)
            outgoing = getattr(message, "out", None)
            if outgoing is None:
                outgoing = getattr(message, "outgoing", True)
            if outgoing or not self._is_private(event):
                return
            if time.time() >= self.muted_users[chat_id]:
                del self.muted_users[chat_id]
                await self._save_state()
                return
            await self.client.delete_messages(
                chat_id, [message.id], revoke=True)
        except Exception:
            pass
