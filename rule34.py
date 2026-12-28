# requires: aiohttp pillow
# meta banner: https://x0.at/FLUT.jpg
# meta pic: https://x0.at/FLUT.jpg
# meta developer: @H_SunMods && ported to mcub by @rootslop

# name: Rule34
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.0.5
# description: Поиск артов rule34 по тегам с листалкой (нативный порт под MCUB)
"""
Rule34 — нативный MCUB-fork порт модуля @H_SunMods.

Поиск артов по тегам, листалка кнопками, ссылка на оригинал.
В оригинале user_id/api_key были захардкожены чужие — в порте их нет:
укажите свои в конфиге (fcfg Rule34 user_id / api_key, ключ выдаётся
на rule34.xxx в аккаунте). Без них модуль честно скажет, что нужно
настроить. SimpleRule34 импортируется лениво; если библиотеки нет,
используется прямой HTTP API rule34.xxx через aiohttp.

Inline-хендлер оригинала в MCUB не перенесён (нет аналога), поиск —
командой.

Команды (префикс свой, динамический):
  r34 <теги> — найти арт, например: r34 genshin solo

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
                    m in text for m in ("назад", "back"))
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



import uuid


class Rule34(_McubAdapter, ModuleBase):
    name = "Rule34"
    version = "1.0.4"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Поиск артов rule34 по тегам с листалкой",
        "en": "Search rule34 arts by tags with paging",
    }

    config = ModuleConfig(
        ConfigValue(
            "porn_reulsts", "15",
            description="Сколько результатов показывать разом при поиске (осталось от inline-режима оригинала)",
            validator=String(),
        ),
        ConfigValue(
            "user_id", "",
            description="Ваш user_id на rule34.xxx (нужен для API)",
            validator=String(),
        ),
        ConfigValue(
            "api_key", "",
            description="Ваш api_key на rule34.xxx (нужен для API, свой, не чужой)",
            validator=String(),
        ),
    )

    _cmd_texts = {
        "ru": {"cmd_r34": "<теги> — Найти арт: r34 genshin | r34 solo hentai"},
        "en": {"cmd_r34": "<tags> — Search art: r34 genshin | r34 solo hentai"},
    }
    strings = _cmd_texts  # MCUB descriptions; UI reads _cmd_texts (self._cmd_texts is replaced by MCUB)

    _ui_texts = {
        "ru": {
            "no_args": ("<b>Ты не указал аргументов.</b>\n"
                        "Например: <code>{p}r34 furry</code>"),
            "not_found": "<b>Ничего не найдено</b>",
            "porn_tags": "Теги:",
            "no_tags": "Теги отсутствуют",
            "close": "Закрыть",
            "closed": "Закрыто.",
            "back_alert": "Там нету порна",
            "end_alert": "Всмысле, без порна...",
            "no_creds": ("<b>Не настроен доступ к rule34 API.</b>\n"
                         "Укажите свои user_id и api_key: "
                         "<code>{p}fcfg Rule34 user_id</code> и "
                         "<code>{p}fcfg Rule34 api_key</code> "
                         "(ключ — в аккаунте на rule34.xxx)."),
            "searching": "<b>Ищу...</b>",
            "error": "<b>Не удалось показать. Попробуйте изменить запрос.</b>",
        },
        "en": {
            "no_args": ("<b>You didn't specify any arguments.</b>\n"
                        "For example: <code>{p}r34 furry</code>"),
            "not_found": "<b>Nothing found</b>",
            "porn_tags": "Tags:",
            "no_tags": "No tags",
            "close": "Close",
            "closed": "Closed.",
            "back_alert": "There's no porn there",
            "end_alert": "Wdym, no porn...",
            "no_creds": ("<b>rule34 API access is not configured.</b>\n"
                         "Set your own user_id and api_key: "
                         "<code>{p}fcfg Rule34 user_id</code> and "
                         "<code>{p}fcfg Rule34 api_key</code> "
                         "(key is in your rule34.xxx account)."),
            "searching": "<b>Searching...</b>",
            "error": "<b>Failed to display. Try modifying your query.</b>",
        },
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._sessions: dict = {}

    _ALIASES = {
        "genshin": "genshin_impact", "genshinimpact": "genshin_impact",
        "honkai": "honkai:_star_rail", "hsr": "honkai:_star_rail",
        "zzz": "zenless_zone_zero", "fgo": "fate/grand_order",
        "azur": "azur_lane", "arknights": "arknights",
    }

    @classmethod
    def _search_tags(cls, query: str) -> list:
        tags = []
        for tag in str(query).replace(",", " ").split():
            tag = tag.strip().lower().lstrip("#").replace(" ", "_")
            if tag:
                tags.append(cls._ALIASES.get(tag, tag))
        return tags

    def _creds(self):
        user_id = self._cfg("user_id", "").strip()
        api_key = self._cfg("api_key", "").strip()
        return user_id, api_key

    async def _fetch_posts(self, query: str, pid: int = 0) -> list:
        """Пачка постов строго по тегам. Случайное без тега не отдаём."""
        user_id, api_key = self._creds()
        if not user_id or not api_key:
            return []
        wanted = [t for t in self._search_tags(query)
                  if ":" not in t and not t.startswith("-")]
        tags = self._search_tags(query) + ["sort:random"]
        try:
            import aiohttp
        except Exception:
            return []
        params = {
            "page": "dapi", "s": "post", "q": "index", "json": "1",
            "tags": " ".join(tags), "limit": "100", "pid": str(pid),
            "user_id": user_id, "api_key": api_key,
        }
        try:
            async with aiohttp.ClientSession(headers={
                    "User-Agent": "Mozilla/5.0"}) as session:
                async with session.get(
                        "https://api.rule34.xxx/index.php", params=params,
                        timeout=aiohttp.ClientTimeout(total=25)) as resp:
                    if resp.status != 200:
                        logger.warning("Rule34: API HTTP %s", resp.status)
                        return []
                    data = await resp.json(content_type=None)
        except Exception:
            logger.exception("Rule34: HTTP API failed")
            return []
        if not isinstance(data, list):
            return []
        posts = []
        for post in data:
            post_tags = str(post.get("tags", "")).split()
            # API при несуществующем теге отдаёт всё подряд — отсекаем.
            if wanted and not all(t in post_tags for t in wanted):
                continue
            url = post.get("file_url") or post.get("sample_url") or ""
            if not url:
                continue
            posts.append({
                "url": url,
                "sample": post.get("sample_url") or "",
                "preview": post.get("preview_url") or "",
                "tags": post_tags,
                "id": post.get("id", ""),
                "width": int(post.get("width") or 0),
                "height": int(post.get("height") or 0),
            })
        return posts

    async def _fetch_post(self, query: str, page: int):
        posts = await self._fetch_posts(query, page)
        return posts[0] if posts else None

    def _post_rich(self, session: dict, post: dict) -> str:
        tags = " ".join(f"#{t}" for t in post["tags"][:6])
        caption = (f"<b>{self._s('porn_tags')}</b> "
                   f"{html.escape(tags) if tags else self._s('no_tags')}")
        url = html.escape(str(post["url"]), quote=True)
        return (f"<figure><img src=\"{url}\"/></figure>"
                f"<p>{self._richify(caption)}</p>")

    def _post_text(self, post: dict, query: str = "") -> str:
        wanted = self._search_tags(query)
        ordered = [t for t in wanted if t in post["tags"]] + [
            t for t in post["tags"] if t not in wanted]
        tags = " ".join(f"#{t}" for t in ordered[:6])
        return (f"{EMOJI['search']} <b>{self._s('porn_tags')}</b> "
                f"{html.escape(tags) if tags else self._s('no_tags')}\n"
                f"{EMOJI['link']} <a href=\"{html.escape(str(post['url']), quote=True)}\">"
                f"{html.escape(str(post['url']))}</a>")


    # ----- обычная inline-форма с фото (rich external img не рендерится) -----
    @staticmethod
    def _media_type(url) -> str:
        ext = str(url).lower().split("?")[0].rsplit(".", 1)[-1]
        if ext == "gif":
            return "gif"
        if ext in ("mp4", "webm", "mov"):
            return "video"
        return "photo"

    def _inline_button(self, btn):
        label = re.sub(r"<[^>]+>", "", str(btn.get("text", ""))).strip() or " "
        if btn.get("url"):
            try:
                return self.Button.url(label, str(btn["url"]))
            except Exception:
                pass
        kwargs = {"args": tuple(btn.get("args") or ()), "ttl": 86400}
        try:
            return self.Button.inline(label, btn.get("callback"), **kwargs)
        except Exception:
            kwargs.pop("ttl", None)
            return self.Button.inline(label, btn.get("callback"), **kwargs)

    def _buttons(self, rows):
        return [[self._inline_button(b) if isinstance(b, dict) else b
                 for b in row] for row in rows or []]

    async def _download_media(self, post):
        """Качаем сами и ужимаем: внешний URL и absurd_res PNG Telegram не ест."""
        import os
        import tempfile
        candidates = []
        huge = max(post.get("width", 0), post.get("height", 0)) > 2560
        order = ([post.get("sample"), post.get("url"), post.get("preview")]
                 if huge else
                 [post.get("url"), post.get("sample"), post.get("preview")])
        for url in order:
            if url and url not in candidates:
                candidates.append(url)
        try:
            import aiohttp
        except Exception:
            return None
        for url in candidates:
            try:
                async with aiohttp.ClientSession(headers={
                        "User-Agent": "Mozilla/5.0",
                        "Referer": "https://rule34.xxx/"}) as session:
                    async with session.get(
                            url, timeout=aiohttp.ClientTimeout(total=60)) as resp:
                        if resp.status != 200:
                            continue
                        data = await resp.read()
                if not data or len(data) > 45 * 1024 * 1024:
                    continue
                ext = str(url).lower().split("?")[0].rsplit(".", 1)[-1]
                if ext not in ("jpg", "jpeg", "png", "gif", "mp4", "webm", "webp"):
                    ext = "jpg"
                # Большие картинки ужимаем в JPEG до 1920px.
                if ext in ("jpg", "jpeg", "png", "webp") and (
                        len(data) > 4 * 1024 * 1024 or huge):
                    try:
                        import io
                        from PIL import Image
                        img = Image.open(io.BytesIO(data)).convert("RGB")
                        img.thumbnail((1920, 1920))
                        buf = io.BytesIO()
                        img.save(buf, "JPEG", quality=85)
                        data, ext = buf.getvalue(), "jpg"
                    except Exception:
                        if len(data) > 9 * 1024 * 1024:
                            continue
                fd, path = tempfile.mkstemp(prefix="r34_", suffix="." + ext)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                return path
            except Exception:
                logger.exception("Rule34: download failed %s", url)
        return None

    @staticmethod
    def _cleanup(path) -> None:
        try:
            import os
            if path and os.path.exists(path):
                os.remove(path)
        except Exception:
            pass

    async def _send_photo_form(self, event, post, rows, query="") -> bool:
        chat_id = getattr(event, "chat_id", None) or getattr(
            self._msg(event), "chat_id", None)
        form = getattr(self.subinline, "form", None)
        text = self._post_text(post, query)
        local = await self._download_media(post)
        try:
            if form is not None and chat_id:
                attempts = []
                if local:
                    attempts.append({"media": local,
                                     "media_type": self._media_type(local)})
                attempts.append({"media": post.get("sample") or post["url"],
                                 "media_type": self._media_type(post["url"])})
                attempts.append({})
                for extra in attempts:
                    try:
                        success, _msg = await form(
                            chat_id, text, buttons=self._buttons(rows),
                            ttl=86400, parse_mode="html", **extra)
                        if success:
                            try:
                                await self._msg(event).delete()
                            except Exception:
                                pass
                            return True
                    except Exception as e:
                        logger.warning("Rule34: inline form failed: %s", e)
            await self._answer(event, text)
            return False
        finally:
            self._cleanup(local)

    async def _edit_photo_call(self, call, post, rows, query="") -> bool:
        buttons = self._buttons(rows)
        text = self._post_text(post, query)
        local = await self._download_media(post)
        try:
            attempts = []
            if local:
                attempts.append({"file": local})
            try:
                from telethon.tl.types import (
                    InputMediaDocumentExternal, InputMediaPhotoExternal)
                cls = (InputMediaPhotoExternal
                       if self._media_type(post["url"]) == "photo"
                       else InputMediaDocumentExternal)
                attempts.append({"media": cls(
                    url=str(post.get("sample") or post["url"]))})
            except Exception:
                pass
            attempts.append({"file": post.get("sample") or post["url"]})
            attempts.append({})
            targets = [call]
            try:
                from core.lib.types.inline_message import InlineMessage
                targets.append(InlineMessage.from_event(
                    call, kernel=self.kernel))
            except Exception:
                pass
            for extra in attempts:
                for target in targets:
                    try:
                        await target.edit(text, buttons=buttons,
                                          parse_mode="html", **extra)
                        return True
                    except Exception as e:
                        if "MessageNotModified" in type(e).__name__:
                            return True
                        logger.warning("Rule34: form edit failed: %s", e)
            return False
        finally:
            self._cleanup(local)

    def _nav_rows(self, sid: str, post: dict) -> list:
        return [
            [
                {"text": "< Назад", "callback": self._cb_page, "args": (sid, -1)},
                {"text": "Ссылка", "url": str(post["url"])},
                {"text": "Вперёд >", "callback": self._cb_page, "args": (sid, 1)},
            ],
            [{"text": self._s("close"), "callback": self._cb_close,
              "args": (sid,)}],
        ]

    async def _cb_page(self, call, sid: str, direction: int):
        session = self._sessions.get(sid)
        if not session:
            return await self._answer_call(call)
        next_page = session["page"] + int(direction)
        if next_page < 0:
            return await self._answer_call(
                call, self._s("back_alert"), alert=True)
        while next_page >= len(session["posts"]):
            session["pid"] += 1
            more = await self._fetch_posts(session["query"], session["pid"])
            known = {p["id"] for p in session["posts"]}
            more = [p for p in more if p["id"] not in known]
            if not more:
                return await self._answer_call(
                    call, self._s("end_alert"), alert=True)
            session["posts"].extend(more)
        session["page"] = next_page
        post = session["posts"][next_page]
        if not await self._edit_photo_call(
                call, post, self._nav_rows(sid, post), session["query"]):
            await self._answer_call(call, self._s("error"), alert=True)

    @command("r34", doc_ru="<теги> — Найти арт: r34 genshin | r34 solo hentai",
             doc_en="<tags> — Search art: r34 genshin | r34 solo hentai")
    async def cmd_r34(self, event):
        """<tags> — Search art"""
        message = self._msg(event)
        args = self._args_raw(event).strip()
        if not args:
            return await self._answer(
                message,
                f"{EMOJI['warning']} "
                + self._s("no_args").format(p=self._p()))
        user_id, api_key = self._creds()
        if not user_id or not api_key:
            return await self._answer(
                message,
                f"{EMOJI['warning']} "
                + self._s("no_creds").format(p=self._p()))
        await self._answer(message, f"{EMOJI['clock']} {self._s('searching')}")
        posts = await self._fetch_posts(args, 0)
        if not posts:
            return await self._answer(
                message, f"{EMOJI['error']} {self._s('not_found')}")
        if len(self._sessions) >= 20:
            self._sessions.pop(next(iter(self._sessions)))
        sid = uuid.uuid4().hex[:8]
        session = {"query": args, "page": 0, "pid": 0, "posts": posts}
        self._sessions[sid] = session
        await self._send_photo_form(
            message, posts[0], self._nav_rows(sid, posts[0]), args)
