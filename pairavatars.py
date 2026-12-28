# requires: https://files.pythonhosted.org/packages/8c/21/c2bcdd5906101a30244eaffc1b6e6ce71a31bd0742a01eb89e660ebfac2d/pillow-12.2.0.tar.gz
# meta banner: https://i.ibb.co/yFVJ6L5D/pairavs.webp
# meta developer: @SunnexGB && ported to mcub by @rootslop

# name: PairAvatars
# author: @SunnexGB && ported to mcub by @rootslop
# version: 1.0.2
# description: Создаёт парные авы (нативный порт под MCUB)
"""
PairAvatars — нативный MCUB-fork порт модуля @SunnexGB.

Режет фото пополам по вертикали и присылает левую и правую
половинки парными аватарками (альбомом, ответом на фото).
Pillow импортируется лениво.

Команды (префикс свой, динамический):
  pairavs — создать парные аватарки (только ответом на фото)

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import io
import logging
from typing import Any

from core.lib.loader.module_base import ModuleBase, command

logger = logging.getLogger(__name__)


def _ce(emoji_id: str, char: str) -> str:
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


# Премиум-эмодзи Material Expressive, реальные ID (href-форма).
_ERROR = _ce("5352826511328061481", "✖️")
_WARNING = _ce("5348171325124943057", "🔺")
_SPARKLE = _ce("5352775628850505976", "💫")


def _split_pair(data: bytes):
    from PIL import Image
    img = Image.open(io.BytesIO(data))
    img.load()
    img = img.convert("RGB")
    w, h = img.size
    center = w // 2
    left_part = img.crop((0, 0, center, h))
    right_part = img.crop((center, 0, w, h))
    out_left, out_right = io.BytesIO(), io.BytesIO()
    left_part.save(out_left, "JPEG", quality=100)
    right_part.save(out_right, "JPEG", quality=100)
    out_left.name, out_right.name = "left.jpg", "right.jpg"
    out_left.seek(0)
    out_right.seek(0)
    return out_left, out_right


class pairavatars(ModuleBase):
    name = "PairAvatars"
    version = "1.0.1"
    author = "@SunnexGB && ported to mcub by @rootslop"
    description = {
        "ru": "Создаёт парные авы",
        "en": "Create pair avatars",
    }

    _ui_texts = {
        "ru": {
            "cmd_pairavs": "Создать парные аватарки (только ответом на фото)",
            "no_reply": _WARNING + " | <b>Ответь на фото!</b>",
            "processing": _SPARKLE + " | <b>Обработка...</b>",
            "error": _ERROR + " | <b>Еррорь</b>",
            "no_lib": _ERROR + " | <b>Библиотека Pillow не установлена</b>",
        },
        "en": {
            "cmd_pairavs": "Create pair avatars (reply to photo only)",
            "no_reply": _WARNING + " | <b>Reply to photo!</b>",
            "processing": _SPARKLE + " | <b>Processing...</b>",
            "error": _ERROR + " | <b>Error</b>",
            "no_lib": _ERROR + " | <b>Pillow library is not installed</b>",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)

    async def on_load(self) -> None:
        await super().on_load()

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

    # ---------- command ----------
    @command("pairavs",
             doc_ru="Создать парные аватарки (только ответом на фото)",
             doc_en="Create pair avatars (reply to photo only)")
    async def cmd_pairavs(self, event) -> None:
        try:
            from PIL import Image  # noqa: F401
        except Exception:
            await self._answer(event, self._s("no_lib"))
            return
        message = self._msg(event)
        reply = None
        if getattr(message, "is_reply", False):
            reply = await message.get_reply_message()
        photo = None
        if reply is not None:
            if getattr(reply, "photo", None):
                photo = reply.photo
            elif getattr(reply, "document", None) and str(
                    getattr(reply.document, "mime_type", "")).startswith("image/"):
                photo = reply.document
        if photo is None:
            await self._answer(event, self._s("no_reply"))
            return
        await self._answer(event, self._s("processing"))
        try:
            data = await self.client.download_media(photo, bytes)
            loop = asyncio.get_running_loop()
            out_left, out_right = await loop.run_in_executor(
                None, _split_pair, data)
            chat_id = getattr(event, "chat_id", None) or message.chat_id
            await self.client.send_file(
                chat_id, [out_left, out_right], reply_to=reply.id)
            try:
                await message.delete()
            except Exception:
                pass
        except Exception:
            logger.exception("%s: pair avatars failed", self.name)
            await self._answer(event, self._s("error"))
