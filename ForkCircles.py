# requires: python-ffmpeg
# meta developer: @SunnexGB && ported to mcub by @rootslop
# meta pic: https://r2.fakecrime.bio/uploads/ef6d3ed1-6378-4bc4-aaad-d2bdeeaa4bbd.jpg
# meta banner: https://r2.fakecrime.bio/uploads/ef6d3ed1-6378-4bc4-aaad-d2bdeeaa4bbd.jpg

# Note
# This is a fork module from @KeyZenD.
# Here is a link to the original module: https://github.com/KeyZenD/modules/blob/master/Circles.py

# name: ForkCircles
# author: @SunnexGB && ported to mcub by @rootslop
# version: 1.0.2
# description: Округляет фото/стикеры и видео/gif ответом на сообщение (нативный порт под MCUB)
"""
ForkCircles — нативный MCUB-fork порт модуля @SunnexGB (форк Circles
от @KeyZenD).

Ответом на фото/стикер делает круглую webp-картинку, ответом на
видео — круглое видео-сообщение (video note), gif — обрезанное
квадратное видео. Для видео нужны ffmpeg и ffprobe в системе,
для картинок — Pillow; импорты ленивые, без них модуль грузится и
честно говорит, чего не хватает.

Команды (префикс свой, динамический):
  round — ответом на изображение/стикер или видео/gif округлить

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



import io
import os
import shutil
import subprocess
import tempfile


class ForkCircles(_McubAdapter, ModuleBase):
    name = "ForkCircles"
    version = "1.0.1"
    author = "@SunnexGB && ported to mcub by @rootslop"
    description = {
        "ru": "Округляет всё: фото, стикеры, видео и gif ответом на сообщение",
        "en": "Rounds everything: photos, stickers, videos and gifs by reply",
    }

    config = ModuleConfig(
        ConfigValue(
            "circle_inset", "10",
            description="Отступ круглой маски от края картинки в пикселях",
            validator=String(),
        ),
    )

    _cmd_texts = {
        "ru": {"cmd_round": "<ответ на фото/стикер или видео/gif> — округлить"},
        "en": {"cmd_round": "<reply to image/sticker or video/gif> — round it"},
    }
    strings = _cmd_texts  # MCUB descriptions; UI reads _cmd_texts (self._cmd_texts is replaced by MCUB)

    _ui_texts = {
        "ru": {
            "processing_image": "<b>Обработка изображения</b>",
            "processing_video": "<b>Обработка видео</b>",
            "no_reply": "<b>Ответьте на изображение/стикер или видео/gif!</b>",
            "download": "<b>Скачивание</b>",
            "ffprobe_failed": "<b>Ошибка: ffmpeg установлен?</b>",
            "ffmpeg_failed": "<b>ffmpeg ошибка:</b> {error}",
            "no_pillow": "<b>Нет библиотеки Pillow, картинки округлять нечем.</b>",
        },
        "en": {
            "processing_image": "<b>Processing image</b>",
            "processing_video": "<b>Processing video</b>",
            "no_reply": "<b>Reply to image/sticker or video/gif!</b>",
            "download": "<b>Downloading</b>",
            "ffprobe_failed": "<b>Error: is ffmpeg installed?</b>",
            "ffmpeg_failed": "<b>ffmpeg error:</b> {error}",
            "no_pillow": "<b>Pillow library is missing, cannot round images.</b>",
        },
    }

    @staticmethod
    def _check_media(reply):
        """(данные, 'img'|'vid') или None, как check_media оригинала."""
        if not reply or not getattr(reply, "media", None):
            return None
        if getattr(reply, "photo", None):
            return reply.photo, "img"
        document = getattr(reply, "document", None)
        if not document:
            return None
        mime = str(getattr(document, "mime_type", "") or "")
        if mime == "application/x-tgsticker":
            return None
        for attr in getattr(document, "attributes", []) or []:
            if getattr(attr, "file_name", "") == "AnimatedSticker.tgs":
                return None
        if getattr(reply, "audio", None) or getattr(reply, "voice", None):
            return None
        if getattr(reply, "gif", None) or getattr(reply, "video", None) \
                or mime.startswith("video/"):
            return document, "vid"
        return document, "img"

    def _round_image_bytes(self, raw: bytes) -> bytes:
        from PIL import Image, ImageDraw, ImageFilter, ImageOps
        im = Image.open(io.BytesIO(raw)).convert("RGBA")
        w, h = im.size
        m = min(w, h)
        img = im.crop(((w - m) // 2, (h - m) // 2,
                       (w + m) // 2, (h + m) // 2))
        w, h = img.size
        inset = self._cfg_int("circle_inset", 10, lo=0, hi=max(0, w // 2 - 1))
        mask = Image.new("L", (w, h), 0)
        draw = ImageDraw.Draw(mask)
        draw.ellipse((inset, inset, w - inset, h - inset), fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(2))
        img = ImageOps.fit(img, (w, h))
        img.putalpha(mask)
        out = io.BytesIO()
        img.save(out, format="WEBP")
        return out.getvalue()

    @staticmethod
    def _run(cmd: list):
        return subprocess.run(cmd, capture_output=True, text=True)

    async def _round_video(self, message, reply, data) -> bool:
        """True — готово, False — уже ответили ошибкой."""
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            await self._answer(
                message, f"{EMOJI['error']} {self._s('ffprobe_failed')}")
            return False
        tmpdir = tempfile.mkdtemp(prefix="forkcircles-")
        src = os.path.join(tmpdir, "video.mp4")
        dst = os.path.join(tmpdir, "result.mp4")
        try:
            await self.client.download_file(data, src)
            probe = await asyncio.to_thread(self._run, [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height", "-of", "json", src,
            ])
            if probe.returncode != 0:
                await self._answer(
                    message, f"{EMOJI['error']} {self._s('ffprobe_failed')}")
                return False
            info = json.loads(probe.stdout or "{}")
            streams = info.get("streams", [])
            if not streams:
                await self._answer(
                    message, f"{EMOJI['error']} {self._s('ffprobe_failed')}")
                return False
            w = int(streams[0].get("width", 0))
            h = int(streams[0].get("height", 0))
            m = min(w, h)
            x, y = (w - m) // 2, (h - m) // 2
            is_gif = bool(getattr(reply, "gif", False))
            cmd = ["ffmpeg", "-y", "-i", src,
                   "-vf", f"crop={m}:{m}:{x}:{y}",
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                   "-pix_fmt", "yuv420p"]
            if is_gif:
                cmd += ["-an"]
            else:
                cmd += ["-c:a", "aac", "-strict", "-2"]
            cmd.append(dst)
            proc = await asyncio.to_thread(self._run, cmd)
            if proc.returncode != 0:
                lines = [line for line in (proc.stderr or "").splitlines()
                         if line.strip()
                         and not line.lower().startswith(
                             ("ffmpeg version", "built with", "configuration:"))]
                safe = "\n".join(lines[-6:]) if lines else (proc.stderr or "")[:300]
                await self._answer(
                    message,
                    f"{EMOJI['error']} "
                    + self._s("ffmpeg_failed").format(
                        error=html.escape(safe)))
                return False
            await self.client.send_file(
                message.chat_id, dst, video_note=not is_gif, reply_to=reply)
            return True
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    @command("round", doc_ru="<ответ на фото/стикер или видео/gif> — округлить",
             doc_en="<reply to image/sticker or video/gif> — round it")
    async def cmd_round(self, event):
        """<Reply to image/sticker or video/gif>"""
        message = self._msg(event)
        reply = None
        try:
            reply = await message.get_reply_message()
        except Exception:
            reply = None
        checked = self._check_media(reply)
        if checked is None:
            return await self._answer(
                message, f"{EMOJI['warning']} {self._s('no_reply')}")
        data, kind = checked
        if kind == "img":
            try:
                import PIL  # noqa: F401
            except Exception:
                return await self._answer(
                    message, f"{EMOJI['error']} {self._s('no_pillow')}")
            await self._answer(
                message, f"{EMOJI['clock']} {self._s('processing_image')}")
            raw = await self.client.download_media(reply, bytes)
            if not raw:
                return await self._answer(
                    message, f"{EMOJI['warning']} {self._s('no_reply')}")
            try:
                rounded = await asyncio.to_thread(
                    self._round_image_bytes, bytes(raw))
            except Exception:
                logger.exception("ForkCircles: image rounding failed")
                return await self._answer(
                    message, f"{EMOJI['warning']} {self._s('no_reply')}")
            out = io.BytesIO(rounded)
            out.name = "img.webp"
            await self.client.send_file(message.chat_id, out, reply_to=reply)
        else:
            await self._answer(
                message, f"{EMOJI['clock']} {self._s('processing_video')}")
            if not await self._round_video(message, reply, data):
                return
        try:
            await message.delete()
        except Exception:
            pass
