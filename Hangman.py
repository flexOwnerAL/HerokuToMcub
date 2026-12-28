# meta developer: @H_SunMods && ported to mcub by @rootslop
# meta pic: https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Hangman/10.png
# meta banner: https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Hangman/10.png
# meta fhsdesc: Game, Игра, Hangman, Висилица
# requires: aiohttp

# name: Hangman
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Висилица с кнопками-буквами и картинками стадий (нативный порт под MCUB)
"""
Hangman — нативный MCUB-fork порт модуля @H_SunMods.

Игра «Висилица»: слово тянется из words.txt репозитория оригинала
(фолбэк — три слова из оригинала), буквы нажимаются кнопками
rich-формы, угаданные подсвечены success, промахи — danger,
стадия виселицы картинкой (<img> в rich-форме), 10 промахов — конец.
Состояние партии по чатам хранится в db модуля.

Команды (префикс свой, динамический):
  hangman (алиас oleg) — начать виселицу

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import html
import json
import logging
import random
import re
from typing import Any, Dict, List

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import Choice, ConfigValue, ModuleConfig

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

_WORDS_URL = ("https://github.com/SunnexGB/Heroku-Modules/raw/refs/heads/"
              "main/Assets/Hangman/words.txt")
_FALLBACK_WORDS = ["СЛЕНДЕРМЕН", "КАЗИНО", "АЗАРТ"]
_LETTERS = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ"


class Hangman(ModuleBase):
    name = "Hangman"
    version = "1.0.1"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Висилица с кнопками-буквами и картинками стадий",
        "en": "Hangman game with letter buttons and stage pictures",
    }

    config = ModuleConfig(
        ConfigValue(
            "allow_others", "true",
            description="Разрешить другим участникам чата нажимать буквы, true/false",
            validator=Choice(choices=["true", "false"]),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_hangman": "Начать виселицу (алиас oleg)",
            "cmd_oleg": "Начать виселицу (алиас hangman)",
            "caption": "<b>{word}</b>",
            "won": EMOJI["check"] + " <b>{word}</b>",
            "over": EMOJI["error"] + " Игра окончена. Слово было: <b>{word}</b>",
            "already": "Сосиски свои ебаные убрал от этой буквы!",
            "no_game": "Игра уже закончена, начни новую",
            "not_yours": "Это не твоя партия",
        },
        "en": {
            "cmd_hangman": "Start hangman game (alias oleg)",
            "cmd_oleg": "Start hangman game (alias hangman)",
            "caption": "<b>{word}</b>",
            "won": EMOJI["check"] + " <b>{word}</b>",
            "over": EMOJI["error"] + " Game over. The word was: <b>{word}</b>",
            "already": "Get your sausages off this letter!",
            "no_game": "The game is already over, start a new one",
            "not_yours": "This is not your game",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    HangmanLives = [
        "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Hangman/full_hp.png",
        "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Hangman/1.png",
        "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Hangman/2.png",
        "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Hangman/3.png",
        "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Hangman/4.png",
        "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Hangman/5.png",
        "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Hangman/6.png",
        "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Hangman/7.png",
        "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Hangman/8.png",
        "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Hangman/9.png",
        "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Hangman/10.png",
    ]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.words: List[str] = list(_FALLBACK_WORDS)
        self._games: Dict[str, Dict[str, Any]] = {}
        self._owner_id = 0

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        data = await self._db_get_json("games", {})
        self._games = data if isinstance(data, dict) else {}
        try:
            me = await self.client.get_me()
            self._owner_id = int(getattr(me, "id", 0) or 0)
        except Exception:
            pass
        await self.load_words()

    async def load_words(self) -> None:
        try:
            import aiohttp
            timeout = aiohttp.ClientTimeout(total=15)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(_WORDS_URL) as resp:
                    resp.raise_for_status()
                    text = await resp.text()
            words = [w.strip().upper() for w in text.splitlines() if w.strip()]
            if words:
                self.words = words
        except Exception:
            self.words = list(_FALLBACK_WORDS)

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

    def _cfg_flag(self, key: str, default: bool = False) -> bool:
        value = self._cfg(key, "true" if default else "false")
        return value.strip().lower() in ("true", "1", "yes", "on", "да")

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

    # ----- rich forms / buttons (как в 2048Game) -----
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
        try:
            return self.Button.rich.inline(label, callback, **kwargs)
        except Exception:
            kwargs.pop("style", None)
            try:
                return self.Button.rich.inline(label, callback, **kwargs)
            except Exception:
                return f"<tg-badge>{html.escape(str(label))}</tg-badge>"

    @staticmethod
    def _richify(text: str) -> str:
        # В rich-форме href-эмодзи не рендерится, нужен tg-emoji внутри ссылки.
        text = _HREF_EMOJI_RE.sub(
            lambda m: (f'<a href="tg://emoji?id={m.group(1)}">'
                       f'<tg-emoji emoji-id="{m.group(1)}">{m.group(2)}'
                       f'</tg-emoji></a>'),
            str(text))
        return text.replace("\n", "<br/>")

    def _rich_html(self, text: str, rows=None, photo: str | None = None) -> str:
        parts = []
        if photo:
            parts.append(
                f'<p><img src="{html.escape(str(photo), quote=True)}"/></p>')
        parts.append(f"<p>{self._richify(text)}</p>")
        for row in rows or []:
            buttons = []
            for btn in row:
                if isinstance(btn, dict):
                    buttons.append(self._rich_button(
                        btn.get("text", ""), btn.get("callback"),
                        tuple(btn.get("args") or ()),
                        style=btn.get("style")))
                else:
                    buttons.append(str(btn))
            if buttons:
                parts.append(f"<p>{' '.join(buttons)}</p>")
        return "".join(parts)

    async def _send_form(self, event, text: str, rows=None,
                         ttl: int = 86400, photo: str | None = None) -> bool:
        """Rich-форма с кнопками в чат команды. False -> текст без кнопок."""
        chat_id = getattr(event, "chat_id", None) or getattr(
            self._msg(event), "chat_id", None)
        try:
            rich_form = getattr(self.subinline, "rich_form", None)
            if rich_form is not None and chat_id:
                success, _msg = await rich_form(
                    chat_id, self._rich_html(text, rows, photo=photo), ttl=ttl)
                if success:
                    try:
                        await self._msg(event).delete()
                    except Exception:
                        pass
                    return True
        except Exception as e:
            logger.warning("%s: rich form failed: %s", self.name, e)
        await self._answer(event, text)
        return False

    async def _edit_call(self, call, text: str, rows=None,
                         photo: str | None = None) -> bool:
        rich_html = self._rich_html(text, rows, photo=photo)
        try:
            edit_rich = getattr(call, "edit_rich", None)
            if edit_rich is not None:
                await edit_rich(html=rich_html)
                return True
        except Exception as e:
            if "MessageNotModified" in type(e).__name__:
                return True
            logger.warning("%s: panel edit failed: %s", self.name, e)
        try:
            from core.lib.types.inline_message import InlineMessage
            await InlineMessage.from_event(
                call, kernel=self.kernel).edit_rich(html=rich_html)
            return True
        except Exception as e:
            if "MessageNotModified" in type(e).__name__:
                return True
            logger.warning("%s: panel edit fallback failed: %s", self.name, e)
            return False

    @staticmethod
    async def _answer_call(call, text: str = "", alert: bool = False) -> None:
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

    @staticmethod
    def _caller_obj(call):
        user = getattr(call, "from_user", None)
        if user is not None:
            return user
        for attr in ("_call", "_query", "callback_query", "event", "query"):
            raw = getattr(call, attr, None)
            if raw is not None:
                user = getattr(raw, "from_user", None)
                if user is not None:
                    return user
        return None

    @classmethod
    def _caller_id_of(cls, call) -> int:
        user = cls._caller_obj(call)
        if isinstance(user, int):
            return user
        if isinstance(user, dict):
            return int(user.get("id", 0) or 0)
        uid = getattr(user, "id", None) if user is not None else None
        if uid is None:
            for attr in ("user_id", "sender_id"):
                uid = getattr(call, attr, None)
                if uid:
                    break
        if not uid:
            for attr in ("_call", "_query", "callback_query", "event", "query"):
                raw = getattr(call, attr, None)
                if raw is not None:
                    uid = getattr(raw, "user_id", None) or getattr(
                        raw, "sender_id", None)
                    if uid:
                        break
        try:
            return int(uid or 0)
        except (TypeError, ValueError):
            return 0

    # ---------- game ----------
    @staticmethod
    def field_w_letters(word: str, guessed) -> str:
        return " ".join(l if l in guessed else "_" for l in word)

    def caption(self, state: Dict[str, Any]) -> str:
        return self._s("caption").format(
            word=self.field_w_letters(state["word"], state["guessed"]))

    def russian_letters(self, state: Dict[str, Any], chat_id: int):
        guessed = state["guessed"]
        wrong = state["wrong"]
        rows = []
        for i in range(0, len(_LETTERS), 8):
            row = []
            for letter in _LETTERS[i:i + 8]:
                btn = {"text": letter, "callback": self.on_letter,
                       "args": (chat_id, letter)}
                if letter in guessed:
                    btn["style"] = "success"
                elif letter in wrong:
                    btn["style"] = "danger"
                row.append(btn)
            rows.append(row)
        return rows

    async def _save_games(self) -> None:
        await self._db_set_json("games", self._games)

    async def on_letter(self, call, chat_id: int, letter: str) -> None:
        letter = str(letter).upper()
        state = self._games.get(str(chat_id))
        if not state:
            await self._answer_call(call, self._s("no_game"), alert=True)
            return
        if not self._cfg_flag("allow_others", True):
            caller = self._caller_id_of(call)
            if caller and self._owner_id and caller != self._owner_id:
                await self._answer_call(call, self._s("not_yours"), alert=True)
                return
        if letter in state["guessed"] or letter in state["wrong"]:
            await self._answer_call(call, self._s("already"), alert=True)
            return

        if letter in state["word"]:
            state["guessed"].append(letter)
            if "_" not in self.field_w_letters(state["word"], state["guessed"]):
                word = state["word"]
                self._games.pop(str(chat_id), None)
                await self._save_games()
                await self._answer_call(call)
                await self._edit_call(
                    call, self._s("won").format(word=html.escape(word)))
                return
            await self._save_games()
            await self._answer_call(call)
            stage = min(len(state["wrong"]), len(self.HangmanLives) - 1)
            await self._edit_call(
                call, self.caption(state),
                rows=self.russian_letters(state, chat_id),
                photo=self.HangmanLives[stage])
        else:
            state["wrong"].append(letter)
            wrong_count = len(state["wrong"])
            stage = min(wrong_count, len(self.HangmanLives) - 1)
            if wrong_count >= 10:
                word = state["word"]
                self._games.pop(str(chat_id), None)
                await self._save_games()
                await self._answer_call(call)
                await self._edit_call(
                    call, self._s("over").format(word=html.escape(word)),
                    photo=self.HangmanLives[stage])
                return
            await self._save_games()
            await self._answer_call(call)
            await self._edit_call(
                call, self.caption(state),
                rows=self.russian_letters(state, chat_id),
                photo=self.HangmanLives[stage])

    @command("hangman", alias=["oleg"],
             doc_ru="Начать виселицу",
             doc_en="Start hangman game")
    async def cmd_hangman(self, event) -> None:
        message = self._msg(event)
        chat_id = getattr(event, "chat_id", None) or message.chat_id
        if not self.words:
            await self.load_words()
        word = random.choice(self.words or _FALLBACK_WORDS)
        state = {"word": word, "guessed": [], "wrong": []}
        self._games[str(chat_id)] = state
        await self._save_games()
        await self._send_form(
            event, self.caption(state),
            rows=self.russian_letters(state, chat_id),
            photo=self.HangmanLives[0])
