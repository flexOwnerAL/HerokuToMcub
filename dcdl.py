# Copyright (c) 2026 Dinger_JC
# 🔒 Licensed under the MIT
# 🌐 https://opensource.org/license/mit

# requires: curl-cffi beautifulsoup4
# meta banner: https://github.com/SunnexGB/Heroku-Modules/blob/main/Assets/dcdl/dcdl.png?raw=true
# meta pic: https://github.com/SunnexGB/Heroku-Modules/blob/main/Assets/dcdl/dcdl.png?raw=true
# meta fhsdesc: Downloader, Porn, Загрузчик, порно, 18+
# meta developer: @H_SunMods && ported to mcub by @rootslop

# name: dcdl
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Adult video downloader (Deubaso Composifity): панель, превью, прогресс, история (нативный порт под MCUB)
"""
dcdl (Deubaso Composifity) — нативный MCUB-fork порт модуля @H_SunMods.

Панель загрузки видео 18+ сайтов оригинала (Strip2, AnalMedia,
Rule34Video, XGroovy, PornoBomba): проверка ссылки, превью, размер/
качество/FPS/длительность (ffprobe если есть), подтверждение большой
загрузки, прогресс со скоростью, стоп с вопросом про фрагменты,
настройки (папка, хранить на диске, история), история по датам, инфо.
Ссылка вставляется аргументом команды или ответом на сообщение со
ссылкой (switch-inline ввода в rich-формах MCUB нет), папка меняется
в конфиге модуля.

Команды (префикс свой, динамический):
  dcdl [ссылка] — открыть панель / сразу проверить ссылку

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import math
import os
import re
import shutil
import time
from datetime import timedelta
from fractions import Fraction
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import Choice, ConfigValue, ModuleConfig, String

logger = logging.getLogger(__name__)

_EMOJI_IDS = {
    "check": ("5118861066981344121", "✅"),
    "error": ("5352826511328061481", "✖️"),
    "warning": ("5348171325124943057", "🔺"),
    "search": ("5348549041728826116", "🎯"),
    "file": ("5352957447701047124", "📝"),
    "folder": ("5352954217885639975", "💭"),
    "settings": ("5348038425951904524", "🎚️"),
    "shield": ("5350363386238512939", "🔘"),
    "sparkle": ("5352775628850505976", "💫"),
    "link": ("5352830479877843657", "🌐"),
    "clock": ("5418384076090420168", "⏳"),
    "send": ("5350454607048913749", "➡️"),
    "green": ("5280654855843646320", "🟢"),
}
EMOJI = {
    key: f'<a href="tg://emoji?id={emoji_id}">{char}</a>'
    for key, (emoji_id, char) in _EMOJI_IDS.items()
}
_HREF_EMOJI_RE = re.compile(
    r'<a\s+href=["\']tg://emoji\?id=(\d+)["\']\s*>(.*?)</a>', re.S)

_SITES = {
    "strip2": {
        "name": "Strip2",
        "domain": "vps402.strip2.co",
        "preview": r"https://ru-xts\.spac\.me/tfil/[^\"']+\.jpg",
        "title": r"\s*[-–—]\s*Strip2\.co\s*$",
    },
    "analmedia": {
        "name": "AnalMedia",
        "domain": "anal.media",
        "preview": r"https://anal\\.media/uploads/img/[^\"']+\\.jpg",
        "title": r"\s*[-–—]\s*AnalMedia\s*$",
    },
    "rule34video": {
        "name": "Rule34Video",
        "domain": "rule34video.com",
        "preview": r"https://rule34video\.com/contents/videos_screenshots/\d+/\d+/preview_{tag}\.mp4\.jpg",
        "title": r"(?!)",
    },
    "xgroovy": {
        "name": "XGroovy",
        "domain": "rt.xgroovy.com",
        "preview": r"https://i\.xgroovy\.com/contents/videos_screenshots/[^\"']+\.jpg",
        "title": r"(?!)",
    },
    "pornobomba": {
        "name": "PornoBomba",
        "domain": "porno-bomba.net",
        "preview": r"https://img\.pbembed\.me/contents/videos_screenshots/\d+/\d+/preview_m\.mp4\.jpg",
        "title": r"\s*порно видео онлайн смотреть бесплатно\s*$",
    },
}
_DOMAINS = {info["domain"]: name for name, info in _SITES.items()}
_SITE_NAMES = ", ".join(info["name"] for info in _SITES.values())
_QUALITY_TAGS = ("4k", "2k", "1080p", "720p", "640p", "480p", "360p",
                 "240p", "144p")
_BUSY_STATES = ("checking", "downloading", "uploading")


class dcdl(ModuleBase):
    name = "dcdl"
    version = "1.0.1"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Загрузчик видео 18+ с панелью, превью, прогрессом и историей",
        "en": "Adult video downloader with panel, preview, progress and history",
    }

    config = ModuleConfig(
        ConfigValue(
            "download_folder", "/tmp",
            description="Download folder",
            validator=String(),
        ),
        ConfigValue(
            "keep_on_disk", "false",
            description="Keep downloaded files on disk after sending to chat, true/false",
            validator=Choice(choices=["true", "false"]),
        ),
        ConfigValue(
            "save_history", "true",
            description="Save links of checked videos to the history, true/false",
            validator=Choice(choices=["true", "false"]),
        ),
    )

    _ui_texts = {
        "ru": {"cmd_dcdl": "[ссылка] — открыть панель загрузки видео"},
        "en": {"cmd_dcdl": "[link] — open the video download panel"},
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    _UI = {
        "input_link": "Send the video link",
        "empty_value": "-",
        "unknown": "Unknown",
        "yes_value": "Yes",
        "no_value": "No",
        "state_idle": "Download status will be displayed here",
        "state_checking": "Checking...",
        "state_connection": "Connection...",
        "state_info": "Getting info...",
        "state_ready": "Video is ready!",
        "state_downloading": "Downloading video...",
        "state_sending": "Sending...",
        "state_sent": "Done <3",
        "state_saved": "Video downloaded: {path}",
        "state_aborted": "Download aborted",
        "state_error": "Error: {error}",
        "toast_no_link": "Insert a link first",
        "toast_busy": "A task is already running",
        "toast_nothing_to_stop": "Nothing to stop",
        "toast_history_cleared": "History cleared",
        "error_unsupported": "Downloads are only available from {sites}",
        "error_extract": "Video extraction error",
        "error_deps": "beautifulsoup4/curl-cffi are not installed",
        "log_probe_failed": "Video info probe failed",
        "log_failed": "Download failed",
        "history_empty": "History is empty",
        "closed": "Panel closed",
        "only_owner": "Only the owner can use this panel",
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.application_title = "Deubaso Composifity"
        self.application_version = "2026.12.10.3"
        self.placeholder_preview = "https://raw.githubusercontent.com/Dinger-JC/Deubaso-Composifity/main/main/images/png/preview.png"
        self.patterns = {
            "link": r"https?://\S+",
            "filename": r'[\\/:*?"<>|\s]+',
            "best_preview": r"_m(\.mp4\.jpg)$",
            "pornobomba_video": r'https?://[^\s"\'<>]+?/get_file/\d+/[0-9a-f]+/\d+/\d+/\d+\.mp4/?',
        }
        self.progress_steps = 10
        self.impersonation = "chrome131"
        self.request_timeout = 30
        self.probe_timeout = 20
        self.update_interval = 2
        self.history_limit = 100
        self.chunk_size = 256 * 1024
        self.megabyte = 1024 * 1024
        self.gigabyte = 1024 * 1024 * 1024
        self.base_headers = {
            "sec-ch-ua": '"Not_A Brand";v="8", "Chromium";v="131", "Google Chrome";v="131"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
            "upgrade-insecure-requests": "1",
            "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.6778.109 Safari/537.36",
            "accept": "*/*",
            "sec-fetch-site": "cross-site",
            "sec-fetch-mode": "cors",
            "sec-fetch-user": "?1",
            "sec-fetch-dest": "video",
            "accept-language": "ru,en-US;q=0.9,en;q=0.8",
            "range": "bytes=0-",
        }
        self._history: List[Dict[str, Any]] = []
        self._owner_id = 0
        self.win = self._new_win()

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        data = await self._db_get_json("history", [])
        self._history = data if isinstance(data, list) else []
        try:
            me = await self.client.get_me()
            self._owner_id = int(me.id)
        except Exception:
            pass

    async def on_unload(self) -> None:
        self._cancel_dl()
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
        return "ru"

    def _s(self, key: str) -> str:
        table = self._ui_texts.get(self._lang()) or {}
        if key in table:
            return table[key]
        for fallback in ("ru", "en"):
            table = self._ui_texts.get(fallback) or {}
            if key in table:
                return table[key]
        return key

    def _ui(self, key: str, **values) -> str:
        text = self._UI.get(key, key)
        if values:
            try:
                text = text.format(**{
                    k: html.escape(str(v)) for k, v in values.items()})
            except Exception:
                pass
        return text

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
                await message.reply(text, parse_mode="html",
                                    link_preview=False)
            except Exception:
                logger.warning("%s: answer failed", self.name)

    def _cfg(self, key: str, default: str = "") -> str:
        try:
            value = self.config.get(key)
        except Exception:
            value = None
        return default if value is None else str(value)

    def _flag(self, key: str, default: bool = False) -> bool:
        value = self._cfg(key, "true" if default else "false")
        return value.strip().lower() in ("true", "1", "yes", "on", "да")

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
            data = json.loads(raw) if isinstance(raw, str) and raw.strip() \
                else default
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
        if any(w in text for w in ("stop", "cancel", "delete", "close",
                                   "clear")):
            return "danger"
        if any(w in text for w in ("download", "yes")):
            return "success"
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
                         ttl: int = 86400) -> bool:
        chat_id = getattr(event, "chat_id", None) or getattr(
            self._msg(event), "chat_id", None)
        try:
            rich_form = getattr(self.subinline, "rich_form", None)
            if rich_form is not None and chat_id:
                success, form_msg = await rich_form(
                    chat_id, self._rich_html(text, rows), ttl=ttl)
                if success:
                    self.win["form_msg"] = form_msg
                    self.win["chat_id"] = chat_id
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
    def _caller_id(call) -> int:
        user = getattr(call, "from_user", None)
        if user is not None:
            if isinstance(user, int):
                return user
            if isinstance(user, dict):
                return int(user.get("id", 0) or 0)
            uid = getattr(user, "id", None)
            if uid:
                return int(uid)
        for attr in ("user_id", "sender_id"):
            uid = getattr(call, attr, None)
            if uid:
                return int(uid)
        for attr in ("_call", "_query", "callback_query", "event", "query"):
            raw = getattr(call, attr, None)
            if raw is not None:
                uid = getattr(raw, "user_id", None) or getattr(
                    raw, "sender_id", None)
                if uid:
                    return int(uid)
                user = getattr(raw, "from_user", None)
                if user is not None and getattr(user, "id", None):
                    return int(user.id)
        return 0

    # ---------- состояние панели ----------
    def _new_win(self) -> Dict[str, Any]:
        return {
            "state": "idle", "view": "main", "form_msg": None,
            "chat_id": None, "task": None, "status": None, "link": None,
            "title": _SITE_NAMES, "video_url": None,
            "preview_url": self.placeholder_preview, "headers": None,
            "size_bytes": None, "quality": None, "fps": None,
            "duration": None, "downloaded": 0, "speed": None,
            "max_speed": None, "partial_path": "", "final_path": "",
        }

    def _apply_link(self, link: str) -> None:
        kept = {k: self.win[k] for k in ("form_msg", "chat_id")}
        self.win = self._new_win()
        self.win.update(kept, link=link)
        self._set_status("state_idle")

    def _find_link(self, content: str) -> Optional[str]:
        match = re.search(self.patterns["link"], content or "")
        return match.group(0) if match else None

    @staticmethod
    def _detect_site(link: str) -> Optional[str]:
        return _DOMAINS.get(urlparse(link).netloc)

    def _set_status(self, key: str, **values) -> None:
        self.win["status"] = self._ui(key, **values)

    def _cancel_dl(self) -> None:
        task = self.win.get("task")
        if task and not task.done():
            task.cancel()

    @staticmethod
    def _delete_files(*paths) -> None:
        for path in paths:
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass

    def _display_size(self, size_bytes) -> str:
        if size_bytes is None:
            return self._ui("empty_value")
        if size_bytes == 0:
            return self._ui("unknown")
        if size_bytes >= self.gigabyte:
            return f"{size_bytes / self.gigabyte:.2f} GB"
        return f"{size_bytes / self.megabyte:.1f} MB"

    def _display_speed(self, speed) -> str:
        if speed is None:
            return self._ui("empty_value")
        return f"{speed:.2f} MB/s"

    def _display_info(self, value) -> str:
        return self._ui("empty_value") if value is None else str(value)

    def _display_progress(self) -> str:
        win = self.win
        if win["size_bytes"]:
            return f"{win['downloaded'] * 100 / win['size_bytes']:.0f}%"
        return self._display_size(win["downloaded"])

    def _display_percent(self) -> str:
        win = self.win
        if win["state"] not in ("downloading", "uploading") \
                or not win["size_bytes"]:
            return "ㅤ"
        percent = min(100, win["downloaded"] * 100 // win["size_bytes"])
        step = 100 // self.progress_steps
        return f"{percent // step * step}%"

    def _generate_headers(self, domain: str) -> Dict[str, str]:
        return {**self.base_headers, "referer": f"https://{domain}/"}

    # ---------- рендер видов ----------
    def _header(self) -> str:
        return (f"{EMOJI['sparkle']} <b>{self.application_title}</b> "
                f"<i>Version: {self.application_version}</i>")

    def _btn(self, text: str, action: str, style: str = "primary"):
        return {"text": text, "callback": self._cb_action,
                "args": (action,), "style": style}

    def _render(self, view: str):
        return getattr(self, f"_{view}_window")()

    def _main_window(self):
        win = self.win
        size = self._display_size(win["size_bytes"])
        if win["state"] == "downloading":
            size = f"{self._display_size(win['downloaded'])} / {size}"
        preview = html.escape(str(win["preview_url"]), quote=True)
        lines = [
            self._header(),
            f'<blockquote><img src="{preview}"/></blockquote>',
            f"{EMOJI['link']} {self._ui('input_link')}: "
            f"<code>{self._p()}dcdl &lt;link&gt;</code>",
            f"<b>{html.escape(str(win['title']))}</b>",
            str(win["status"] or ""),
            f"<b>{self._display_percent()}</b>",
            (f"Speed: <code>{self._display_speed(win['speed'])}</code> | "
             f"Max speed: <code>{self._display_speed(win['max_speed'])}</code> | "
             f"Size: <code>{size}</code>"),
            (f"Quality: <code>{self._display_info(win['quality'])}</code> | "
             f"FPS: <code>{self._display_info(win['fps'])}</code> | "
             f"Duration: <code>{self._display_info(win['duration'])}</code>"),
        ]
        if win["state"] in _BUSY_STATES:
            controls = [self._btn("⬜️ Stop", "stop", "danger"),
                        self._btn("⚙️ Settings", "settings")]
        else:
            controls = [self._btn("Download", "download", "success"),
                        self._btn("⬜️ Stop", "stop", "danger"),
                        self._btn("⚙️ Settings", "settings")]
        rows = [controls, [self._btn("❌ Close", "close", "danger")]]
        return "\n".join(lines), rows

    def _confirm_window(self):
        text = "\n".join([
            self._header(),
            "<b>Download confirmation</b>",
            f"The file size is about <b>"
            f"{self._display_size(self.win['size_bytes'])}</b>.",
            "Videos can be very large and may fill up your disk.",
            "Do you want to download it?",
        ])
        rows = [[self._btn("Yes, download", "confirm", "success"),
                 self._btn("Cancel", "cancel", "danger")]]
        return text, rows

    def _fragments_window(self):
        text = "\n".join([
            self._header(),
            "<b>Download stopped</b>",
            "Delete the downloaded fragments of the video?",
        ])
        rows = [[self._btn("Yes, delete", "delete", "danger"),
                 self._btn("No, keep", "keep")]]
        return text, rows

    def _settings_window(self):
        history_on = self._flag("save_history", True)
        keep = self._flag("keep_on_disk", False)
        folder = html.escape(self._cfg("download_folder", "/tmp") or "/tmp")
        text = "\n".join([
            self._header(),
            f"{EMOJI['settings']} <b>Settings</b>",
            f"🕓 History: <b>{'Show' if history_on else 'Hide'}</b>",
            f"📁 The path of saved videos: <code>{folder}</code>",
            f"<i>Change folder: <code>{self._p()}fcfg dcdl</code> "
            f"(download_folder)</i>",
            f"⚙️ Keep on disk: <b>"
            f"{self._ui('yes_value' if keep else 'no_value')}</b>",
            "",
            "<b>Social</b>",
            ('<a href="https://www.tiktok.com/@dinger_jc">TikTok</a> | '
             '<a href="https://t.me/Jitus_Circus">Telegram</a> | '
             '<a href="https://github.com/Dinger-JC/Deubaso-Composifity">'
             'GitHub</a>'),
        ])
        rows = [
            [self._btn(f"History: {'Show' if history_on else 'Hide'}",
                       "toggle_history"),
             self._btn(f"Keep on disk: "
                       f"{self._ui('yes_value' if keep else 'no_value')}",
                       "toggle_keep")],
            [self._btn("ℹ️ Info", "info"),
             self._btn("🕓 History", "history"),
             self._btn("🗑 Clear", "clear", "danger")],
            [self._btn("⬅️ Back", "main", "link"),
             self._btn("❌ Close", "close", "danger")],
        ]
        return text, rows

    def _info_window(self):
        text = "\n".join([
            self._header(),
            "<b>Info</b>",
            "Deubaso Composifity is Copyright © 2026 by Dinger_JC, "
            "All rights reserved",
            "",
            "This is a modern app for downloading videos from 18+ "
            "websites. It downloads videos and previews in the best "
            "quality.",
            "",
            "You have the right to use and make unlimited copies of this "
            "application. The author does not provide or imply any "
            "guarantees. The author is not responsible for data loss, "
            "damages, loss of profits, or any other type of loss "
            "resulting from the use or inability to use this application.",
            "",
            "Any suggestions, requests, or comments are welcome!",
        ])
        rows = [[self._btn("⬅️ Back", "settings", "link"),
                 self._btn("❌ Close", "close", "danger")]]
        return text, rows

    def _history_window(self):
        groups: Dict[str, Dict[str, Dict[str, list]]] = {}
        for entry in reversed(self._history):
            try:
                moment = time.localtime(entry["timestamp"])
            except Exception:
                continue
            year = time.strftime("%Y", moment)
            month = time.strftime("%B", moment)
            day = time.strftime("%Y.%m.%d", moment)
            clock = time.strftime("%H:%M:%S", moment)
            groups.setdefault(year, {}).setdefault(month, {}) \
                .setdefault(day, []).append((clock, entry.get("link", "")))
        lines = [self._header(), f"{EMOJI['clock']} <b>History</b>"]
        if not groups:
            lines.append(self._ui("history_empty"))
        for year, months in groups.items():
            month_blocks = []
            for month, days in months.items():
                day_blocks = []
                for day, entries in days.items():
                    rows = "\n".join(
                        f"🕓 {clock} — "
                        f"<a href=\"{html.escape(str(link), quote=True)}\">"
                        f"Link</a>"
                        for clock, link in entries)
                    day_blocks.append(
                        f"<details><summary>📌 <b>{day}</b></summary>\n"
                        f"{rows}</details>")
                month_blocks.append(
                    f"<details><summary>🗓 <b>{month}</b></summary>\n"
                    + "\n".join(day_blocks) + "</details>")
            lines.append(
                f"<details><summary>🌎 <b>{year}</b></summary>\n"
                + "\n".join(month_blocks) + "</details>")
        rows = [[self._btn("⬅️ Back", "settings", "link"),
                 self._btn("❌ Close", "close", "danger")]]
        return "\n".join(lines), rows

    async def _show(self, view: str, call=None) -> None:
        self.win["view"] = view
        text, rows = self._render(view)
        if call is not None:
            await self._edit_call(call, text, rows)
            return
        form_msg = self.win.get("form_msg")
        if form_msg is not None:
            rich_html = self._rich_html(text, rows)
            try:
                edit_rich = getattr(form_msg, "edit_rich", None)
                if edit_rich is not None:
                    await edit_rich(html=rich_html)
                    return
            except Exception as e:
                if "MessageNotModified" in type(e).__name__:
                    return
            try:
                from core.lib.types.inline_message import InlineMessage
                await InlineMessage.from_event(
                    form_msg, kernel=self.kernel).edit_rich(html=rich_html)
                return
            except Exception as e:
                if "MessageNotModified" in type(e).__name__:
                    return
                logger.warning("%s: panel edit failed: %s", self.name, e)
        chat_id = self.win.get("chat_id")
        if chat_id:
            try:
                rich_form = getattr(self.subinline, "rich_form", None)
                if rich_form is not None:
                    success, form_msg = await rich_form(
                        chat_id, self._rich_html(text, rows), ttl=86400)
                    if success:
                        self.win["form_msg"] = form_msg
            except Exception as e:
                logger.warning("%s: panel resend failed: %s", self.name, e)

    async def _refresh_main(self) -> None:
        if self.win["view"] == "main":
            await self._show("main")

    async def _fail(self, error: Exception) -> None:
        logger.exception(self._ui("log_failed"), exc_info=error)
        self._delete_files(self.win["partial_path"])
        self.win.update(state="error", speed=None)
        self._set_status("state_error", error=error)
        await self._refresh_main()

    # ---------- команда ----------
    @command("dcdl", doc_ru="[ссылка] — открыть панель загрузки видео",
             doc_en="[link] — open the video download panel")
    async def dcdl_cmd(self, event) -> None:
        message = self._msg(event)
        self._cancel_dl()
        self.win = self._new_win()
        self.win["chat_id"] = getattr(event, "chat_id", None) or getattr(
            message, "chat_id", None)
        self._set_status("state_idle")
        link = self._find_link(self._args_raw(event))
        if not link:
            try:
                reply = await message.get_reply_message()
                if reply is not None:
                    link = self._find_link(
                        getattr(reply, "raw_text", "") or "")
            except Exception:
                pass
        text, rows = self._render("main")
        await self._send_form(event, text, rows)
        if link:
            self._apply_link(link)
            await self._begin_load()

    # ---------- кнопки ----------
    async def _cb_action(self, call, action: str) -> None:
        if self._owner_id and self._caller_id(call) != self._owner_id:
            await self._answer_call(call, self._ui("only_owner"),
                                    alert=True)
            return
        handler = getattr(self, f"_act_{action}", None)
        if handler is None:
            await self._answer_call(call)
            return
        toast = await handler(call)
        await self._answer_call(call, toast or "")

    async def _act_close(self, call):
        self._cancel_dl()
        await self._edit_call(
            call, f"{EMOJI['error']} <b>{self._ui('closed')}</b>")
        self.win = self._new_win()
        return None

    async def _act_main(self, call):
        await self._show("main", call)

    async def _act_settings(self, call):
        await self._show("settings", call)

    async def _act_info(self, call):
        await self._show("info", call)

    async def _act_history(self, call):
        await self._show("history", call)

    async def _act_clear(self, call):
        self._history = []
        await self._db_set_json("history", [])
        await self._show("settings", call)
        return self._ui("toast_history_cleared")

    async def _act_toggle_keep(self, call):
        await self._set_config(
            "keep_on_disk",
            "false" if self._flag("keep_on_disk", False) else "true")
        await self._show("settings", call)

    async def _act_toggle_history(self, call):
        await self._set_config(
            "save_history",
            "false" if self._flag("save_history", True) else "true")
        await self._show("settings", call)

    async def _begin_load(self) -> None:
        self.win["state"] = "checking"
        self._set_status("state_checking")
        await self._show("main")
        self.win["task"] = asyncio.ensure_future(self._load_media())

    async def _act_download(self, call):
        win = self.win
        if not win["link"]:
            return self._ui("toast_no_link")
        if win["state"] in _BUSY_STATES:
            return self._ui("toast_busy")
        if not win["video_url"]:
            await self._begin_load()
            return None
        win["state"] = "confirm"
        await self._show("confirm", call)
        return None

    async def _act_cancel(self, call):
        self.win["state"] = "ready"
        await self._show("main", call)

    async def _act_confirm(self, call):
        win = self.win
        if win["state"] != "confirm":
            return None
        win.update(state="downloading", downloaded=0, speed=None,
                   max_speed=None)
        self._set_status("state_downloading")
        await self._show("main", call)
        win["task"] = asyncio.ensure_future(self._run_download())
        return None

    async def _act_stop(self, call):
        win = self.win
        state = win["state"]
        if state not in ("checking", "downloading"):
            return self._ui("toast_nothing_to_stop")
        self._cancel_dl()
        if state == "downloading":
            win["state"] = "stopped"
            await self._show("fragments", call)
            return None
        win["state"] = "idle"
        self._set_status("state_aborted")
        await self._show("main", call)
        return None

    async def _act_delete(self, call):
        self._delete_files(self.win["partial_path"])
        self.win.update(state="ready", speed=None, max_speed=None)
        self._set_status("state_aborted")
        await self._show("main", call)

    async def _act_keep(self, call):
        self.win.update(state="ready", speed=None, max_speed=None)
        self._set_status("state_aborted")
        await self._show("main", call)

    # ---------- извлечение видео ----------
    def _find_video(self, site: str, soup, page_source: str):
        if site == "strip2":
            sources = [node.get("href") for node in
                       soup.select('a[href*="vps402.strip2.co.mp4"]')]
            sources = [s for s in sources if s]
            if not sources:
                return None
            return next(
                (item for item in sources
                 if f"/x{len(sources) - 1}/" in item), sources[-1])
        if site == "analmedia":
            node = soup.select_one("video source")
            return node.get("src") if node else None
        if site == "rule34video":
            sources = soup.select("a.tag_item")
            return next(
                (node.get("href") for tag in _QUALITY_TAGS
                 for node in sources
                 if tag in "".join(node.strings).lower()),
                None)
        if site == "xgroovy":
            sources = soup.select("source")
            return next(
                (node.get("src") for tag in _QUALITY_TAGS
                 for node in sources if node.get("title") == tag),
                None)
        found = re.findall(self.patterns["pornobomba_video"], page_source)
        return found[0] if found else None

    def _find_preview(self, site: str, page_source: str) -> str:
        pattern = _SITES[site]["preview"]
        for tag in _QUALITY_TAGS:
            match = re.search(
                pattern.replace("{tag}", re.escape(tag)), page_source)
            if match:
                return re.sub(self.patterns["best_preview"], r"\1",
                              match.group(0))
        return self.placeholder_preview

    async def _probe_size(self, http, video_url: str, headers) -> int:
        response = await http.get(video_url, headers=headers, stream=True,
                                  timeout=self.request_timeout)
        try:
            response.raise_for_status()
            return int(response.headers.get("Content-Length", 0))
        finally:
            await response.aclose()

    async def _probe_info(self, video_url: str, headers) -> Dict[str, str]:
        ffprobe = shutil.which("ffprobe")
        if ffprobe is None:
            return {}
        try:
            process = await asyncio.create_subprocess_exec(
                ffprobe, "-v", "error",
                "-headers", "".join(
                    f"{key}: {value}\r\n" for key, value in headers.items()),
                "-show_streams", "-of", "json", video_url,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL)
            output, _ = await asyncio.wait_for(
                process.communicate(), self.probe_timeout)
            streams = json.loads(output)["streams"]
            video = next(s for s in streams if s["codec_type"] == "video")
            return {
                "quality": f"{video['width']}x{video['height']}",
                "fps": str(math.ceil(
                    float(Fraction(video["avg_frame_rate"])))),
                "duration": str(timedelta(
                    seconds=float(video["duration"]))).split(".")[0],
            }
        except Exception:
            logger.warning(self._ui("log_probe_failed"), exc_info=True)
            return {}

    def _write_history(self, link: str) -> None:
        entry = {"timestamp": int(time.time()), "link": link}
        self._history = (self._history + [entry])[-self.history_limit:]
        asyncio.ensure_future(self._db_set_json("history", self._history))

    async def _load_media(self) -> None:
        win = self.win
        try:
            try:
                from bs4 import BeautifulSoup
                from curl_cffi.requests import AsyncSession
            except Exception:
                raise RuntimeError(self._ui("error_deps"))
            link = win["link"]
            if self._flag("save_history", True):
                self._write_history(link)
            site = self._detect_site(link)
            if site is None:
                raise ValueError(
                    self._ui("error_unsupported", sites=_SITE_NAMES))
            headers = self._generate_headers(urlparse(link).netloc)
            self._set_status("state_connection")
            await self._refresh_main()
            async with AsyncSession(impersonate=self.impersonation) as http:
                page = await http.get(link, timeout=self.request_timeout)
                page.raise_for_status()
                page_source = page.content.decode("utf-8", errors="ignore")
                soup = BeautifulSoup(page_source, "html.parser")
                video_url = self._find_video(site, soup, page_source)
                if video_url is None:
                    raise ValueError(self._ui("error_extract"))
                title_node = soup.find("title")
                title = "".join(title_node.strings).strip() \
                    if title_node else _SITES[site]["name"]
                win.update(
                    title=re.sub(_SITES[site]["title"], "", title,
                                 flags=re.IGNORECASE).strip()
                    or _SITES[site]["name"],
                    video_url=video_url,
                    headers=headers,
                    preview_url=self._find_preview(site, page_source),
                )
                self._set_status("state_info")
                await self._refresh_main()
                win["size_bytes"] = await self._probe_size(
                    http, video_url, headers)
            win.update(await self._probe_info(video_url, headers))
            win["state"] = "ready"
            self._set_status("state_ready")
            await self._refresh_main()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            await self._fail(error)

    async def _run_download(self) -> None:
        win = self.win
        try:
            try:
                from curl_cffi.requests import AsyncSession
            except Exception:
                raise RuntimeError(self._ui("error_deps"))
            folder = self._cfg("download_folder", "/tmp") or "/tmp"
            os.makedirs(folder, exist_ok=True)
            file_name = re.sub(self.patterns["filename"], " ",
                               win["title"]).strip() or "video"
            win["final_path"] = os.path.join(folder, f"{file_name}.mp4")
            win["partial_path"] = f"{win['final_path']}.part"
            window_started = time.monotonic()
            window_bytes = 0
            async with AsyncSession(impersonate=self.impersonation) as http:
                response = await http.get(
                    win["video_url"], headers=win["headers"], stream=True,
                    timeout=self.request_timeout)
                try:
                    response.raise_for_status()
                    with open(win["partial_path"], "wb") as file:
                        async for chunk in response.aiter_content(
                                chunk_size=self.chunk_size):
                            file.write(chunk)
                            win["downloaded"] += len(chunk)
                            window_bytes += len(chunk)
                            elapsed = time.monotonic() - window_started
                            if elapsed < self.update_interval:
                                continue
                            speed = window_bytes / elapsed / self.megabyte
                            win.update(
                                speed=speed,
                                max_speed=max(win["max_speed"] or 0, speed))
                            self._set_status("state_downloading")
                            await self._refresh_main()
                            window_started = time.monotonic()
                            window_bytes = 0
                finally:
                    await response.aclose()
            os.replace(win["partial_path"], win["final_path"])
            win.update(state="uploading", speed=None)
            self._set_status("state_sending")
            await self._refresh_main()
            await self.client.send_file(
                win["chat_id"], win["final_path"],
                supports_streaming=True)
            if self._flag("keep_on_disk", False):
                self._set_status("state_saved", path=win["final_path"])
            else:
                self._delete_files(win["final_path"])
                self._set_status("state_sent")
            win["state"] = "ready"
            await self._refresh_main()
        except asyncio.CancelledError:
            # Стоп кнопкой: фрагменты не трогаем, вид уже fragments.
            raise
        except Exception as error:
            await self._fail(error)
