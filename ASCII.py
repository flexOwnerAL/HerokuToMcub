# requires: Pillow numpy
# meta developer: @H_SunMods && ported to mcub by @rootslop
# meta banner: https://i.pinimg.com/control1/1200x/24/8d/40/248d40b6afa5bd3c3764556b50635691.jpg

# name: ASCII
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Конвертирует картинку в braille ASCII (нативный порт под MCUB)
"""
ASCII — нативный MCUB-fork порт модуля @H_SunMods.

Картинка -> braille ASCII-арт. Логика конвертации — из библиотеки
оригинала (Assets/ASCII/ascii-lib.py, @SunnexGB), встроена в модуль:
внешняя либа по URL больше не тянется. Pillow/numpy импортируются
лениво, без них модуль грузится и честно говорит об ошибке.

Команды (префикс свой, динамический):
  dot [-f] — отрисовать ASCII-ART ответом на картинку
             (-f или длинный результат — файлом ascii.txt)

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import io
import logging
from typing import Any, List

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import Choice, ConfigValue, ModuleConfig, String

logger = logging.getLogger(__name__)


def _ce(emoji_id: str, char: str) -> str:
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


# Премиум-эмодзи Material Expressive, реальные ID (href-форма).
_CHECK = _ce("5118861066981344121", "✅")
_ERROR = _ce("5352826511328061481", "✖️")
_WARNING = _ce("5348171325124943057", "🔺")
_FOLDER = _ce("5352954217885639975", "💭")
_CLOCK = _ce("5418384076090420168", "⏳")


# ----- braille-конвертация (адаптация ascii-lib.py оригинала) -----
_BRAILLE_BASE = 0x2800
_INVERT_MAP = {chr(_BRAILLE_BASE + c): chr(_BRAILLE_BASE + (c ^ 0xFF))
               for c in range(256)}


def _lib_resize(img):
    from PIL import Image
    if img.width > 768:
        img = img.resize((768, int(img.height * 768 / img.width)),
                         Image.LANCZOS)
    w = img.width - img.width % 4
    h = img.height - img.height % 4
    if w != img.width or h != img.height:
        img = img.resize((max(w, 4), max(h, 4)), Image.LANCZOS)
    return img


def _lib_mode(img, threshold, contrast):
    import numpy as np
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps
    gray = img.convert("L")
    edges = ImageOps.invert(gray.filter(ImageFilter.FIND_EDGES))
    contrast_img = ImageEnhance.Contrast(img).enhance(contrast).convert("L")
    e = np.array(edges, dtype=np.float32) / 255.0
    c = np.array(contrast_img, dtype=np.float32) / 255.0
    blended = Image.fromarray((e * c * 255).astype(np.uint8), "L")
    t = int(threshold * 255)
    processed = blended.point(lambda p: 255 if p > t else 0, "L")
    return processed, t


def _lib_braille(img, threshold, width):
    import numpy as np
    from PIL import Image
    cw = width * 2
    o = -(-round(cw * img.height / img.width) // 4)
    ch = 4 * o
    px = np.array(img.resize((cw, ch), Image.LANCZOS).convert("L"))
    order = [(0, 0), (1, 0), (2, 0), (0, 1), (1, 1), (2, 1), (3, 0), (3, 1)]
    rows = []
    for rs in range(0, ch, 4):
        line = []
        for cs in range(0, cw, 2):
            grays = [
                int(px[rs + dy, cs + dx])
                if (rs + dy < ch and cs + dx < cw) else 255
                for dy, dx in order
            ]
            bits = list(reversed([1 if g < threshold else 0 for g in grays]))
            code = int("".join(str(b) for b in bits), 2)
            line.append(chr(_BRAILLE_BASE + code))
        rows.append("".join(line))
    return rows


def _lib_trim(lines: List[str]) -> List[str]:
    blank = "⠀"
    while lines and all(c == blank for c in lines[0]):
        lines = lines[1:]
    while lines and all(c == blank for c in lines[-1]):
        lines = lines[:-1]
    if not lines:
        return lines
    left = min(next((i for i, c in enumerate(r) if c != blank), len(r))
               for r in lines)
    right = min(next((i for i, c in enumerate(reversed(r)) if c != blank),
                     len(r)) for r in lines)
    return [r[left:len(r) - right if right else len(r)] for r in lines]


def _lib_invert(lines: List[str]) -> List[str]:
    return ["".join(_INVERT_MAP.get(c, c) for c in line) for line in lines]


def _lib_fit(img, threshold, chars, width):
    lo, hi = 5, 200
    best = ""
    for _ in range(14):
        mid = (lo + hi) // 2
        lines = _lib_trim(_lib_braille(img, threshold, mid))
        art = "\n".join(lines)
        if len(art) <= chars:
            best = art
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _convert(data: bytes, width=50, threshold=0.65, contrast_boost=2.0,
             invert=False, target_chars=0) -> str:
    from PIL import Image
    buf = io.BytesIO(data)
    img = Image.open(buf)
    img.load()
    buf.close()
    img = img.convert("RGB")
    img = _lib_resize(img)
    processed, t = _lib_mode(img, threshold, contrast_boost)
    if target_chars > 0:
        art = _lib_fit(processed, t, target_chars, width)
    else:
        art = "\n".join(_lib_trim(_lib_braille(processed, t, width)))
    if invert and art:
        art = "\n".join(_lib_invert(art.split("\n")))
    return art


class ASCII(ModuleBase):
    name = "ASCII"
    version = "1.0.1"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Конвертирует картинку в braille ASCII",
        "en": "Convert images to braille ASCII",
    }

    config = ModuleConfig(
        ConfigValue(
            "width", "50",
            description="Базовая ширина сетки арта: чем выше, тем шире и детальнее",
            validator=String(),
        ),
        ConfigValue(
            "threshold", "0.65",
            description="Граница, при которой пиксель считается точкой (чёрный — точка, белый — пустота)",
            validator=String(),
        ),
        ConfigValue(
            "contrast", "2.0",
            description="Контраст фото",
            validator=String(),
        ),
        ConfigValue(
            "chars", "464",
            description="Кол-во символов в сообщении (целевой размер арта, 0 = без подгонки)",
            validator=String(),
        ),
        ConfigValue(
            "invert", "false",
            description="Инвертировать арт из точек, true/false",
            validator=Choice(choices=["true", "false"]),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_dot": "[-f] — отрисовать ASCII-ART ответом на картинку (-f — файлом)",
            "no_lib": _ERROR + " | <b>Библиотека не была загружена (нужны Pillow и numpy)</b>",
            "no_image": _WARNING + " | <b>Ответьте на картинку</b>",
            "processing": _CLOCK + " | <b>Обработка...</b>",
            "empty": _FOLDER + " | <b>Пустой результат</b>",
            "result": "<pre>{art}</pre>",
            "ascii_err": "Ошибка создания арта",
        },
        "en": {
            "cmd_dot": "[-f] — draw ASCII-ART in reply to an image (-f sends as file)",
            "no_lib": _ERROR + " | <b>Library not loaded (Pillow and numpy required)</b>",
            "no_image": _WARNING + " | <b>Reply to image</b>",
            "processing": _CLOCK + " | <b>Processing...</b>",
            "empty": _FOLDER + " | <b>Empty result</b>",
            "result": "<pre>{art}</pre>",
            "ascii_err": "Create ascii art error",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()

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

    def _cfg_flag(self, key: str, default: bool = False) -> bool:
        value = self._cfg(key, "true" if default else "false")
        return value.strip().lower() in ("true", "1", "yes", "on", "да")

    def _cfg_int(self, key: str, default: int) -> int:
        try:
            return int(float(self._cfg(key, str(default)).replace(",", ".")))
        except (TypeError, ValueError):
            return default

    def _cfg_float(self, key: str, default: float) -> float:
        try:
            return float(self._cfg(key, str(default)).replace(",", "."))
        except (TypeError, ValueError):
            return default

    def _store_config_schema(self) -> None:
        try:
            self.kernel.store_module_config_schema(self.name, self.config)
        except Exception:
            pass

    # ---------- command ----------
    @command("dot",
             doc_ru="[-f] — отрисовать ASCII-ART ответом на картинку (-f — файлом)",
             doc_en="[-f] — draw ASCII-ART in reply to an image (-f sends as file)")
    async def cmd_dot(self, event) -> None:
        try:
            import numpy  # noqa: F401
            from PIL import Image  # noqa: F401
        except Exception:
            await self._answer(event, self._s("no_lib"))
            return
        message = self._msg(event)
        args = self._args_raw(event)
        force_file = "-f" in args.lower()
        reply = None
        if getattr(message, "is_reply", False):
            reply = await message.get_reply_message()
        target = reply or message
        is_image = bool(getattr(target, "photo", None)) or (
            getattr(target, "document", None)
            and str(getattr(target.document, "mime_type", "")).startswith("image/"))
        if not target or not is_image:
            await self._answer(event, self._s("no_image"))
            return
        await self._answer(event, self._s("processing"))
        try:
            image_bytes = await target.download_media(bytes)
            loop = asyncio.get_running_loop()
            art = await loop.run_in_executor(
                None,
                lambda: _convert(
                    image_bytes,
                    width=max(5, self._cfg_int("width", 50)),
                    threshold=self._cfg_float("threshold", 0.65),
                    contrast_boost=self._cfg_float("contrast", 2.0),
                    invert=self._cfg_flag("invert", False),
                    target_chars=max(0, self._cfg_int("chars", 464)),
                ),
            )
        except Exception as e:
            logger.exception(self._s("ascii_err"))
            await self._answer(event, f"<pre>{html.escape(str(e))}</pre>")
            return
        if not art or not art.strip():
            await self._answer(event, self._s("empty"))
            return
        formatted_art = self._s("result").format(art=html.escape(art))
        if force_file or len(formatted_art) > 4096:
            file = io.BytesIO(art.encode("utf-8"))
            file.name = "ascii.txt"
            chat_id = getattr(event, "chat_id", None) or message.chat_id
            await self.client.send_file(chat_id, file)
            try:
                await message.delete()
            except Exception:
                pass
        else:
            await self._answer(event, formatted_art)
