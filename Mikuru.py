# requires: aiohttp
# meta banner: https://r2.fakecrime.bio/uploads/c389e9b5-9ef1-495d-a37a-e993ef819b4a.mp4
# meta developer: @SunnexGB && ported to mcub by @rootslop

# name: Mikuru
# author: @SunnexGB && ported to mcub by @rootslop
# version: 1.0.2
# description: Цензурует слова фразой Микуру Асахины (нативный порт под MCUB)
"""
Mikuru — нативный MCUB-fork порт модуля @SunnexGB.

Цензура исходящих сообщений: слова из списков оригинала
(cultural_words_ru/en в репозитории) заменяются на
«секретные сведения» / «classified information». Включается и
выключается командой mikuru, чаты-исключения — командой ignore
и конфигом Ignored_chats (id через запятую).

Команды (префикс свой, динамический):
  mikuru          — включить/выключить цензурирование
  ignore [id/@]   — добавить/убрать чат из игнорируемых
                    (без аргумента — текущий чат)

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import html
import json
import logging
import re
from typing import Any, List, Optional

from core.lib.loader.module_base import ModuleBase, command, watcher
from core.lib.loader.module_config import ConfigValue, ModuleConfig, String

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

_WORD_URLS = [
    "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/refs/heads/main/Assets/Mikuru/cultural_words_ru.txt",
    "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/49f6883d03d1d2c15c82bad55ee4d31f708870ed/Assets/Mikuru/cultural_words_en.txt",
]
_DEFAULT_IGNORED = "-1002410964167,-1002341345589,-1001697279580,-1001554874075,-1001984640085"


class Mikuru(ModuleBase):
    name = "Mikuru"
    version = "1.0.1"
    author = "@SunnexGB && ported to mcub by @rootslop"
    description = {
        "ru": "Цензурует слова фразой Микуру Асахины",
        "en": "Censors words with phrase Mikuru Asahina",
    }

    config = ModuleConfig(
        ConfigValue(
            "Ignored_chats", _DEFAULT_IGNORED,
            description="Игнорируемые чаты (id через запятую, цензура там не работает)",
            validator=String(),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_mikuru": "Начать/остановить цензурирование",
            "cmd_ignore": "[id/@] — добавить/убрать чат из игнорируемых (без аргумента — текущий)",
            "mikuru": EMOJI["sparkle"] + " | <b><i>Я не могу сказать тебе это, п-п-потому что это с-секретные сведения</i></b>",
            "adult_mikuru": EMOJI["folder"] + " | <b><i>Т-ты и так м-много з-знаешь...</i></b>",
            "ignored": EMOJI["check"] + " | <b><i>Т-ты можешь говорить о с-секретных сведениях в этом чате</i></b>",
            "unignored": EMOJI["shield"] + " | <b><i>Ты не можешь говорить в этом чате п-потому что с-секретные сведения</i></b>",
            "classified_information": "<b>секретные сведения</b>",
            "no_words": EMOJI["warning"] + " | <b><i>С-список слов не загрузился, п-проверь сеть и aiohttp</i></b>",
        },
        "en": {
            "cmd_mikuru": "Start/stop censoring",
            "cmd_ignore": "[id/@] — add/remove chat from ignored list (no arg = current chat)",
            "mikuru": EMOJI["sparkle"] + " | <b><i>I cant say this is for u, b-because this is c-classified information</i></b>",
            "adult_mikuru": EMOJI["folder"] + " | <b><i>Y-you already k-know s-so much...</i></b>",
            "ignored": EMOJI["check"] + " | <b><i>Y-you can talk about c-classified information in this chat</i></b>",
            "unignored": EMOJI["shield"] + " | <b><i>You cant speak in this chat b-because c-classified information</i></b>",
            "classified_information": "<b>classified information</b>",
            "no_words": EMOJI["warning"] + " | <b><i>W-word list failed to load, check network and aiohttp</i></b>",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.bad_words: Optional[re.Pattern] = None
        self._enabled = False

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        state = await self._db_get_json("state", {})
        self._enabled = bool(state.get("mikuru_state")) if isinstance(state, dict) else False
        await self.load_words()

    async def load_words(self) -> None:
        words = set()
        try:
            import aiohttp
            timeout = aiohttp.ClientTimeout(total=20)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                for url in _WORD_URLS:
                    try:
                        async with session.get(url) as resp:
                            if resp.status != 200:
                                continue
                            text = await resp.text()
                        for line in text.splitlines():
                            w = line.strip().lower()
                            if w:
                                words.add(w)
                    except Exception:
                        pass
        except Exception:
            pass
        if words:
            self.bad_words = re.compile(
                r"\b(" + "|".join(map(re.escape, sorted(words))) + r")\b",
                re.IGNORECASE)
        else:
            self.bad_words = None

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

    def _cfg(self, key: str, default: str = "") -> str:
        try:
            value = self.config.get(key)
        except Exception:
            value = None
        return default if value is None else str(value)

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

    def _store_config_schema(self) -> None:
        try:
            self.kernel.store_module_config_schema(self.name, self.config)
        except Exception:
            pass

    # ---------- helpers ----------
    def _ignored_chats(self) -> List[int]:
        result = []
        for part in re.split(r"[,\s]+", self._cfg("Ignored_chats")):
            part = part.strip()
            if not part:
                continue
            try:
                result.append(int(part))
            except ValueError:
                continue
        return result

    async def _save_state(self) -> None:
        await self._db_set_json("state", {"mikuru_state": self._enabled})

    # ---------- commands ----------
    @command("mikuru",
             doc_ru="Начать/остановить цензурирование",
             doc_en="Start/stop censoring")
    async def cmd_mikuru(self, event) -> None:
        if self._enabled:
            self._enabled = False
            await self._save_state()
            await self._answer(event, self._s("adult_mikuru"))
        else:
            if not self.bad_words:
                await self.load_words()
            self._enabled = True
            await self._save_state()
            text = self._s("mikuru")
            if not self.bad_words:
                text += "\n" + self._s("no_words")
            await self._answer(event, text)

    @command("ignore",
             doc_ru="[id/@] — добавить/убрать чат из игнорируемых (без аргумента — текущий)",
             doc_en="[id/@] — add/remove chat from ignored list (no arg = current chat)")
    async def cmd_ignore(self, event) -> None:
        message = self._msg(event)
        args = self._args_raw(event).strip()
        if not args:
            target = getattr(event, "chat_id", None) or message.chat_id
        else:
            target = None
            try:
                target = int(args)
            except ValueError:
                try:
                    entity = await self.client.get_entity(args)
                    target = int(getattr(entity, "id", 0) or 0) or None
                    # Для каналов/супергрупп chat_id идёт с префиксом -100.
                    if target and type(entity).__name__ == "Channel":
                        target = int(f"-100{target}")
                except Exception:
                    target = None
            if not target:
                await self._answer(event, self._s("no_words"))
                return
        ignored = self._ignored_chats()
        if target in ignored:
            ignored.remove(target)
            await self._set_config(
                "Ignored_chats", ",".join(str(x) for x in ignored))
            await self._answer(event, self._s("unignored"))
        else:
            ignored.append(int(target))
            await self._set_config(
                "Ignored_chats", ",".join(str(x) for x in ignored))
            await self._answer(event, self._s("ignored"))

    # ---------- watcher ----------
    @watcher()
    async def mikuru_watcher(self, event) -> None:
        if not self._enabled or not self.bad_words:
            return
        message = self._msg(event)
        if not getattr(message, "out", False):
            return
        text = getattr(message, "raw_text", None) or getattr(
            message, "text", None)
        if not text:
            return
        chat_id = getattr(message, "chat_id", None)
        sender_id = getattr(message, "sender_id", None)
        ignored = self._ignored_chats()
        if chat_id in ignored or sender_id in ignored:
            return
        if not self.bad_words.search(text):
            return
        # Экранируем исходный текст, подставляем разметку только замены.
        censored = self.bad_words.sub(
            self._s("classified_information"), html.escape(text))
        try:
            await message.edit(censored, parse_mode="html")
        except Exception:
            try:
                await message.delete()
                await self.client.send_message(
                    chat_id, censored, parse_mode="html")
            except Exception:
                pass
