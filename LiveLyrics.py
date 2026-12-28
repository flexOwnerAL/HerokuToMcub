# meta developer: @H_SunMods && ported to mcub by @rootslop
# requires: aiohttp
# meta pic: https://r2.fakecrime.bio/uploads/6725e5a0-0c9e-48ed-be85-dfd857c2aa5f.jpg
# meta banner: https://r2.fakecrime.bio/uploads/6725e5a0-0c9e-48ed-be85-dfd857c2aa5f.jpg
# meta fhsdesc: Spotify, YaMusic, music, музыка, Lyrics, слова, текст, трек, песня

# name: LiveLyrics
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Синхронизированный текст текущей песни из Spotify/YaMusic (нативный порт под MCUB)
"""
LiveLyrics — нативный MCUB-fork порт модуля @H_SunMods.

Показывает синхронизированный текст текущего трека (lrclib +
synclrc), строка за строкой обновляя rich-форму по прогрессу
воспроизведения. Текущий трек берётся из модулей SpotifyMod /
YaMusic, если они установлены в этом же юзерботе и авторизованы;
автоустановка Heroku-модулей в MCUB невозможна — модуль честно
скажет об этом вместо фейковой установки.

Команды (префикс свой, динамический):
  snowl — Spotify | синхронизированный текст текущей песни
  ynowl — YaMusic | синхронизированный текст текущей песни

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import re
from typing import Any, Dict, Optional

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import ConfigValue, ModuleConfig, String

logger = logging.getLogger(__name__)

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

_UI = {
    "en": {
        "no_spotifymod": f"{EMOJI['error']} <b>SpotifyMod not found. Install an MCUB port of it first. You can also support developer:</b> @ke_mods",
        "no_yamusic": f"{EMOJI['error']} <b>YaMusicMod not found. Install an MCUB port of it first. You can also support developer:</b> @codrago_m",
        "no_auth_spotify": f"{EMOJI['warning']} <b>You are not authorized in SpotifyMod, visit your Saved Messages.</b>",
        "no_auth_yamusic": f"{EMOJI['warning']} <b>You are not authorized in YaMusicMod, visit your Saved Messages and setup token to continue.</b>",
        "no_spotify": f"{EMOJI['folder']} <b>Nothing is playing on Spotify.</b>",
        "no_ym": f"{EMOJI['folder']} <b>Nothing is playing on YaMusic.</b>",
        "no_lyrics": f"{EMOJI['error']} <b>Lyrics not found for:</b> <code>{{}}</code>",
        "not_synced": f"<i>{EMOJI['warning']} Lyrics are not synchronized.</i>\n\n",
        "track_ended": f"{EMOJI['warning']} Playback ended or track changed.",
        "header": f"{EMOJI['sparkle']} <b>{{}} - {{}}</b>\n\n",
        "timeout": f"<b>{EMOJI['clock']}</b> <b>Oopsi, looks like we've got a timeout here</b>.",
        "no_aiohttp": f"{EMOJI['error']} <b>aiohttp is not installed, lyrics requests are unavailable.</b>",
        "install_hint": "Auto-install of Heroku modules is not available in MCUB, install the module manually",
        "song_link": "🔗 song.link",
        "close": "❌ Close",
        "ok": "OK",
    },
    "ru": {
        "no_spotifymod": f"{EMOJI['error']} <b>SpotifyMod не найден, сначала установи его MCUB-порт. Вы также можете поддержать разработчика:</b> @ke_mods",
        "no_yamusic": f"{EMOJI['error']} <b>YaMusicMod не найден, сначала установи его MCUB-порт. Вы также можете поддержать разработчика:</b> @codrago_m",
        "no_auth_spotify": f"{EMOJI['warning']} <b>Вы не авторизованы в SpotifyMod. Перейдите в Избранное.</b>",
        "no_auth_yamusic": f"{EMOJI['warning']} <b>Вы не авторизованы в YaMusicMod, перейдите в Избранное и установите токен для продолжения работы.</b>",
        "no_spotify": f"{EMOJI['folder']} <b>В Spotify ничего не играет.</b>",
        "no_ym": f"{EMOJI['folder']} <b>В YaMusic ничего не играет.</b>",
        "no_lyrics": f"{EMOJI['error']} <b>Текст не найден для:</b> <code>{{}}</code>",
        "not_synced": f"<i>{EMOJI['warning']} Текст не синхронизирован.</i>\n\n",
        "track_ended": f"{EMOJI['warning']} Воспроизведение завершено или трек сменился.",
        "header": f"{EMOJI['sparkle']} <b>{{}} - {{}}</b>\n\n",
        "timeout": f"<b>{EMOJI['clock']}</b> <b>Упси, похоже кто-то словил таймаут.</b>",
        "no_aiohttp": f"{EMOJI['error']} <b>aiohttp не установлен, запросы текста недоступны.</b>",
        "install_hint": "Автоустановка Heroku-модулей в MCUB недоступна, установи модуль вручную",
        "song_link": "🔗 song.link",
        "close": "❌ Закрыть",
        "ok": "OK",
    },
}


class _FormHandle:
    """Ручка rich-формы: edit(text, rows) для живого обновления текста."""

    def __init__(self, module, rich_msg=None, plain_msg=None):
        self._module = module
        self._rich_msg = rich_msg
        self._plain_msg = plain_msg
        self._last = None

    async def edit(self, text, rows=None):
        if text == self._last:
            return self
        module = self._module
        if self._rich_msg is not None:
            rich = module._rich_html(text, rows)
            edit_rich = getattr(self._rich_msg, "edit_rich", None)
            if edit_rich is not None:
                try:
                    await edit_rich(html=rich)
                    self._last = text
                    return self
                except Exception:
                    pass
            try:
                from core.lib.types.inline_message import InlineMessage
                await InlineMessage.from_event(
                    self._rich_msg, kernel=module.kernel).edit_rich(html=rich)
                self._last = text
                return self
            except Exception:
                pass
        if self._plain_msg is not None:
            try:
                await self._plain_msg.edit(
                    text, parse_mode="html", link_preview=False)
                self._last = text
            except Exception:
                pass
        return self

    async def delete(self):
        for msg in (self._rich_msg, self._plain_msg):
            if msg is not None:
                try:
                    await msg.delete()
                    return
                except Exception:
                    pass


class LiveLyrics(ModuleBase):
    name = "LiveLyrics"
    version = "1.0.1"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Лайв слова текущей песни",
        "en": "Live lyrics of the current song",
    }

    config = ModuleConfig(
        ConfigValue(
            "emoji_current",
            '<a href="tg://emoji?id=5215679757366089921">🤯</a>',
            description="Emoji for the current line",
            validator=String(),
        ),
        ConfigValue(
            "dot", "♪",
            description="Instrumental emoji or text",
            validator=String(),
        ),
        ConfigValue(
            "text_lines", "6",
            description="Count lines in message, with synchronized text",
            validator=String(),
        ),
        ConfigValue(
            "lyrics_delay", "0.5",
            description="Delay in switching to a new timing sector with words",
            validator=String(),
        ),
        ConfigValue(
            "request_timeout", "12",
            description="Timeout value",
            validator=String(),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_snowl": "Spotify | показать синхронизированный текст песни",
            "cmd_ynowl": "YaMusic | показать синхронизированный текст песни",
        },
        "en": {
            "cmd_snowl": "Spotify | show synchronized lyrics for current track",
            "cmd_ynowl": "YaMusic | show synchronized lyrics for current track",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._active_tasks: Dict[Any, asyncio.Task] = {}
        self.lrclib_endpoint = "https://lrclib.net/api/search"
        self.synclrc_endpoint = "https://api.synclrc.dev"
        self._owner_id = 0

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        try:
            me = await self.client.get_me()
            self._owner_id = getattr(me, "id", 0) or 0
        except Exception:
            pass

    async def on_unload(self) -> None:
        for task in list(self._active_tasks.values()):
            task.cancel()
        self._active_tasks.clear()
        await super().on_unload()

    # ---------- MCUB adapter ----------
    def _p(self) -> str:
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

    def _t(self, key: str) -> str:
        table = _UI.get(self._lang()) or {}
        return table.get(key) or _UI["ru"].get(key) or key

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

    def _cfg_int(self, key: str, default: int) -> int:
        try:
            return int(float(str(self._cfg(key, str(default))).replace(",", ".")))
        except (TypeError, ValueError):
            return default

    def _cfg_float(self, key: str, default: float) -> float:
        try:
            return float(str(self._cfg(key, str(default))).replace(",", "."))
        except (TypeError, ValueError):
            return default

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

    @staticmethod
    def _button_style(label, callback, style=None) -> str:
        if style in ("primary", "success", "danger", "link"):
            return style
        text = str(label or "").lower()
        cb = getattr(callback, "__name__", "").lower()
        if "noop" in cb:
            return "link"
        if any(w in text or w in cb for w in (
                "удалить", "закрыть", "сброс", "остановить", "очистить",
                "отмена", "delete", "close", "reset", "stop", "clear",
                "cancel", "remove")) or any(
                m in text for m in ("🗑", "✖", "🚫")):
            return "danger"
        if "✅" in text or any(w in text or w in cb for w in (
                "продолжить", "подтверд", "сохранить", "применить",
                "включить", "continue", "confirm", "save", "apply",
                "enable", "ok")):
            return "success"
        if any(w in text or w in cb for w in (
                "назад", "вернуться", "back", "return")) or any(
                m in text for m in ("◀", "🔙", "«", "↩")):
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
        handle = await self._send_form_handle(event, text, rows, ttl=ttl)
        return handle is not None

    async def _send_form_handle(self, event, text: str, rows=None,
                                ttl: int = 86400) -> _FormHandle:
        chat_id = getattr(event, "chat_id", None) or getattr(
            self._msg(event), "chat_id", None)
        try:
            rich_form = getattr(self.subinline, "rich_form", None)
            if rich_form is not None and chat_id:
                success, rich_msg = await rich_form(
                    chat_id, self._rich_html(text, rows), ttl=ttl)
                if success:
                    try:
                        await self._msg(event).delete()
                    except Exception:
                        pass
                    handle = _FormHandle(self, rich_msg=rich_msg)
                    handle._last = text
                    return handle
        except Exception as e:
            logger.warning("%s: rich form failed: %s", self.name, e)
        await self._answer(event, text)
        handle = _FormHandle(self, plain_msg=self._msg(event))
        handle._last = text
        return handle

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
    def _caller_id_of(call) -> int:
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
        if not uid:
            uid = getattr(call, "user_id", None) or getattr(call, "sender_id", None)
        try:
            return int(uid or 0)
        except (TypeError, ValueError):
            return 0

    # ---------- other modules ----------
    def _lookup(self, module_name: str):
        """Найти другой установленный модуль (SpotifyMod/YaMusic), если есть."""
        for owner in (self, getattr(self, "kernel", None)):
            lookup = getattr(owner, "lookup", None)
            if callable(lookup):
                try:
                    mod = lookup(module_name)
                except Exception:
                    mod = None
                if mod is not None:
                    return mod
        kernel = getattr(self, "kernel", None)
        for attr in ("modules", "loaded_modules", "_modules"):
            registry = getattr(kernel, attr, None)
            if isinstance(registry, dict):
                if module_name in registry:
                    return registry[module_name]
                for mod in registry.values():
                    if getattr(mod, "name", None) == module_name:
                        return mod
            elif isinstance(registry, (list, tuple)):
                for mod in registry:
                    if getattr(mod, "name", None) == module_name:
                        return mod
        return None

    async def _invoke(self, command_name: str) -> None:
        invoke = getattr(self, "invoke", None)
        if callable(invoke):
            try:
                await invoke(command_name, " ", "me")
            except Exception:
                pass

    @staticmethod
    def _mod_value(mod, key: str):
        getter = getattr(mod, "get", None)
        if callable(getter):
            try:
                return getter(key)
            except Exception:
                pass
        return getattr(mod, key, None)

    def _mod_config_value(self, mod, key: str):
        cfg = getattr(mod, "config", None)
        if cfg is not None:
            try:
                value = cfg.get(key)
            except Exception:
                value = None
            if value:
                return value
        raw = self._mod_value(mod, "__config__")
        if isinstance(raw, dict):
            return raw.get(key)
        return None

    # ---------- lyrics providers ----------
    async def get_data(self, url, params):
        try:
            import aiohttp
        except ImportError:
            raise RuntimeError("aiohttp is not installed")
        timeout = aiohttp.ClientTimeout(
            total=self._cfg_int("request_timeout", 12))
        async with aiohttp.ClientSession() as session:
            async with session.get(url, params=params, timeout=timeout) as resp:
                if resp.status != 200:
                    return None
                return await resp.json(content_type=None)

    async def lrclib_api(self, artist, track):
        results = await self.get_data(
            self.lrclib_endpoint,
            {"track_name": track, "artist_name": artist},
        )
        plain_lrc = None
        for item in results or []:
            if item.get("instrumental"):
                continue
            if item.get("syncedLyrics"):
                return item["syncedLyrics"], item.get("plainLyrics")
            plain_lrc = plain_lrc or item.get("plainLyrics")
        return None, plain_lrc

    async def synclrc_api(self, artist, track):
        title = track.split(" - ")[0].strip()
        results = await self.get_data(
            f"{self.synclrc_endpoint}/search",
            {"q": f"{artist} {title}"},
        )
        plain_lrc = None
        for item in (results or {}).get("results") or []:
            if item.get("instrumental"):
                continue
            lrc = item.get("lyrics") or {}
            if lrc.get("synced"):
                return lrc["synced"], lrc.get("plain")
            plain_lrc = plain_lrc or lrc.get("plain")
        exact = await self.get_data(
            f"{self.synclrc_endpoint}/lyrics",
            {"track": title, "artist": artist},
        ) or {}
        if exact.get("synced"):
            return exact["synced"], exact.get("plain")
        return None, plain_lrc or exact.get("plain")

    async def get_lyrics(self, artist: str, track: str):
        clean_track = re.sub(r"\(.*?\)|\[.*?\]", "", track).strip()
        try:
            for provider in (self.lrclib_api, self.synclrc_api):
                synced, plain = await provider(artist, clean_track)
                if synced or plain:
                    return {"syncedLyrics": synced, "plainLyrics": plain or ""}
        except asyncio.TimeoutError:
            return {"timeout": True}
        return None

    @staticmethod
    def parse_synced(synced_text: str) -> list:
        lines = []
        for line in synced_text.split("\n"):
            m = re.search(r"\[(\d+):(\d+\.\d+)\](.*)", line)
            if m:
                mins, secs, text = m.groups()
                lines.append({
                    "time": (int(mins) * 60 + float(secs)) * 1000,
                    "text": text.strip(),
                })
        return lines

    def build_lyrics(self, artist, track, lines, plain, progress_ms):
        header = self._t("header").format(
            html.escape(str(artist)), html.escape(str(track)))
        if lines:
            curr_idx = 0
            for i, line in enumerate(lines):
                if progress_ms >= line["time"]:
                    curr_idx = i
            text_lines = max(1, self._cfg_int("text_lines", 6))
            l_start = max(0, curr_idx - 1)
            l_end = min(len(lines), l_start + text_lines)
            rows = []
            for i in range(l_start, l_end):
                t = lines[i]["text"] or self._cfg("dot", "♪")
                if i == curr_idx:
                    rows.append(
                        f"<b>{self._cfg('emoji_current')} {html.escape(str(t))}</b>")
                else:
                    rows.append(f"<code>{html.escape(str(t))}</code>")
            return header + "\n".join(rows)
        return (header + self._t("not_synced")
                + f"<blockquote expandable>{html.escape((plain or '')[:4000])}</blockquote>")

    def build_keyboard(self, song_url):
        return [
            [f'<a href="{html.escape(str(song_url), quote=True)}">'
             f"{html.escape(self._t('song_link'))}</a>"],
            [{"text": self._t("close"), "callback": self._cb_close}],
        ]

    async def _cb_close(self, call):
        if self._owner_id and self._caller_id_of(call) not in (0, self._owner_id):
            await self._answer_call(call, "Только владелец", alert=True)
            return
        for track_id, task in list(self._active_tasks.items()):
            task.cancel()
            self._active_tasks.pop(track_id, None)
        await self._answer_call(call)
        try:
            await call.delete()
        except Exception:
            await self._edit_call(
                call, f"{EMOJI['error']} <b>{html.escape(self._t('close'))}</b>")

    async def _cb_install_hint(self, call, heroku_module: str = ""):
        # В MCUB нельзя скачать и поставить Heroku-модуль как в оригинале.
        await self._answer_call(call, self._t("install_hint"), alert=True)

    async def _cb_ok_close(self, call):
        await self._answer_call(call)
        try:
            await call.delete()
        except Exception:
            await self._edit_call(call, f"{EMOJI['check']} <b>OK</b>")

    # ---------- playback ----------
    async def _spotify_playback(self, mod):
        sp = getattr(mod, "sp", None)
        current = getattr(sp, "current_playback", None)
        if not callable(current):
            return None
        try:
            return await asyncio.to_thread(current)
        except Exception:
            return None

    async def _yamusic_playback(self, mod):
        for attr in ("_YaMusicMod__get_now_playing", "get_now_playing",
                     "_get_now_playing"):
            fn = getattr(mod, attr, None)
            if callable(fn):
                try:
                    return await fn()
                except Exception:
                    return None
        return None

    async def _playback(self, mod, source: str):
        if source == "SpotifyMod":
            return await self._spotify_playback(mod)
        return await self._yamusic_playback(mod)

    @staticmethod
    def _playback_track_id(playback, source: str):
        if not playback:
            return None
        if source == "SpotifyMod":
            item = playback.get("item") if isinstance(playback, dict) else None
            return item.get("id") if isinstance(item, dict) else None
        track = playback.get("track") if isinstance(playback, dict) else None
        return track.get("track_id") if isinstance(track, dict) else None

    async def za_loop_a(self, form, mod, track_id, artist_name, track_name,
                        song_url, lines, plain, source: str):
        try:
            while True:
                playback = await self._playback(mod, source)
                if self._playback_track_id(playback, source) != track_id:
                    try:
                        await form.edit(
                            self._t("track_ended"),
                            [[{"text": self._t("close"),
                               "callback": self._cb_close}]])
                    except Exception:
                        pass
                    break
                progress = playback.get("progress_ms", 0) or 0
                content = self.build_lyrics(
                    artist_name, track_name, lines, plain, progress)
                await form.edit(content, self.build_keyboard(song_url))
                if not lines:
                    break
                await asyncio.sleep(
                    max(0.1, self._cfg_float("lyrics_delay", 0.5)))
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        finally:
            self._active_tasks.pop(track_id, None)

    async def _show_lyrics(self, message, source: str):
        is_spotify = source == "SpotifyMod"
        mod = self._lookup(source)
        if not mod:
            text = self._t("no_spotifymod" if is_spotify else "no_yamusic")
            rows = [[{"text": "SpotifyMod" if is_spotify else "Install YaMusicMod",
                      "callback": self._cb_install_hint, "args": (source,)}],
                    [{"text": self._t("close"), "callback": self._cb_close}]]
            await self._send_form(message, text, rows, ttl=86400)
            return

        authorized = (self._mod_value(mod, "acs_tkn") if is_spotify
                      else self._mod_config_value(mod, "token"))
        if not authorized:
            await self._invoke("sauth" if is_spotify else "yguide")
            text = self._t("no_auth_spotify" if is_spotify else "no_auth_yamusic")
            rows = [[{"text": self._t("ok"), "callback": self._cb_ok_close}]]
            await self._send_form(message, text, rows, ttl=86400)
            return

        playback = await self._playback(mod, source)
        if is_spotify:
            if not playback or not playback.get("item"):
                await self._answer(message, self._t("no_spotify"))
                return
            track = playback["item"]
            track_id = track["id"]
            artist_name = track["artists"][0]["name"]
            track_name = track["name"]
        else:
            if not playback or not playback.get("track"):
                await self._answer(message, self._t("no_ym"))
                return
            track = playback["track"]
            track_id = track["track_id"]
            artists = track.get("artist") or []
            artist_name = ", ".join(artists) if isinstance(artists, list) else str(artists)
            track_name = track["title"]
        song_url = f"https://song.link/s/{track_id}"

        old = self._active_tasks.pop(track_id, None)
        if old:
            old.cancel()

        try:
            data = await self.get_lyrics(artist_name, track_name)
        except RuntimeError:
            await self._answer(message, self._t("no_aiohttp"))
            return
        if data and data.get("timeout"):
            await self._answer(message, self._t("timeout"))
            return
        if not data or data.get("instrumental"):
            await self._answer(message, self._t("no_lyrics").format(
                f"{html.escape(str(track_name))} - {html.escape(str(artist_name))}"))
            return

        synced_raw = data.get("syncedLyrics")
        plain = data.get("plainLyrics", "")
        lines = self.parse_synced(synced_raw) if synced_raw else []
        form = await self._send_form_handle(
            message,
            self.build_lyrics(artist_name, track_name, lines, plain,
                              playback.get("progress_ms", 0) or 0),
            self.build_keyboard(song_url), ttl=86400)
        self._active_tasks[track_id] = asyncio.ensure_future(
            self.za_loop_a(form, mod, track_id, artist_name, track_name,
                           song_url, lines, plain, source))

    # ---------- commands ----------
    @command("snowl",
             doc_ru="Spotify | показать синхронизированный текст песни",
             doc_en="Spotify | show synchronized lyrics for current track")
    async def cmd_snowl(self, message):
        """Spotify | show synchronized lyrics for current track"""
        await self._show_lyrics(self._msg(message), "SpotifyMod")

    @command("ynowl",
             doc_ru="YaMusic | показать синхронизированный текст песни",
             doc_en="YaMusic | show synchronized lyrics for current track")
    async def cmd_ynowl(self, message):
        """YaMusic | show synchronized lyrics for current track"""
        await self._show_lyrics(self._msg(message), "YaMusic")
