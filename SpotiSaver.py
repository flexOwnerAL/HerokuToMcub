# requires: httpx
# meta developer: @SunnexGB && ported to mcub by @rootslop
# meta pic: https://r2.fakecrime.bio/uploads/ddf03169-09fe-4eb1-8eea-bad1a4cc4ada.jpg
# meta banner: https://r2.fakecrime.bio/uploads/ddf03169-09fe-4eb1-8eea-bad1a4cc4ada.jpg

# name: SpotiSaver
# author: @SunnexGB && ported to mcub by @rootslop
# version: 1.0.2
# description: Скачивание музыки из Spotify по ссылке (нативный порт под MCUB)
"""
SpotiSaver — нативный MCUB-fork порт модуля @SunnexGB.

Скачивание трека из Spotify по ссылке через spotyloader.com.
Автор в оригинале пометил модуль неподдерживаемым (API нестабильны)
и закрыл его флагом dev_is_alive=false — в порте то же самое: пока в
конфиге dev_is_alive не включён, команда отвечает этим сообщением.
Включите на свой риск: fcfg SpotiSaver dev_is_alive true.
Без ссылки пробует взять текущий трек из SpotifyMod, если такой
модуль найдётся в MCUB (в оригинале — lookup Heroku).

Команды (префикс свой, динамический):
  spotsave <ссылка> — скачать трек из Spotify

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



import os
import tempfile

_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/146.0.0.0 Safari/537.36"),
    "Accept": "application/json",
    "Content-Type": "application/json",
    "Origin": "https://spotyloader.com",
    "Referer": "https://spotyloader.com/",
}
_API_URL = "https://spotyloader.com/api/spotify"
_STORAGE_URL = ("https://usc1.contabostorage.com/"
                "de91f9e22993446b9f80b560103d3e27:tracks/tracks/spotify")


class SpotiSaver(_McubAdapter, ModuleBase):
    name = "SpotiSaver"
    version = "1.0.1"
    author = "@SunnexGB && ported to mcub by @rootslop"
    description = {
        "ru": "Скачивание музыки из Spotify по ссылке",
        "en": "Downloading music from Spotify by link",
    }

    config = ModuleConfig(
        ConfigValue(
            "TimeOut", "60",
            description="Время ожидания ответа в секундах (минимум 30)",
            validator=String(),
        ),
        ConfigValue(
            "Attempts", "15",
            description="Кол-во попыток проверки статуса",
            validator=String(),
        ),
        ConfigValue(
            "dev_is_alive", "false",
            description="Автор закрыл модуль из-за нестабильных API; true включает скачивание на свой риск",
            validator=Choice(choices=["true", "false"]),
        ),
    )

    _cmd_texts = {
        "ru": {"cmd_spotsave": "<ссылка> — Скачать трек из Spotify"},
        "en": {"cmd_spotsave": "<link> — Download track from Spotify"},
    }
    strings = _cmd_texts  # MCUB descriptions; UI reads _cmd_texts (self._cmd_texts is replaced by MCUB)

    _ui_texts = {
        "ru": {
            "dead": ("Поддержка модуля прекращена из-за нестабильных API, "
                     "приношу свои извинения... Возможно, вскоре я найду "
                     "хороший и стабильный способ скачивать музыку со "
                     "Spotify, но сейчас я не готов заниматься поддержкой "
                     "данного модуля. Спасибо за понимание."),
            "downloading": "<b>Скачиваю:</b> <code>{}</code>",
            "error": "<b>Ошибка, смотри логи!</b>",
            "done": "<b>Готово!</b>",
            "no_spotifymod": "<b>SpotifyMod не найден.</b> Укажите ссылку на трек.",
            "no_spotify": "<b>В Spotify ничего не играет.</b>",
            "nf_id": "<b>ID песни не найден.</b> Нужна ссылка вида open.spotify.com/track/...",
            "nf_track": "<b>Песня не найдена.</b>",
            "timeout": "<b>Таймаут! Попробуй ещё раз.</b>",
            "no_httpx": "<b>Нет библиотеки httpx, скачивание недоступно.</b>",
        },
        "en": {
            "dead": ("This mod is no longer supported because the APIs are "
                     "unstable, sorry about that... Maybe I'll find a good, "
                     "stable way to download music from Spotify soon, but "
                     "right now I'm not ready to keep supporting this mod. "
                     "Thanks for understanding."),
            "downloading": "<b>Downloading:</b> <code>{}</code>",
            "error": "<b>Error, see logs!</b>",
            "done": "<b>Done!</b>",
            "no_spotifymod": "<b>SpotifyMod not found.</b> Provide a track link.",
            "no_spotify": "<b>Nothing is playing on Spotify.</b>",
            "nf_id": "<b>ID key not found!</b> Need an open.spotify.com/track/... link.",
            "nf_track": "<b>Song not found.</b>",
            "timeout": "<b>Timeout! Try again.</b>",
            "no_httpx": "<b>httpx library is missing, downloading is unavailable.</b>",
        },
    }

    def _timeout(self) -> int:
        return self._cfg_int("TimeOut", 60, lo=30)

    def _lookup_spotifymod(self):
        kernel = getattr(self, "kernel", None)
        for getter_name in ("get_module", "lookup", "find_module"):
            getter = getattr(kernel, getter_name, None)
            if callable(getter):
                try:
                    mod = getter("SpotifyMod")
                except Exception:
                    mod = None
                if mod is not None:
                    return mod
        for attr in ("modules", "loaded_modules", "_modules"):
            modules = getattr(kernel, attr, None)
            if isinstance(modules, dict):
                for key, mod in modules.items():
                    if str(key).lower() == "spotifymod":
                        return mod
                    if getattr(mod, "name", "") == "SpotifyMod":
                        return mod
        return None

    async def _current_spotify_url(self):
        spotifymod = self._lookup_spotifymod()
        if not spotifymod or not getattr(spotifymod, "sp", None):
            return None
        try:
            playback = await asyncio.to_thread(spotifymod.sp.current_playback)
        except Exception:
            return None
        if not playback or not playback.get("is_playing"):
            return None
        track_id = (playback.get("item") or {}).get("id")
        return f"https://open.spotify.com/track/{track_id}" if track_id else None

    async def _track_data(self, client, track_url: str):
        resp = await client.get(f"{_API_URL}/info",
                                params={"url": track_url},
                                headers=_HEADERS, timeout=self._timeout())
        info = resp.json()
        post = info.get("post", {}) or {}
        track_name = str(post.get("name", "") or "").strip()
        artists = str(post.get("artist", "") or "").strip()
        if artists and track_name:
            full_name = (track_name if artists.lower() in track_name.lower()
                         else f"{artists} - {track_name}")
        else:
            full_name = track_name or artists
        return full_name, track_name, artists

    async def _wait_download_url(self, client, track_id: str, task_id):
        download_url = f"{_STORAGE_URL}/{track_id}/m4a.m4a"
        for _ in range(self._cfg_int("Attempts", 15, lo=1)):
            try:
                head = await client.head(download_url, timeout=5)
                if head.status_code == 200:
                    return download_url
            except Exception:
                pass
            if task_id:
                try:
                    resp = await client.get(
                        f"{_API_URL}/track/status/{task_id}",
                        headers=_HEADERS, timeout=self._timeout())
                    status = resp.json()
                    state = str(status.get("status")
                                or status.get("state") or "").lower()
                    if state in ("completed", "success", "done", "ready") \
                            or status.get("url"):
                        return status.get("url") or download_url
                except Exception:
                    pass
            await asyncio.sleep(2)
        return None

    @command("spotsave", doc_ru="<ссылка> — Скачать трек из Spotify",
             doc_en="<link> — Download track from Spotify")
    async def cmd_spotsave(self, event):
        """<link> - Download track from Spotify"""
        message = self._msg(event)
        if not self._cfg_flag("dev_is_alive", False):
            return await self._answer(
                message, f"{EMOJI['warning']} {html.escape(self._s('dead'))}")
        args = self._args_raw(event).strip()
        if not args:
            if not self._lookup_spotifymod():
                return await self._answer(
                    message, f"{EMOJI['error']} {self._s('no_spotifymod')}")
            args = await self._current_spotify_url()
            if not args:
                return await self._answer(
                    message, f"{EMOJI['folder']} {self._s('no_spotify')}")
        if "track/" not in args:
            return await self._answer(
                message, f"{EMOJI['error']} {self._s('nf_id')}")
        track_url = args.split("?")[0].strip()
        track_id = track_url.split("track/")[1].split("/")[0]
        try:
            import httpx
        except Exception:
            return await self._answer(
                message, f"{EMOJI['error']} {self._s('no_httpx')}")
        tmp_path = None
        try:
            async with httpx.AsyncClient(follow_redirects=True) as client:
                full_name, track_name, artists = await self._track_data(
                    client, track_url)
                if not track_name:
                    return await self._answer(
                        message, f"{EMOJI['error']} {self._s('nf_track')}")
                conv_resp = await client.post(
                    f"{_API_URL}/track", headers=_HEADERS,
                    json={"url": track_url, "format": "m4a"},
                    timeout=self._timeout())
                conv = conv_resp.json()
                task_id = (conv.get("jobId") or conv.get("id")
                           or conv.get("taskId"))
                await self._answer(
                    message,
                    f"{EMOJI['clock']} "
                    + self._s("downloading").format(html.escape(full_name)))
                download_url = await self._wait_download_url(
                    client, track_id, task_id)
                if not download_url:
                    return await self._answer(
                        message, f"{EMOJI['error']} {self._s('timeout')}")
                file_resp = await client.get(
                    download_url,
                    headers={"User-Agent": _HEADERS["User-Agent"]},
                    timeout=self._timeout())
                song_name = re.sub(r'[\\/*?:"<>|]', "", full_name).strip() \
                    or "track"
                fd, tmp_path = tempfile.mkstemp(
                    suffix=".m4a", prefix=song_name[:60] + "-")
                with os.fdopen(fd, "wb") as fh:
                    fh.write(file_resp.content)
            attributes = []
            try:
                from telethon.tl.types import DocumentAttributeAudio
                attributes = [DocumentAttributeAudio(
                    duration=0, title=track_name, performer=artists)]
            except Exception:
                attributes = []
            await self.client.send_file(
                message.chat_id, tmp_path,
                caption=f"{EMOJI['check']} {self._s('done')}",
                parse_mode="html", reply_to=message.id,
                attributes=attributes or None)
            try:
                await message.delete()
            except Exception:
                pass
        except Exception:
            logger.exception("SpotiSaver: download failed")
            await self._answer(message, f"{EMOJI['error']} {self._s('error')}")
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
