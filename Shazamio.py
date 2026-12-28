# meta pic: https://r2.fakecrime.bio/uploads/54b3c78d-38cb-4970-b925-18b7ec2b268d.jpg
# meta banner: https://r2.fakecrime.bio/uploads/54b3c78d-38cb-4970-b925-18b7ec2b268d.jpg
# requires: https://files.pythonhosted.org/packages/dd/4d/7ecffb341d646e016be76e36f5a42cb32f409c9ca21a57b68f067fad3fc7/python_ffmpeg-2.0.12.tar.gz ShazamAPI audioop-lts
# meta developer: @H_SunMods && ported to mcub by @rootslop

# name: Shazamio
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Модуль для распознавания музыки (нативный порт под MCUB)
"""
Shazamio — нативный MCUB-fork порт модуля @H_SunMods.

Распознавание музыки из видео/аудио/голосового сообщения через
ShazamAPI (ленивый импорт: без библиотеки модуль грузится и честно
говорит, чего не хватает). Последние 10 распознанных треков —
в db модуля, команда shazhistory (в оригинале история была только
в строках и не реализована).

Команды (префикс свой, динамический):
  shazam       — распознать музыку (ответом на видео/аудио)
  shazhistory  — последние 10 распознанных треков

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import time
from typing import Any, Dict, List, Optional

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import ConfigValue, ModuleConfig, String

logger = logging.getLogger(__name__)


def _ce(emoji_id: str, char: str) -> str:
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


# Премиум-эмодзи Material Expressive, реальные ID (href-форма).
_CHECK = _ce("5118861066981344121", "✅")
_ERROR = _ce("5352826511328061481", "✖️")
_WARNING = _ce("5348171325124943057", "🔺")
_SEARCH = _ce("5348549041728826116", "🎯")
_FILE = _ce("5352957447701047124", "📝")
_FOLDER = _ce("5352954217885639975", "💭")
_SPARKLE = _ce("5352775628850505976", "💫")
_LINK = _ce("5352830479877843657", "🌐")
_CLOCK = _ce("5418384076090420168", "⏳")


class Shazamio(ModuleBase):
    name = "Shazamio"
    version = "1.0.1"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Модуль для распознавания музыки",
        "en": "Music recognition module",
    }

    config = ModuleConfig(
        ConfigValue(
            "ffmpeg_path", "ffmpeg",
            description="Path to ffmpeg executable",
            validator=String(),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_shazam": "Распознать музыку (ответом на видео/аудио)",
            "cmd_shazhistory": "Последние 10 распознанных треков",
            "processing": _CLOCK + " <b>Обработка</b>",
            "shazaming": _SEARCH + " | <b>Шазамлю...</b>",
            "no_reply": _WARNING + " | <b>Ответьте на сообщение с видео или аудио.</b>",
            "no_video": _WARNING + " | <b>Ответ должен быть на видео или аудио</b>",
            "ffmpeg_error": _WARNING + " | <b>Неудачное чтение аудио. Убедитесь что <code>ffmpeg</code> установлен.</b>",
            "no_lib": _ERROR + " | <b>Библиотека ShazamAPI не установлена, распознавание недоступно.</b>",
            "not_found": _ERROR + " | <b>Простите, песня не была найдена.</b>",
            "result": _SPARKLE + " | <b>Песня найдена:</b>\n\n"
                      "<b>Исполнитель:</b> <code>{artist}</code>\n"
                      "<b>Название:</b> <code>{title}</code>",
            "result_url": _SPARKLE + " <b>Песня найдена:</b>\n\n"
                          "<b>Исполнитель:</b> <code>{artist}</code>\n"
                          "<b>Название:</b> <code>{title}</code>\n\n"
                          + _LINK + " <a href=\"{url}\">Слушайте на Shazam</a>",
            "shazam_history": _FILE + " | <b>Твои 10 последних распознаных треков</b>",
            "no_history": _FOLDER + " | <b>Ну и что ты тут хотел увидеть?</b>",
            "unknown_artist": "Неизвестный Исполнитель",
            "unknown_title": "Неизвестный трек",
        },
        "en": {
            "cmd_shazam": "Recognize music (reply to video/audio)",
            "cmd_shazhistory": "Last 10 recognised songs",
            "processing": _CLOCK + " <b>Processing</b>",
            "shazaming": _SEARCH + " | <b>Shazaming...</b>",
            "no_reply": _WARNING + " | <b>Reply to a video or audio message.</b>",
            "no_video": _WARNING + " | <b>Reply must be to a video or audio message.</b>",
            "ffmpeg_error": _WARNING + " | <b>Failed to read audio. Make sure ffmpeg is installed.</b>",
            "no_lib": _ERROR + " | <b>ShazamAPI library is not installed, recognition is unavailable.</b>",
            "not_found": _ERROR + " | <b>Sorry, could not recognize the song.</b>",
            "result": _SPARKLE + " | <b>Song recognized:</b>\n\n"
                      "<b>Artist:</b> <code>{artist}</code>\n"
                      "<b>Title:</b> <code>{title}</code>",
            "result_url": _SPARKLE + " <b>Song recognized:</b>\n\n"
                          "<b>Artist:</b> <code>{artist}</code>\n"
                          "<b>Title:</b> <code>{title}</code>\n\n"
                          + _LINK + " <a href=\"{url}\">Listen on Shazam</a>",
            "shazam_history": _FILE + " | <b>Your last 10 recognised songs</b>",
            "no_history": _FOLDER + " | <b>What do you want to see here?</b>",
            "unknown_artist": "Unknown Artist",
            "unknown_title": "Unknown Title",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._history: List[Dict[str, Any]] = []

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        data = await self._db_get_json("history", [])
        self._history = data if isinstance(data, list) else []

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

    # ---------- recognition ----------
    def recog_track(self, media_bytes: bytes) -> Optional[Dict[str, Any]]:
        from ShazamAPI import Shazam
        shazam = Shazam(media_bytes)
        recog = shazam.recognizeSong()
        try:
            result = next(recog)
        except StopIteration:
            return None
        return result[1].get("track")

    @command("shazam",
             doc_ru="Распознать музыку (ответом на видео/аудио)",
             doc_en="Recognize music (reply to video/audio)")
    async def cmd_shazam(self, event) -> None:
        message = self._msg(event)
        reply = None
        if getattr(message, "is_reply", False):
            reply = await message.get_reply_message()
        if not reply:
            await self._answer(event, self._s("no_reply"))
            return
        media = (getattr(reply, "video", None) or getattr(reply, "audio", None)
                 or getattr(reply, "voice", None)
                 or getattr(reply, "video_note", None))
        if not media:
            doc = getattr(reply, "document", None)
            mime = str(getattr(doc, "mime_type", "") or "")
            if not (mime.startswith("video/") or mime.startswith("audio/")):
                await self._answer(event, self._s("no_video"))
                return
        try:
            import ShazamAPI  # noqa: F401
        except Exception:
            await self._answer(event, self._s("no_lib"))
            return
        await self._answer(event, self._s("processing"))
        try:
            media_bytes = await reply.download_media(bytes)
        except Exception:
            media_bytes = None
        if not media_bytes:
            await self._answer(event, self._s("ffmpeg_error"))
            return
        await self._answer(event, self._s("shazaming"))
        loop = asyncio.get_running_loop()
        try:
            track = await loop.run_in_executor(
                None, self.recog_track, media_bytes)
        except Exception:
            logger.exception("%s: recognition failed", self.name)
            await self._answer(event, self._s("ffmpeg_error"))
            return
        if not track:
            await self._answer(event, self._s("not_found"))
            return
        artist = track.get("subtitle") or self._s("unknown_artist")
        title = track.get("title") or self._s("unknown_title")
        url = track.get("url")
        self._history.insert(0, {
            "artist": artist, "title": title, "url": url or "",
            "ts": int(time.time()),
        })
        self._history = self._history[:10]
        await self._db_set_json("history", self._history)
        if url:
            text = self._s("result_url").format(
                artist=html.escape(str(artist)),
                title=html.escape(str(title)),
                url=html.escape(str(url), quote=True))
        else:
            text = self._s("result").format(
                artist=html.escape(str(artist)),
                title=html.escape(str(title)))
        await self._answer(event, text)

    @command("shazhistory",
             doc_ru="Последние 10 распознанных треков",
             doc_en="Last 10 recognised songs")
    async def cmd_shazhistory(self, event) -> None:
        if not self._history:
            await self._answer(event, self._s("no_history"))
            return
        lines = [self._s("shazam_history"), ""]
        for i, item in enumerate(self._history[:10], 1):
            artist = html.escape(str(item.get("artist", "")))
            title = html.escape(str(item.get("title", "")))
            url = str(item.get("url", "") or "")
            line = f"{i}. <b>{artist}</b> — {title}"
            if url:
                line += (f' {_LINK} <a href="{html.escape(url, quote=True)}">'
                         f"Shazam</a>")
            lines.append(line)
        await self._answer(event, "\n".join(lines))
