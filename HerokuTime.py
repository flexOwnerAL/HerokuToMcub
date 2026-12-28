# meta developer: @SunnexGB && ported to mcub by @rootslop
# meta pic: https://r2.fakecrime.bio/uploads/e19c2179-d2e9-4206-b783-25d6c0eb72eb.jpg
# meta banner: https://r2.fakecrime.bio/uploads/e19c2179-d2e9-4206-b783-25d6c0eb72eb.jpg
# meta fhsdesc: Плейсхолдер, placeholder, Time, Время, Статистика, Stats

# name: HerokuTime
# author: @SunnexGB && ported to mcub by @rootslop
# version: 1.0.2
# description: Показывает сколько вы используете всего юзербот (с момента установки плейсхолдера) (нативный порт под MCUB)
"""
HerokuTime — нативный MCUB-fork порт модуля @SunnexGB.

Плейсхолдер {alltime} в своих исходящих сообщениях: watcher
подставляет время с момента первой установки модуля правкой
сообщения (как Heroku-плейсхолдер оригинала). Точка отсчёта
хранится в db модуля и не сбрасывается при перезагрузках.

Команды (префикс свой, динамический; добавлена как фолбэк,
в оригинале был только плейсхолдер):
  alltime         — показать время использования
  alltime reset   — сбросить точку отсчёта на сейчас

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import html
import json
import logging
import time
from typing import Any

from core.lib.loader.module_base import ModuleBase, command, watcher

logger = logging.getLogger(__name__)


def _ce(emoji_id: str, char: str) -> str:
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


# Премиум-эмодзи Material Expressive, реальные ID (href-форма).
_CHECK = _ce("5118861066981344121", "✅")
_CLOCK = _ce("5418384076090420168", "⏳")


class HerokuTime(ModuleBase):
    name = "HerokuTime"
    version = "1.0.1"
    author = "@SunnexGB && ported to mcub by @rootslop"
    description = {
        "ru": "показывает сколько вы используете всего хероку(с момента установки плейсхолдера)",
        "en": "shows how much heroku you use in total (since installing placeholder)",
    }

    _ui_texts = {
        "ru": {
            "cmd_alltime": "[reset] — время использования юзербота ({alltime})",
            "sec": "сек",
            "min": "мин",
            "hour": "ч",
            "day": "дн",
            "alltime": _CLOCK + " <b>Время использования:</b> <code>{time}</code>",
            "reset_done": _CHECK + " <b>Точка отсчёта сброшена</b>",
        },
        "en": {
            "cmd_alltime": "[reset] — userbot usage time ({alltime})",
            "sec": "sec",
            "min": "min",
            "hour": "h",
            "day": "d",
            "alltime": _CLOCK + " <b>Usage time:</b> <code>{time}</code>",
            "reset_done": _CHECK + " <b>Start point has been reset</b>",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._start_time = 0

    async def on_load(self) -> None:
        await super().on_load()
        state = await self._db_get_json("state", {})
        start = state.get("start_time") if isinstance(state, dict) else None
        if not start:
            start = int(time.time())
            await self._db_set_json("state", {"start_time": start})
        self._start_time = int(start)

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
        try:
            config = getattr(getattr(self, "kernel", None), "config", {}) or {}
            if isinstance(config, dict):
                for key in ("language", "lang", "locale"):
                    val = config.get(key)
                    if isinstance(val, str) and val:
                        return "en" if val.lower().startswith("en") else "ru"
        except Exception:
            pass
        return "ru"

    def _s(self, key: str) -> str:
        lang = self._lang()
        table = self._ui_texts.get(lang) or {}
        if key in table:
            return table[key]
        for fallback in ("ru", "en"):
            table = self._ui_texts.get(fallback) or {}
            if key in table:
                return table[key]
        return key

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

    async def _answer(self, event, text: str) -> None:
        try:
            await self.edit(event, text, as_html=True)
            return
        except Exception:
            pass
        message = self._msg(event)
        try:
            await message.edit(text, parse_mode="html", link_preview=False)
        except Exception:
            try:
                await message.reply(text, parse_mode="html", link_preview=False)
            except Exception:
                logger.warning("%s: answer failed", self.name)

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
                self.name, key, json.dumps(data, ensure_ascii=False))
        except Exception:
            logger.warning("%s: db save failed (%s)", self.name, key)

    # ---------- placeholder ----------
    def format_time(self, seconds: int) -> str:
        seconds = max(0, int(seconds))
        if seconds < 60:
            return f"{seconds} {self._s('sec')}"
        minutes = seconds // 60
        if minutes < 60:
            return f"{minutes} {self._s('min')} {seconds % 60} {self._s('sec')}"
        hours = minutes // 60
        if hours < 24:
            return (f"{hours} {self._s('hour')} {minutes % 60} "
                    f"{self._s('min')} {seconds % 60} {self._s('sec')}")
        days = hours // 24
        return (f"{days} {self._s('day')} {hours % 24} {self._s('hour')} "
                f"{minutes % 60} {self._s('min')}")

    async def get_uptime(self) -> str:
        if not self._start_time:
            return f"0 {self._s('sec')}"
        return self.format_time(int(time.time()) - self._start_time)

    # ---------- command (фолбэк, в оригинале только плейсхолдер) ----------
    @command("alltime",
             doc_ru="[reset] — время использования юзербота ({alltime})",
             doc_en="[reset] — userbot usage time ({alltime})")
    async def cmd_alltime(self, event) -> None:
        if self._args_raw(event).strip().lower() == "reset":
            self._start_time = int(time.time())
            await self._db_set_json(
                "state", {"start_time": self._start_time})
            await self._answer(event, self._s("reset_done"))
            return
        await self._answer(
            event, self._s("alltime").format(time=await self.get_uptime()))

    # ---------- placeholder watcher ----------
    @watcher()
    async def placeholder_watcher(self, event) -> None:
        message = self._msg(event)
        if not getattr(message, "out", False):
            return
        text = getattr(message, "raw_text", None) or ""
        if "{alltime}" not in text:
            return
        if text.startswith(self._p()):
            return
        result = html.escape(text).replace(
            "{alltime}", await self.get_uptime())
        try:
            await message.edit(result, parse_mode="html", link_preview=False)
        except Exception:
            pass
