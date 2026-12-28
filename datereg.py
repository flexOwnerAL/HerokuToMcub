# Based on telegram-id-age-research by sepiol026-wq
# https://github.com/sepiol026-wq/telegram-id-age-research
# Copyright (C) sepiol026-wq
# See https://www.gnu.org/licenses/agpl-3.0.html

# meta banner: https://github.com/SunnexGB/Heroku-Modules/blob/main/Assets/DateReg/DateReg.png?raw=true
# meta pic: https://github.com/SunnexGB/Heroku-Modules/blob/main/Assets/DateReg/DateReg.png?raw=true
# meta developer: @H_SunMods && ported to mcub by @rootslop

# name: Datereg
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Примерная дата регистрации аккаунта Telegram по ID (нативный порт под MCUB)
"""
Datereg — нативный MCUB-fork порт модуля @H_SunMods.

Примерная дата регистрации аккаунта по числовому ID: ответом на
сообщение, по ID или по @username. Оригинал тянул внешнюю либу
datelib.py с GitHub при загрузке — в порте вместо этого встроенная
таблица опорных точек ID->дата и линейная интерполяция между ними,
поэтому оценка грубее оригинальной, особенно за 2017-2021 годы.
Диапазон и погрешность показываются честно.

Inline-хендлер и switch-inline кнопка оригинала в MCUB не перенесены.

Команды (префикс свой, динамический):
  datereg [id/@username] — дата регистрации (или ответом)

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import re
from typing import Any

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import Choice, ConfigValue, ModuleConfig, String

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


class _McubAdapter:
    """Общий MCUB-адаптер порта: префикс, тексты, ответы, rich-формы."""

    _ui_texts: dict = {"ru": {}, "en": {}}
    _cmd_texts: dict = {"ru": {}, "en": {}}
    strings = _cmd_texts  # MCUB descriptions; UI reads _cmd_texts (self._cmd_texts is replaced by MCUB)

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()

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
        for table_src in (self._ui_texts, self._cmd_texts):
            table = table_src.get(lang) or {}
            if key in table:
                return table[key]
        for fallback in ("ru", "en"):
            for table_src in (self._ui_texts, self._cmd_texts):
                table = table_src.get(fallback) or {}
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

    def _cfg_int(self, key: str, default: int, lo=None, hi=None) -> int:
        try:
            value = int(float(str(self._cfg(key, str(default))).replace(",", ".")))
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
                "save", "apply", "enable", "search", "найти")):
            return "success"
        if "move" not in cb and (
                any(w in text or w in cb for w in (
                    "назад", "вернуться", "back", "return", "prev",
                    "next", "page")) or any(
                    m in text for m in ("◀", "🔙", "«", "↩", "◄", "►", "⮜", "⮞"))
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

    def _rich_html(self, text: str, rows=None) -> str:
        parts = [f"<p>{self._richify(text)}</p>"]
        for row in rows or []:
            buttons = []
            for btn in row:
                if isinstance(btn, dict):
                    if btn.get("url"):
                        buttons.append(
                            f'<a href="{html.escape(str(btn["url"]), quote=True)}">'
                            f'{html.escape(str(btn.get("text", "")))}</a>')
                    else:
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
        return await self._send_rich(event, self._rich_html(text, rows),
                                     fallback_text=text, ttl=ttl)

    async def _send_rich(self, event, rich_html: str, rows=None,
                         fallback_text: str = "", ttl: int = 3600) -> bool:
        if rows:
            rich_html = rich_html + self._rich_html("", rows)
        chat_id = None
        if event is not None:
            chat_id = getattr(event, "chat_id", None) or getattr(
                self._msg(event), "chat_id", None)
        try:
            rich_form = getattr(self.subinline, "rich_form", None)
            if rich_form is not None and chat_id:
                success, _msg = await rich_form(chat_id, rich_html, ttl=ttl)
                if success:
                    try:
                        await self._msg(event).delete()
                    except Exception:
                        pass
                    return True
        except Exception as e:
            logger.warning("%s: rich form failed: %s", self.name, e)
        if event is not None and fallback_text:
            await self._answer(event, fallback_text)
        return False

    async def _edit_call(self, call, text: str, rows=None) -> bool:
        return await self._edit_call_rich(call, self._rich_html(text, rows))

    async def _edit_call_rich(self, call, rich_html: str) -> bool:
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

    async def _cb_close(self, call, *args) -> None:
        try:
            await call.delete()
        except Exception:
            closed = self._s("closed")
            if closed == "closed":
                closed = "Закрыто." if self._lang() == "ru" else "Closed."
            await self._edit_call(
                call, f"{EMOJI['error']} <b>{html.escape(closed)}</b>")

    @staticmethod
    def _caller_id(call) -> int:
        user = getattr(call, "from_user", None)
        if user is None:
            for attr in ("_call", "_query", "callback_query", "event", "query"):
                raw = getattr(call, attr, None)
                if raw is not None:
                    user = getattr(raw, "from_user", None)
                    if user is not None:
                        break
        if isinstance(user, int):
            return user
        if isinstance(user, dict):
            return int(user.get("id", 0) or 0)
        uid = getattr(user, "id", None) if user is not None else None
        if uid is None:
            uid = getattr(call, "user_id", 0) or getattr(call, "sender_id", 0)
        try:
            return int(uid or 0)
        except (TypeError, ValueError):
            return 0



from datetime import date, timedelta

# Опорные точки ID -> дата регистрации (публичные вехи выдачи ID).
_ANCHORS = [
    (1, date(2013, 8, 14)),
    (10_000_000, date(2013, 12, 31)),
    (65_000_000, date(2014, 12, 31)),
    (100_000_000, date(2015, 6, 1)),
    (150_000_000, date(2015, 12, 31)),
    (300_000_000, date(2016, 12, 31)),
    (400_000_000, date(2017, 12, 31)),
    (800_000_000, date(2019, 6, 1)),
    (2_000_000_000, date(2021, 11, 1)),
    (5_000_000_000, date(2022, 1, 1)),
    (5_800_000_000, date(2023, 1, 1)),
    (6_700_000_000, date(2024, 1, 1)),
    (7_700_000_000, date(2025, 1, 1)),
    (8_400_000_000, date(2026, 1, 1)),
]


def _estimate(user_id: int):
    """(дата, мин. дата, макс. дата, погрешность в днях)."""
    uid = max(1, int(user_id))
    if uid <= _ANCHORS[0][0]:
        d = _ANCHORS[0][1]
        return d, d, _ANCHORS[1][1], 30
    for (id_lo, date_lo), (id_hi, date_hi) in zip(_ANCHORS, _ANCHORS[1:]):
        if uid <= id_hi:
            span_ids = id_hi - id_lo
            span_days = (date_hi - date_lo).days
            offset = int(span_days * (uid - id_lo) / span_ids) if span_ids else 0
            est = date_lo + timedelta(days=offset)
            uncertainty = max(30, span_days // 4)
            return est, date_lo, date_hi, uncertainty
    # Экстраполяция за последнюю точку по последнему темпу выдачи ID.
    (id_lo, date_lo), (id_hi, date_hi) = _ANCHORS[-2], _ANCHORS[-1]
    rate = (id_hi - id_lo) / max(1, (date_hi - date_lo).days)
    est = date_hi + timedelta(days=int((uid - id_hi) / rate))
    if est > date.today():
        est = date.today()
    return est, date_hi, est, 120


def _age_parts(start: date, end: date):
    years = end.year - start.year
    months = end.month - start.month
    days = end.day - start.day
    if days < 0:
        months -= 1
        prev_month = end.month - 1 or 12
        prev_year = end.year if end.month > 1 else end.year - 1
        month_days = [31, 29 if prev_year % 4 == 0 and
                      (prev_year % 100 != 0 or prev_year % 400 == 0) else 28,
                      31, 30, 31, 30, 31, 31, 30, 31, 30, 31][prev_month - 1]
        days += month_days
    if months < 0:
        years -= 1
        months += 12
    return max(0, years), max(0, months), max(0, days)


class Datereg(_McubAdapter, ModuleBase):
    name = "Datereg"
    version = "1.0.1"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Показывает примерную дату создания аккаунта Telegram по ID",
        "en": "Show estimated Telegram registration date by ID",
    }

    config = ModuleConfig(
        ConfigValue(
            "date_format", "%d %b %Y",
            description="Формат даты (strftime), например %d.%m.%Y",
            validator=String(),
        ),
    )

    _cmd_texts = {
        "ru": {"cmd_datereg": "[ответ/id/@username] — узнать дату регистрации аккаунта"},
        "en": {"cmd_datereg": "[reply/id/@username] — get account registration date"},
    }
    strings = _cmd_texts  # MCUB descriptions; UI reads _cmd_texts (self._cmd_texts is replaced by MCUB)

    _ui_texts = {
        "ru": {
            "usage": ("<b>Ответьте на сообщение пользователя или укажите "
                      "ID / @username</b>\nНапример: <code>{p}datereg @username</code>"),
            "not_found": "<b>Пользователь не найден</b>",
            "main_msg": (
                "<b>Возраст Telegram аккаунта</b>\n\n"
                "{name}"
                "ID: <code>{user_id}</code>\n"
                "Примерная регистрация: <b>{date}</b>\n"
                "Примерный возраст: <b>{age}</b>\n\n"
                "Примерный диапазон: {min_date} - {max_date}\n"
                "Погрешность: ±{days} {days_unit}."
            ),
            "years": "год|года|лет",
            "months": "месяц|месяца|месяцев",
            "days": "день|дня|дней",
        },
        "en": {
            "usage": ("<b>Reply to a user or specify ID / @username</b>\n"
                      "For example: <code>{p}datereg @username</code>"),
            "not_found": "<b>User not found</b>",
            "main_msg": (
                "<b>Telegram account age</b>\n\n"
                "{name}"
                "ID: <code>{user_id}</code>\n"
                "Estimated registration: <b>{date}</b>\n"
                "Estimated age: <b>{age}</b>\n\n"
                "Estimated range: {min_date} – {max_date}\n"
                "Uncertainty: ±{days} {days_unit}."
            ),
            "years": "year|years",
            "months": "month|months",
            "days": "day|days",
        },
    }

    def _ending(self, number: int, key: str) -> str:
        forms = self._s(key).split("|")
        if len(forms) == 2:
            return forms[0] if number == 1 else forms[1]
        if number % 10 == 1 and number % 100 != 11:
            return forms[0]
        if 2 <= number % 10 <= 4 and not 12 <= number % 100 <= 14:
            return forms[1]
        return forms[2]

    def _format_date(self, value: date) -> str:
        try:
            return value.strftime(self._cfg("date_format", "%d %b %Y"))
        except Exception:
            return value.strftime("%d %b %Y")

    def _render(self, user_id: int, name) -> str:
        est, min_date, max_date, days = _estimate(user_id)
        period = [
            f"{value} {self._ending(value, key)}"
            for value, key in zip(_age_parts(est, date.today()),
                                  ("years", "months", "days"))
            if value
        ]
        return self._s("main_msg").format(
            name=f"<b>{name}</b>\n" if name else "",
            user_id=user_id,
            date=self._format_date(est),
            age=", ".join(period) or f"0 {self._ending(0, 'days')}",
            min_date=self._format_date(min_date),
            max_date=self._format_date(max_date),
            days=days,
            days_unit=self._ending(days, "days"),
        )

    async def _resolve(self, raw):
        """Текст результата или None, если пользователь не найден."""
        strip_id = str(raw).strip().lstrip("@")
        if strip_id.startswith("https://t.me/"):
            strip_id = strip_id.rsplit("/", 1)[-1]
        entity = None
        try:
            entity = await self.client.get_entity(
                int(strip_id) if strip_id.isdigit() else strip_id)
        except Exception:
            if not strip_id.isdigit():
                return None
        if entity is None:
            return self._render(int(strip_id), None)
        username = getattr(entity, "username", None)
        name = f"@{username}" if username else getattr(entity, "first_name", None)
        return self._render(entity.id,
                            html.escape(name) if name else None)

    @command("datereg", doc_ru="[ответ/id/@username] — узнать дату регистрации аккаунта",
             doc_en="[reply/id/@username] — get account registration date")
    async def cmd_datereg(self, event):
        """[reply/id/@username] - get account registration date"""
        message = self._msg(event)
        raw = self._args_raw(event).strip()
        if not raw:
            try:
                reply = await message.get_reply_message()
            except Exception:
                reply = None
            if reply is not None:
                raw = getattr(reply, "sender_id", None)
        if not raw:
            return await self._answer(
                message,
                f"{EMOJI['error']} " + self._s("usage").format(p=self._p()))
        result = await self._resolve(raw)
        if result is None:
            return await self._answer(
                message, f"{EMOJI['error']} {self._s('not_found')}")
        await self._answer(message, f"{EMOJI['sparkle']} {result}")
