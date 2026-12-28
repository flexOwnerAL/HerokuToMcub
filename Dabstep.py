# meta developer: @Scp079TheOldAi && ported to mcub by @rootslop

# name: Dabstep
# author: @Scp079TheOldAi && ported to mcub by @rootslop
# version: 1.0.3
# description: Добавляет «Дабстеп» (или свои слова) в конец исходящих сообщений (нативный порт под MCUB)
"""
Dabstep — нативный MCUB-fork порт модуля @Scp079TheOldAi.
(Баннера в оригинале не было, поэтому meta banner здесь нет.)

С заданным шансом дописывает слово в конец твоих исходящих сообщений.
Включается отдельно по чатам или глобально в конфиге; слова, шанс по
умолчанию и игнор бот-команд — в конфиге модуля. Команды юзербота и
ботов не трогает. Премиум-эмодзи в сообщениях модуля — href-форма.

Команды (префикс свой, динамический):
  dabstep / дабстеп [1-100|статус|хелп] — вкл/выкл, шанс, статус
  dabstepchance / дабстеппроц <1-100>   — шанс в текущем чате

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import html
import json
import logging
import random
import re
from typing import Any

from core.lib.loader.module_base import ModuleBase, command, watcher
from core.lib.loader.module_config import ConfigValue, ModuleConfig, String

logger = logging.getLogger(__name__)

# Премиум-эмодзи Material Expressive, реальные ID (пул как в firstcomment).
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
# href-форма для обычных сообщений модуля.
EMOJI = {
    key: f'<a href="tg://emoji?id={emoji_id}">{char}</a>'
    for key, (emoji_id, char) in _EMOJI_IDS.items()
}
_HREF_EMOJI_RE = re.compile(
    r'<a\s+href=["\']tg://emoji\?id=(\d+)["\']\s*>(.*?)</a>', re.S)


class Dabstep(ModuleBase):
    name = "Dabstep"
    version = "1.0.2"
    author = "@Scp079TheOldAi && ported to mcub by @rootslop"
    description = {
        "ru": "Добавляет «Дабстеп» (или свои слова) в конец исходящих сообщений",
        "en": "Appends «Дабстеп» (or custom words) to the end of your outgoing messages",
    }

    # Слова — через запятую/точку с запятой/по строкам, выбирается случайное.
    config = ModuleConfig(
        ConfigValue(
            "default_chance", "50",
            description="Шанс срабатывания по умолчанию (1-100%) для новых чатов и глобального режима",
            validator=String(),
        ),
        ConfigValue(
            "words", "Дабстеп",
            description="Слово или список слов (через запятую) для добавления в конец сообщения",
            validator=String(),
        ),
        ConfigValue(
            "global_enabled", "false",
            description="Включить во всех чатах по умолчанию, true/false (можно отдельно выключать в конкретных чатах)",
            validator=String(),
        ),
        ConfigValue(
            "ignore_bot_commands", "true",
            description="Игнорировать команды ботов, начинающиеся с /, true/false",
            validator=String(),
        ),
    )

    _ui_texts = {
        "ru": {'status_on': '<a href="tg://emoji?id=5118861066981344121">✅</a> <b>Дабстеп включён</b> в этом чате (шанс: <code>{}%</code>)', 'status_off': '<a href="tg://emoji?id=5350363386238512939">🔘</a> <b>Дабстеп выключен</b> в этом чате', 'chance_set_on': '<a href="tg://emoji?id=5118861066981344121">✅</a> Шанс в этом чате установлен на <code>{}%</code> (модуль <b>включён</b>)', 'chance_set_off': '<a href="tg://emoji?id=5118861066981344121">✅</a> Шанс в этом чате установлен на <code>{}%</code>\n<a href="tg://emoji?id=5352775628850505976">💫</a> <i>Сейчас модуль в этом чате выключен — включи командой <code>{}дабстеп</code>.</i>', 'invalid_chance': '<a href="tg://emoji?id=5348171325124943057">🔺</a> Укажи число от <code>1</code> до <code>100</code>.', 'status_info': '<a href="tg://emoji?id=5348038425951904524">🎚️</a> <b>Статус модуля Дабстеп</b>\n\n• <b>Текущий чат:</b> {state}\n• <b>Шанс:</b> <code>{chance}%</code>\n• <b>Глобальный режим:</b> {global_state}\n• <b>Слова:</b> {words}\n• <b>Активных чатов:</b> <code>{active_count}</code>', 'state_on': '<a href="tg://emoji?id=5118861066981344121">✅</a> включён', 'state_off': '<a href="tg://emoji?id=5350363386238512939">🔘</a> выключен', 'state_on_global': '<a href="tg://emoji?id=5118861066981344121">✅</a> включён (глобально)', 'help': '<a href="tg://emoji?id=5352957447701047124">📝</a> <b>Команды модуля Дабстеп:</b>\n• <code>{prefix}дабстеп</code> — вкл/выкл в текущем чате\n• <code>{prefix}дабстеп &lt;1-100&gt;</code> — задать шанс в текущем чате\n• <code>{prefix}дабстеп статус</code> — показать статус и настройки\n• <code>{prefix}config Dabstep</code> — настроить слова, шанс по умолчанию и глобальный режим', '_cfg_default_chance': 'Шанс срабатывания по умолчанию (1-100%) для новых чатов и глобального режима', '_cfg_words': 'Слово или список слов для добавления в конец сообщения (выбирается случайно)', '_cfg_global_enabled': 'Включить во всех чатах по умолчанию (можно отдельно выключать в конкретных чатах)', '_cfg_ignore_bot_commands': 'Игнорировать команды ботов, начинающиеся с /', 'cmd_dabstep': '[1-100 | статус | хелп] — вкл/выкл, задать шанс или посмотреть статус', 'cmd_dabstepchance': '<1-100> — установить шанс добавления слова в текущем чате'},
        "en": {'status_on': '<a href="tg://emoji?id=5118861066981344121">✅</a> <b>Dabstep enabled</b> in this chat (chance: <code>{}%</code>)', 'status_off': '<a href="tg://emoji?id=5350363386238512939">🔘</a> <b>Dabstep disabled</b> in this chat', 'chance_set_on': '<a href="tg://emoji?id=5118861066981344121">✅</a> Chance in this chat set to <code>{}%</code> (module is <b>enabled</b>)', 'chance_set_off': '<a href="tg://emoji?id=5118861066981344121">✅</a> Chance in this chat set to <code>{}%</code>\n<a href="tg://emoji?id=5352775628850505976">💫</a> <i>Module is currently disabled in this chat — use <code>{}dabstep</code> to enable it.</i>', 'invalid_chance': '<a href="tg://emoji?id=5348171325124943057">🔺</a> Please specify a number from <code>1</code> to <code>100</code>.', 'status_info': '<a href="tg://emoji?id=5348038425951904524">🎚️</a> <b>Dabstep status</b>\n\n• <b>This chat:</b> {state}\n• <b>Chance:</b> <code>{chance}%</code>\n• <b>Global mode:</b> {global_state}\n• <b>Words:</b> {words}\n• <b>Active chats:</b> <code>{active_count}</code>', 'state_on': '<a href="tg://emoji?id=5118861066981344121">✅</a> enabled', 'state_off': '<a href="tg://emoji?id=5350363386238512939">🔘</a> disabled', 'state_on_global': '<a href="tg://emoji?id=5118861066981344121">✅</a> enabled (global)', 'help': '<a href="tg://emoji?id=5352957447701047124">📝</a> <b>Dabstep commands:</b>\n• <code>{prefix}dabstep</code> — toggle in current chat\n• <code>{prefix}dabstep &lt;1-100&gt;</code> — set chance in current chat\n• <code>{prefix}dabstep status</code> — show status &amp; settings\n• <code>{prefix}config Dabstep</code> — change words, default chance &amp; global mode', '_cfg_default_chance': 'Default trigger chance (1-100%) for newly enabled chats and global mode', '_cfg_words': 'Word(s) appended to messages (picked randomly if multiple)', '_cfg_global_enabled': 'Enable in all chats by default (can still be disabled per chat)', '_cfg_ignore_bot_commands': 'Ignore messages starting with / (bot commands)', 'cmd_dabstep': '[1-100 | status | help] — toggle, set chance or view status in current chat', 'cmd_dabstepchance': '<1-100> — set trigger chance in current chat'},
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Ключи всегда строки (JSON в БД сериализует ключи словарей в str)
        self._settings: dict[str, dict[str, Any]] = {}

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        raw = await self._db_get_json("chat_settings", {})
        cleaned: dict[str, dict[str, Any]] = {}
        if isinstance(raw, dict):
            for k, v in raw.items():
                if not isinstance(v, dict):
                    continue
                try:
                    chance = max(1, min(100, int(v.get("chance", 50))))
                except (TypeError, ValueError):
                    chance = self._cfg_int("default_chance", 50, 1, 100)
                cleaned[str(k)] = {
                    "enabled": bool(v.get("enabled", False)),
                    "chance": chance,
                }
        self._settings = cleaned
        if cleaned != raw:
            await self._save_settings()

    async def _save_settings(self) -> None:
        await self._db_set_json("chat_settings", self._settings)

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

    def _cfg_int(self, key: str, default: int,
                 lo: int | None = None, hi: int | None = None) -> int:
        try:
            value = int(float(str(self._cfg(key, str(default))).replace(",", ".")))
        except (TypeError, ValueError):
            value = default
        if lo is not None:
            value = max(lo, value)
        if hi is not None:
            value = min(hi, value)
        return value

    def _cfg_float(self, key: str, default: float,
                   lo: float | None = None, hi: float | None = None) -> float:
        try:
            value = float(str(self._cfg(key, str(default))).replace(",", "."))
        except (TypeError, ValueError):
            value = default
        if lo is not None:
            value = max(lo, value)
        if hi is not None:
            value = min(hi, value)
        return value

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

    # ----- rich forms / buttons (как в FirstComment) -----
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
        # Без allow_user: кнопки этих модулей должны нажимать другие юзеры,
        # доступ проверяют сами callback-и по id нажавшего.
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

    def _rich_html(self, text: str, rows=None) -> str:
        parts = [f"<p>{self._richify(text)}</p>"]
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
                         ttl: int = 3600) -> bool:
        """Rich-форма с кнопками в чат команды. False -> текст без кнопок."""
        chat_id = getattr(event, "chat_id", None) or getattr(
            self._msg(event), "chat_id", None)
        try:
            rich_form = getattr(self.subinline, "rich_form", None)
            if rich_form is not None and chat_id:
                success, _msg = await rich_form(
                    chat_id, self._rich_html(text, rows), ttl=ttl)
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

    async def _edit_call(self, call, text: str, rows=None) -> bool:
        rich_html = self._rich_html(text, rows)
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

    def _chat_key(self, message) -> str:
        chat_id = getattr(message, "chat_id", None)
        return str(chat_id)

    def _get_effective_state(self, chat_key: str) -> Tuple[bool, int, bool]:
        """Возвращает (enabled, chance, is_via_global)."""
        entry = self._settings.get(chat_key)
        if entry is not None:
            return bool(entry["enabled"]), int(entry["chance"]), False
        if self._cfg_flag("global_enabled", False):
            return True, self._cfg_int("default_chance", 50, 1, 100), True
        return False, self._cfg_int("default_chance", 50, 1, 100), False

    def _get_words(self) -> List[str]:
        raw = re.split(r"[,;\n]", self._cfg("words", "Дабстеп"))
        if isinstance(raw, str):
            words = [raw.strip()] if raw.strip() else []
        elif isinstance(raw, (list, tuple, set)):
            words = [str(w).strip() for w in raw if str(w).strip()]
        else:
            words = []
        return words or ["Дабстеп"]

    def _is_command_message(self, raw_text: str) -> bool:
        """Отличает реальные команды юзербота и ботов от обычных сообщений вроде «...» или «.да»."""
        stripped = raw_text.lstrip()
        if not stripped:
            return False

        # Команды Telegram-ботов (/start, /help@bot)
        if (
            self._cfg_flag("ignore_bot_commands", True)
            and stripped.startswith("/")
            and len(stripped) > 1
            and stripped[1].isalnum()
        ):
            return True

        prefix = self._p()
        if not prefix or not stripped.startswith(prefix):
            return False

        after = stripped[len(prefix) :]
        if not after or after[0].isspace():
            return False
        # Многоточие «...» или повторяющийся символ префикса — не команда
        if after[0] == prefix[0]:
            return False

        cmd_token = after.split(maxsplit=1)[0].lower()
        allmodules = getattr(self, "allmodules", None)
        commands = getattr(allmodules, "commands", None)
        if isinstance(commands, dict) and commands:
            if cmd_token in commands:
                return True
            aliases = getattr(allmodules, "aliases", None)
            if isinstance(aliases, dict) and cmd_token in aliases:
                return True
            return False

        # Безопасный fallback, если список команд недоступен
        return after[0].isalnum()

    async def _set_chance(self, message, raw_value: str):
        try:
            chance = int(raw_value.strip())
            if not 1 <= chance <= 100:
                raise ValueError
        except ValueError:
            await self._answer(message, self._s("invalid_chance"))
            return

        chat_key = self._chat_key(message)
        if chat_key not in self._settings:
            # Новый чат: сразу включаем с заданным шансом
            self._settings[chat_key] = {"enabled": True, "chance": chance}
        else:
            self._settings[chat_key]["chance"] = chance

        await self._save_settings()
        if self._settings[chat_key]["enabled"]:
            await self._answer(message, self._s("chance_set_on").format(chance))
        else:
            await self._answer(
                message,
                self._s("chance_set_off").format(chance, self._p()),
            )

    @command("dabstep",
             doc_ru="[1-100 | статус | хелп] — вкл/выкл, задать шанс или посмотреть статус",
             doc_en="[1-100 | status | help] — toggle, set chance or view status in current chat")
    async def cmd_dabstep(self, message):
        """[1-100 | status | help] — toggle, set chance or view status in current chat"""
        message = self._msg(message)
        args = self._args_raw(message).strip()
        low = args.lower()

        if low in ("статус", "status", "info", "инфо"):
            chat_key = self._chat_key(message)
            enabled, chance, via_global = self._get_effective_state(chat_key)
            if enabled:
                state_s = self._s("state_on_global" if via_global else "state_on")
            else:
                state_s = self._s("state_off")
            global_s = self._s(
                "state_on" if self._cfg_flag("global_enabled", False) else "state_off"
            )
            words_s = ", ".join(
                f"<code>{html.escape(w)}</code>" for w in self._get_words()
            )
            active_count = sum(
                1 for cfg in self._settings.values() if cfg.get("enabled")
            )
            await self._answer(
                message,
                self._s("status_info").format(
                    state=state_s,
                    chance=chance,
                    global_state=global_s,
                    words=words_s,
                    active_count=active_count,
                ),
            )
            return

        if low in ("хелп", "help", "?"):
            await self._answer(
                message, self._s("help").format(prefix=self._p())
            )
            return

        if args:
            await self._set_chance(message, args)
            return

        # Без аргументов — переключаем состояние в текущем чате
        chat_key = self._chat_key(message)
        currently_enabled, chance, _ = self._get_effective_state(chat_key)
        new_enabled = not currently_enabled
        self._settings[chat_key] = {"enabled": new_enabled, "chance": chance}
        await self._save_settings()

        if new_enabled:
            await self._answer(message, self._s("status_on").format(chance))
        else:
            await self._answer(message, self._s("status_off"))

    @command("dabstepchance",
             doc_ru="<1-100> — установить шанс добавления слова в текущем чате",
             doc_en="<1-100> — set trigger chance in current chat")
    async def cmd_dabstepchance(self, message):
        """<1-100> — set trigger chance in current chat"""
        message = self._msg(message)
        await self._set_chance(message, self._args_raw(message))

    @watcher()
    async def dabstep_watcher(self, event):
        """Добавляет выбранное слово в конец исходящих сообщений с заданным шансом."""
        message = self._msg(event)
        if not getattr(message, "out", False):
            return
        # Пересланные, инлайн-ботовые и сервисные сообщения редактировать нельзя
        if (
            getattr(message, "fwd_from", None)
            or getattr(message, "via_bot_id", None)
            or getattr(message, "action", None)
        ):
            return

        raw_text = getattr(message, "raw_text", None) or ""
        if not raw_text.strip():
            return

        if self._is_command_message(raw_text):
            return

        chat_key = self._chat_key(message)
        enabled, chance, _ = self._get_effective_state(chat_key)
        if not enabled:
            return

        words = self._get_words()
        # Не дописываем повторно, если сообщение уже заканчивается на одно из слов
        raw_clean = raw_text.rstrip()
        raw_low = raw_clean.lower()
        if any(raw_low.endswith(w.lower()) for w in words):
            return

        word = random.choice(words)

        # Проверяем лимит Telegram по длине чистого текста (подпись к медиа = 1024, текст/превью ссылки = 4096)
        has_caption_media = bool(getattr(message, "media", None)) and not getattr(
            message, "web_preview", None
        )
        max_len = 1024 if has_caption_media else 4096
        if len(raw_clean) + 1 + len(word) > max_len:
            return

        if random.randint(1, 100) > chance:
            return

        # Правим raw-текст с исходными entities: форматирование и
        # премиум-эмодзи сообщения сохраняются как были.
        new_text = f"{raw_clean} {word}"
        try:
            entities = list(getattr(message, "entities", None) or [])
            if entities:
                await message.edit(new_text, formatting_entities=entities)
            else:
                await message.edit(new_text)
        except Exception:
            pass

    @command("дабстеп",
             doc_ru="[1-100 | статус | хелп] — вкл/выкл, задать шанс или посмотреть статус",
             doc_en="[1-100 | status | help] — toggle, set chance or view status in current chat")
    async def cmd_dabstep_ru(self, message):
        message = self._msg(message)
        await self.cmd_dabstep(message)

    @command("дабстеппроц",
             doc_ru="<1-100> — установить шанс добавления слова в текущем чате",
             doc_en="<1-100> — set trigger chance in current chat")
    async def cmd_dabstepchance_ru(self, message):
        message = self._msg(message)
        await self.cmd_dabstepchance(message)
