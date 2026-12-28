# meta developer: @H_SunMods && ported to mcub by @rootslop
# meta banner: https://r2.fakecrime.bio/uploads/7c43eb05-4387-48f8-bbb2-20c5fad2f85f.jpg

# name: DevStats
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Статистика топ разработчиков модулей, fheta + vector (нативный порт под MCUB)
"""
DevStats — нативный MCUB-fork порт модуля @H_SunMods.

Рейтинг разработчиков по лайкам модулей: источники fheta
(api.fixyres.com/grates) и vector (0xvector.lol), по отдельности или
вместе (multi). Листалка страницами rich-кнопками, выбор страницы.

Плейсхолдеры devtop/topmod из оригинала в MCUB недоступны, поэтому
они сделаны обычными командами devtop и topmod с тем же результатом.

Команды (префикс свой, динамический):
  devstats — топ разработчиков, листалка
  devtop   — ваше место в рейтинге (usernames в конфиге)
  topmod   — ваш самый популярный модуль и его место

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



import math
import uuid

_FHETA_API = "https://api.fixyres.com/grates"
_VECTOR_API = "https://www.0xvector.lol/api/devstats"
_VECTOR_TOPMOD_API = "https://www.0xvector.lol/api/usertopmod?users="


class DevStats(_McubAdapter, ModuleBase):
    name = "DevStats"
    version = "1.0.1"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Статистика топ разработчиков модулей (fheta + vector)",
        "en": "Top module developers statistics (fheta + vector)",
    }

    config = ModuleConfig(
        ConfigValue(
            "provider", "multi",
            description="Источник: multi (fheta + vector вместе) | fheta | vector",
            validator=Choice(choices=["multi", "fheta", "vector"]),
        ),
        ConfigValue(
            "display_mode", "likes",
            description="Отображать: likes (лайки) | both (лайки и дизлайки)",
            validator=Choice(choices=["likes", "both"]),
        ),
        ConfigValue(
            "usernames", "",
            description="Ваши юзернеймы с @ через пробел/запятую (для devtop/topmod)",
            validator=String(),
        ),
        ConfigValue(
            "excluded_authors", "unknown",
            description="Авторы, которых не будет в лидерборде (через пробел/запятую)",
            validator=String(),
        ),
        ConfigValue(
            "rank1_emoji",
            '<a href="tg://emoji?id=5429387335626145566">👑</a>',
            description="Эмодзи около 1 места",
            validator=String(),
        ),
        ConfigValue(
            "rank2_emoji",
            '<a href="tg://emoji?id=5429351167706547656">🌟</a>',
            description="Эмодзи около 2 места",
            validator=String(),
        ),
        ConfigValue(
            "rank3_emoji",
            '<a href="tg://emoji?id=5429365839314830135">✨</a>',
            description="Эмодзи около 3 места",
            validator=String(),
        ),
    )

    _cmd_texts = {
        "ru": {
            "cmd_devstats": "Статистика топ разработчиков",
            "cmd_devtop": "Ваше место в рейтинге разработчиков",
            "cmd_topmod": "Ваш самый популярный модуль и его место в топе",
        },
        "en": {
            "cmd_devstats": "Top developers statistics",
            "cmd_devtop": "Your rank in developer leaderboard",
            "cmd_topmod": "Your most popular module and its rank",
        },
    }
    strings = _cmd_texts  # MCUB descriptions; UI reads _cmd_texts (self._cmd_texts is replaced by MCUB)

    _ui_texts = {
        "ru": {
            "loading": "<b>Загрузка...</b>",
            "no_data": "<b>Не удалось получить данные. Попробуйте позже.</b>",
            "dev_header": "<b><i>Самые популярные разработчики:</i></b>\n\n",
            "devtop_not_found": "<b>Вы не были найдены.</b>",
            "topmod_not_found": "<b>Модули не найдены.</b>",
            "no_usernames": ("<b>Юзернеймы не настроены.</b> Укажите в "
                             "<code>{p}fcfg DevStats usernames @username</code>"),
            "select_page": "<b>Выберите страницу:</b>",
            "btn_back": "Назад",
            "btn_close": "Закрыть",
            "closed": "Закрыто.",
            "like_singl": "Лайк",
            "just_likes": "Лайков",
            "just_dislikes": "Дизлайков",
            "devtop_result": "Ваше место в рейтинге разработчиков: <b>{rank}</b>",
            "topmod_result": "Ваш топ-модуль: <b>{name}</b> (место <b>{rank}</b>)",
            "no_aiohttp": "<b>Нет библиотеки aiohttp, модуль не может ходить в API.</b>",
        },
        "en": {
            "loading": "<b>Loading...</b>",
            "no_data": "<b>Failed to fetch data. Try again later.</b>",
            "dev_header": "<b><i>Most popular developers:</i></b>\n\n",
            "devtop_not_found": "<b>You're not found.</b>",
            "topmod_not_found": "<b>No modules found.</b>",
            "no_usernames": ("<b>No usernames configured.</b> Set them in "
                             "<code>{p}fcfg DevStats usernames @username</code>"),
            "select_page": "<b>Select page:</b>",
            "btn_back": "Back",
            "btn_close": "Close",
            "closed": "Closed.",
            "like_singl": "like",
            "just_likes": "likes",
            "just_dislikes": "dislikes",
            "devtop_result": "Your rank in developer leaderboard: <b>{rank}</b>",
            "topmod_result": "Your top module: <b>{name}</b> (rank <b>{rank}</b>)",
            "no_aiohttp": "<b>aiohttp library is missing, cannot reach the API.</b>",
        },
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._sessions: dict = {}
        self._no_aiohttp = False

    # ---------- config helpers ----------
    def _cfg_list(self, key: str) -> list:
        raw = self._cfg(key, "")
        return [x.strip() for x in re.split(r"[\s,;]+", raw) if x.strip()]

    def _usernames(self) -> set:
        return {u.lstrip("@").lower() for u in self._cfg_list("usernames")}

    # ---------- API ----------
    async def _request_api(self, url: str):
        try:
            import aiohttp
        except Exception:
            self._no_aiohttp = True
            return None
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                        url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                    return await resp.json() if resp.status == 200 else None
        except Exception:
            return None

    def _aggregate(self, data) -> list:
        excluded = {u.lstrip("@").lower()
                    for u in self._cfg_list("excluded_authors")}
        devs: dict = {}
        if isinstance(data, dict):
            items = list(data.values())
        elif isinstance(data, list):
            items = data
        else:
            return []
        for info in items:
            if not isinstance(info, dict):
                continue
            author = str(info.get("author", "") or "").lstrip("@")
            if not author or author.lower() in excluded:
                continue
            entry = devs.setdefault(author, {"likes": 0, "dislikes": 0})
            entry["likes"] += int(info.get("likes", 0) or 0)
            entry["dislikes"] += int(info.get("dislikes", 0) or 0)
        return sorted(devs.items(), key=lambda x: x[1]["likes"], reverse=True)

    @staticmethod
    def _merge_sources(fheta_devs: list, vector_devs: list) -> list:
        merged: dict = {}
        for username, stats in list(fheta_devs) + list(vector_devs):
            key = username.lower()
            if key in merged:
                merged[key]["likes"] += stats["likes"]
                merged[key]["dislikes"] += stats["dislikes"]
            else:
                merged[key] = {"name": username, "likes": stats["likes"],
                               "dislikes": stats["dislikes"]}
        result = [(v["name"], {"likes": v["likes"],
                                "dislikes": v["dislikes"]})
                  for v in merged.values()]
        return sorted(result, key=lambda x: x[1]["likes"], reverse=True)

    async def _fetch_sorted_devs(self) -> list:
        provider = self._cfg("provider", "multi")
        if provider == "fheta":
            data = await self._request_api(_FHETA_API)
            return self._aggregate(data) if data else []
        if provider == "vector":
            data = await self._request_api(_VECTOR_API)
            return self._aggregate(data) if isinstance(data, list) else []
        fheta_data, vector_data = await asyncio.gather(
            self._request_api(_FHETA_API),
            self._request_api(_VECTOR_API),
        )
        fheta_devs = self._aggregate(fheta_data) if fheta_data else []
        vector_devs = (self._aggregate(vector_data)
                       if isinstance(vector_data, list) else [])
        if not fheta_devs and not vector_devs:
            return []
        return self._merge_sources(fheta_devs, vector_devs)

    # ---------- rendering ----------
    def _format_stats(self, likes: int, dislikes: int) -> str:
        lw = self._s("like_singl") if likes == 1 else self._s("just_likes")
        if self._cfg("display_mode", "likes") == "both":
            return f"({likes} {lw} | {dislikes} {self._s('just_dislikes')})"
        return f"({likes} {lw})"

    def _dev_entry(self, rank: int, username: str,
                   likes: int, dislikes: int) -> str:
        stats = self._format_stats(likes, dislikes)
        emoji = self._cfg(f"rank{rank}_emoji", "") if rank <= 3 else ""
        safe = html.escape(username)
        if emoji:
            return f"{rank}. @{safe} <b>{stats} | </b>{emoji}\n"
        return f"{rank}. @{safe} <b>{stats}</b>\n"

    def _page_text(self, session: dict) -> str:
        start = session["page"] * 10
        text = self._s("dev_header")
        for i, (username, stats) in enumerate(
                session["devs"][start:start + 10]):
            text += self._dev_entry(start + i + 1, username,
                                    stats["likes"], stats["dislikes"])
        return text.rstrip("\n")

    def _nav_rows(self, sid: str, session: dict) -> list:
        return [
            [
                {"text": "◄", "callback": self._cb_prev, "args": (sid,)},
                {"text": f"{session['page'] + 1}/{session['total']}",
                 "callback": self._cb_page_selector, "args": (sid,)},
                {"text": "►", "callback": self._cb_next, "args": (sid,)},
            ],
            [{"text": self._s("btn_close"), "callback": self._cb_close,
              "args": (sid,)}],
        ]

    def _page_selector_rows(self, sid: str, session: dict) -> list:
        rows, row = [], []
        for p in range(session["total"]):
            row.append({"text": str(p + 1), "callback": self._cb_go_page,
                        "args": (sid, p)})
            if len(row) == 5:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        rows.append([{"text": self._s("btn_back"),
                      "callback": self._cb_back, "args": (sid,)}])
        return rows

    # ---------- callbacks ----------
    def _session(self, sid: str):
        return self._sessions.get(sid)

    async def _cb_prev(self, call, sid: str):
        session = self._session(sid)
        if not session:
            return await self._answer_call(call)
        session["page"] = max(0, session["page"] - 1)
        await self._edit_call(call, self._page_text(session),
                              self._nav_rows(sid, session))

    async def _cb_next(self, call, sid: str):
        session = self._session(sid)
        if not session:
            return await self._answer_call(call)
        session["page"] = min(session["total"] - 1, session["page"] + 1)
        await self._edit_call(call, self._page_text(session),
                              self._nav_rows(sid, session))

    async def _cb_page_selector(self, call, sid: str):
        session = self._session(sid)
        if not session:
            return await self._answer_call(call)
        await self._edit_call(call, self._s("select_page"),
                              self._page_selector_rows(sid, session))

    async def _cb_go_page(self, call, sid: str, page: int):
        session = self._session(sid)
        if not session:
            return await self._answer_call(call)
        session["page"] = max(0, min(session["total"] - 1, int(page)))
        await self._edit_call(call, self._page_text(session),
                              self._nav_rows(sid, session))

    async def _cb_back(self, call, sid: str):
        session = self._session(sid)
        if not session:
            return await self._answer_call(call)
        await self._edit_call(call, self._page_text(session),
                              self._nav_rows(sid, session))

    # ---------- devtop / topmod (бывшие плейсхолдеры) ----------
    async def _devtop_text(self) -> str:
        usernames = self._usernames()
        if not usernames:
            return self._s("no_usernames").format(p=self._p())
        sorted_devs = await self._fetch_sorted_devs()
        if not sorted_devs:
            return self._s("no_aiohttp" if self._no_aiohttp else "no_data")
        for rank, (username, _) in enumerate(sorted_devs, 1):
            if username.lower() in usernames:
                return self._s("devtop_result").format(rank=rank)
        return self._s("devtop_not_found")

    async def _topmod_text(self) -> str:
        usernames = self._usernames()
        if not usernames:
            return self._s("no_usernames").format(p=self._p())
        provider = self._cfg("provider", "multi")
        joined = ",".join(sorted(usernames))
        if provider in ("vector", "multi"):
            data = await self._request_api(f"{_VECTOR_TOPMOD_API}{joined}")
            if isinstance(data, dict) and data.get("name") and data.get("rank"):
                return self._s("topmod_result").format(
                    name=html.escape(str(data["name"])), rank=data["rank"])
            if provider == "vector":
                return self._s("topmod_not_found" if data else "no_data")
        data = await self._request_api(_FHETA_API)
        if not data or not isinstance(data, dict):
            return self._s("no_aiohttp" if self._no_aiohttp else "no_data")
        all_sorted = sorted(
            [(str(k).strip().split("/")[-1].removesuffix(".py"), v)
             for k, v in data.items() if isinstance(v, dict)],
            key=lambda x: int(x[1].get("likes", 0) or 0),
            reverse=True,
        )
        user_mods = [
            (name, val) for name, val in all_sorted
            if str(val.get("author", "") or "").lstrip("@").lower() in usernames
        ]
        if not user_mods:
            return self._s("topmod_not_found")
        top_name = user_mods[0][0]
        global_rank = next(
            (i + 1 for i, (name, _) in enumerate(all_sorted)
             if name == top_name), None)
        if not global_rank:
            return self._s("topmod_not_found")
        return self._s("topmod_result").format(
            name=html.escape(top_name), rank=global_rank)

    # ---------- commands ----------
    @command("devstats", doc_ru="Статистика топ разработчиков",
             doc_en="Top developers statistics")
    async def cmd_devstats(self, event):
        """Top developers statistics"""
        message = self._msg(event)
        await self._answer(message, f"{EMOJI['clock']} {self._s('loading')}")
        sorted_devs = await self._fetch_sorted_devs()
        if not sorted_devs:
            return await self._answer(
                message,
                f"{EMOJI['error']} "
                f"{self._s('no_aiohttp' if self._no_aiohttp else 'no_data')}")
        if len(self._sessions) >= 20:
            self._sessions.pop(next(iter(self._sessions)))
        sid = uuid.uuid4().hex[:8]
        session = {"devs": sorted_devs, "page": 0,
                   "total": max(1, math.ceil(len(sorted_devs) / 10))}
        self._sessions[sid] = session
        await self._send_form(message, self._page_text(session),
                              self._nav_rows(sid, session), ttl=86400)

    @command("devtop", doc_ru="Ваше место в рейтинге разработчиков",
             doc_en="Your rank in developer leaderboard")
    async def cmd_devtop(self, event):
        """Your rank in developer leaderboard"""
        message = self._msg(event)
        await self._answer(message, f"{EMOJI['clock']} {self._s('loading')}")
        await self._answer(message, f"{EMOJI['sparkle']} {await self._devtop_text()}")

    @command("topmod", doc_ru="Ваш самый популярный модуль и его место в топе",
             doc_en="Your most popular module and its rank")
    async def cmd_topmod(self, event):
        """Your most popular module and its rank"""
        message = self._msg(event)
        await self._answer(message, f"{EMOJI['clock']} {self._s('loading')}")
        await self._answer(message, f"{EMOJI['sparkle']} {await self._topmod_text()}")
