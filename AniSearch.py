#             █ █ ▀ █▄▀ ▄▀█ █▀█ ▀
#             █▀█ █ █ █ █▀█ █▀▄ █
#              © Copyright 2022
#           https://t.me/hikariatama
#
# 🔒      Licensed under the GNU AGPLv3
# 🌐 https://www.gnu.org/licenses/agpl-3.0.html

# meta pic: https://static.dan.tatar/anisearch_icon.png
# meta banner: https://r2.fakecrime.bio/uploads/38dc99ec-1ed3-4e09-830f-785aec51435d.jpg
# meta developer: Author: @hikarimods | Forked by: @SunnexGB && ported to mcub by @rootslop

# name: AniSearch
# author: Author: @hikarimods | Forked by: @SunnexGB && ported to mcub by @rootslop
# version: 1.0.2
# description: Ищет серию и тайм-код аниме по скриншоту через trace.moe (нативный порт под MCUB)
"""
AniSearch — нативный MCUB-fork порт модуля @hikarimods (форк @SunnexGB).

По скриншоту кадра ищет аниме, серию и тайм-код через trace.moe,
данные (названия, жанры, студии, ссылки, обложка) — из AniList.
Результат — rich-форма с обложкой и таблицей, как в оригинале;
если rich недоступен, обычный текст с теми же данными.
Японские строки оригинала не перенесены (ru/en).

Команды (префикс свой, динамический):
  anisearch — ответом на фото или с фото найти аниме
  aser      — то же самое (алиас оригинала)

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




class AniSearch(_McubAdapter, ModuleBase):
    name = "AniSearch"
    version = "1.0.1"
    author = "Author: @hikarimods | Forked by: @SunnexGB && ported to mcub by @rootslop"
    description = {
        "ru": "Ищет серию и тайм-код аниме по скриншоту (trace.moe + AniList)",
        "en": "Searches anime episode and timecode by screenshot (trace.moe + AniList)",
    }

    config = ModuleConfig(
        ConfigValue(
            "header_title", "native",
            description="Язык заголовка: native | romaji | chinese | english",
            validator=Choice(choices=["native", "romaji", "chinese", "english"]),
        ),
    )

    _cmd_texts = {
        "ru": {
            "cmd_anisearch": "Найти аниме по фото (ответом на фото или с фото)",
            "cmd_aser": "Найти аниме по фото (алиас anisearch)",
        },
        "en": {
            "cmd_anisearch": "Search anime by photo (reply to a photo or attach one)",
            "cmd_aser": "Search anime by photo (anisearch alias)",
        },
    }
    strings = _cmd_texts  # MCUB descriptions; UI reads _cmd_texts (self._cmd_texts is replaced by MCUB)

    _ui_texts = {
        "ru": {
            "not_found": "<b>Я не знаю, что это за аниме...</b>",
            "searching": "<b>Дай-ка мне посмотреть...</b>",
            "media_not_found": "<b>Медиа не найдено.</b> Ответьте на фото или прикрепите его.",
            "no_data": "нет данных",
            "episode": "Серия",
            "similarity": "Я уверен в сходстве на ~{proc}%",
            "aliases": "Другие названия",
            "genres": "Жанры",
            "studios": "Студии",
            "links": "Внешние ссылки",
            "provided_by": "Информация бралась из",
            "no_aiohttp": "<b>Нет библиотеки aiohttp, не могу обратиться к trace.moe.</b>",
            "error": "<b>Ошибка запроса к trace.moe. Попробуйте позже.</b>",
        },
        "en": {
            "not_found": "<b>I don't know which anime it is...</b>",
            "searching": "<b>Let me take a look...</b>",
            "media_not_found": "<b>Media not found.</b> Reply to a photo or attach one.",
            "no_data": "no data",
            "episode": "Episode",
            "similarity": "I think it is ~{proc}% similarity",
            "aliases": "Alias",
            "genres": "Genre",
            "studios": "Studio",
            "links": "External Links",
            "provided_by": "Information provided by",
            "no_aiohttp": "<b>aiohttp library is missing, cannot reach trace.moe.</b>",
            "error": "<b>trace.moe request failed. Try again later.</b>",
        },
    }

    _api_url = "https://api.trace.moe/search?anilistInfo"

    def _header_title(self, titles: dict) -> str:
        language = self._cfg("header_title", "native")
        return (titles.get(language) or titles.get("native")
                or titles.get("romaji") or titles.get("english")
                or self._s("no_data"))

    def _br_list(self, items: list) -> str:
        return ",<br>".join(items) if items else self._s("no_data")

    def _inline_words(self, items: list) -> str:
        return ", ".join(items) if items else self._s("no_data")

    @staticmethod
    def _format_time(seconds) -> str:
        hrs, rest = divmod(int(seconds or 0), 3600)
        mins, secs = divmod(rest, 60)
        return f"{hrs:02d}:{mins:02d}:{secs:02d}"

    async def _search(self, image_bytes: bytes):
        try:
            import aiohttp
        except Exception:
            return "no_aiohttp"
        try:
            form = aiohttp.FormData()
            form.add_field("image", image_bytes,
                           filename="frame.jpg",
                           content_type="image/jpeg")
            async with aiohttp.ClientSession() as session:
                async with session.post(
                        self._api_url, data=form,
                        timeout=aiohttp.ClientTimeout(total=30)) as resp:
                    if resp.status != 200:
                        return None
                    return await resp.json(content_type=None)
        except Exception:
            logger.exception("AniSearch: trace.moe request failed")
            return None

    def _render(self, result: dict):
        anilist = result.get("anilist") or {}
        if isinstance(anilist, int):
            anilist = {}
        title = html.escape(str(self._header_title(anilist.get("title") or {})))
        synonyms = [html.escape(str(s)) for s in anilist.get("synonyms", [])]
        genres = [html.escape(str(g)) for g in anilist.get("genres", [])]
        studios = []
        for edge in (anilist.get("studios", {}) or {}).get("edges", []):
            name = ((edge or {}).get("node") or {}).get("name")
            if name:
                studios.append(html.escape(str(name)))
        links = []
        for link in anilist.get("externalLinks", []) or []:
            url, site = link.get("url"), link.get("site")
            if url and site:
                links.append(f'<a href="{html.escape(str(url), quote=True)}">'
                             f'{html.escape(str(site))}</a>')
        cover = str((anilist.get("coverImage") or {}).get("extraLarge", "") or "")
        ep = result.get("episode")
        ep_text = str(ep) if ep is not None else self._s("no_data")
        time_text = (f"{self._format_time(result.get('from'))} - "
                     f"{self._format_time(result.get('to'))}")
        proc = str(round(float(result.get("similarity") or 0) * 100, 2))
        caption = (f"{self._s('episode')}: {ep_text} | {time_text} | "
                   f"{self._s('similarity').format(proc=proc)}")

        rich = f"<aside><b>{title}</b></aside>"
        if cover:
            rich += (f"<figure><img src=\"{html.escape(cover, quote=True)}\"/>"
                     f"<figcaption>{html.escape(caption)}</figcaption></figure>")
        else:
            rich += f"<p>{html.escape(caption)}</p>"
        rich += (
            "<hr/><table bordered>"
            f"<tr><td align=\"center\" valign=\"middle\"><b>{self._s('aliases')}</b></td>"
            f"<td><b>{self._br_list(synonyms)}</b></td></tr>"
            f"<tr><td align=\"center\" valign=\"middle\"><b>{self._s('genres')}</b></td>"
            f"<td><b>{self._inline_words(genres)}</b></td></tr>"
            f"<tr><td align=\"center\" valign=\"middle\"><b>{self._s('studios')}</b></td>"
            f"<td>{self._br_list(studios)}</td></tr>"
            f"<tr><td align=\"center\" valign=\"middle\"><b>{self._s('links')}</b></td>"
            f"<td>{self._br_list(links)}</td></tr>"
            "</table>"
            f"<aside><b>{self._s('provided_by')}</b> "
            f"<a href=\"https://anilist.co/\">anilist.co</a></aside>"
        )
        plain = (
            f"{EMOJI['sparkle']} <b>{title}</b>\n"
            f"{EMOJI['search']} {html.escape(caption)}\n"
            f"<b>{self._s('aliases')}:</b> {self._inline_words(synonyms)}\n"
            f"<b>{self._s('genres')}:</b> {self._inline_words(genres)}\n"
            f"<b>{self._s('studios')}:</b> {self._inline_words(studios)}\n"
            f"<b>{self._s('links')}:</b> {self._inline_words(links)}"
        )
        if cover:
            plain += (f"\n{EMOJI['link']} <a href=\"{html.escape(cover, quote=True)}\">"
                      f"{html.escape(cover)}</a>")
        return rich, plain

    async def _do_search(self, event):
        message = self._msg(event)
        reply = None
        try:
            reply = await message.get_reply_message()
        except Exception:
            reply = None
        source = message if getattr(message, "media", None) else reply
        if source is None or not getattr(source, "media", None):
            return await self._answer(
                message, f"{EMOJI['error']} {self._s('media_not_found')}")
        try:
            image_bytes = await self.client.download_media(source, bytes)
        except Exception:
            image_bytes = None
        if not image_bytes:
            return await self._answer(
                message, f"{EMOJI['error']} {self._s('media_not_found')}")
        await self._answer(message, f"{EMOJI['clock']} {self._s('searching')}")
        data = await self._search(image_bytes)
        if data == "no_aiohttp":
            return await self._answer(
                message, f"{EMOJI['error']} {self._s('no_aiohttp')}")
        if not data or not data.get("result"):
            return await self._answer(
                message, f"{EMOJI['folder']} {self._s('not_found')}")
        rich, plain = self._render(data["result"][0])
        await self._send_rich(message, rich, fallback_text=plain, ttl=86400)

    @command("anisearch", doc_ru="Найти аниме по фото (ответом на фото или с фото)",
             doc_en="Search anime by photo (reply to a photo or attach one)")
    async def cmd_anisearch(self, event):
        """Search anime by photo"""
        await self._do_search(event)

    @command("aser", doc_ru="Найти аниме по фото (алиас anisearch)",
             doc_en="Search anime by photo (anisearch alias)")
    async def cmd_aser(self, event):
        """Search anime by photo (alias)"""
        await self._do_search(event)
