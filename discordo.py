# requires: pillow cairosvg aiohttp
# meta banner: https://github.com/SunnexGB/Heroku-Modules/blob/main/Assets/Discordo/Discordo.png?raw=true
# meta pic: https://github.com/SunnexGB/Heroku-Modules/blob/main/Assets/Discordo/Discordo.png?raw=true
# meta developer: @H_SunMods && ported to mcub by @rootslop

# name: Discordo
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Показывает активность Discord (Lanyard) баннером с темами и кастомными цветами (нативный порт под MCUB)
"""
Discordo — нативный MCUB-fork порт модуля @H_SunMods.

Активность Discord через Lanyard API: баннер-картинка (аватар, статус,
активность, детали, длительность, иконка приложения), темы dark/light/
custom, кастомные цвета командой ctheme, свой шрифт по URL, свой формат
подписи. В оригинале баннер и кнопки конфига подгружались кодом по URL
(import_lib) — в порте баннер рисуется нативно PIL-ом, чужой код по сети
не исполняется, поэтому пользовательские баннеры-коды не поддерживаются.

Команды (префикс свой, динамический):
  dsguide                    — гайд по настройке
  dsnow                      — показать активность Discord
  ctheme [название] {json}   — кастомные цвета баннера (текстом,
                               ответом на сообщение или на .json файл)

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import io
import json
import logging
import re
import time
from typing import Any, Dict, Optional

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
_HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")

# Ключи цветов баннера (ctheme) и встроенные темы.
_COLOR_KEYS = ("background", "card", "text", "subtext", "accent",
               "status_online", "status_idle", "status_dnd",
               "status_offline")
_THEMES = {
    "dark": {
        "background": "#1e1f22", "card": "#2b2d31", "text": "#f2f3f5",
        "subtext": "#b5bac1", "accent": "#5865f2",
        "status_online": "#23a55a", "status_idle": "#f0b232",
        "status_dnd": "#f23f43", "status_offline": "#80848e",
    },
    "light": {
        "background": "#f2f3f5", "card": "#ffffff", "text": "#060607",
        "subtext": "#4e5058", "accent": "#5865f2",
        "status_online": "#23a55a", "status_idle": "#f0b232",
        "status_dnd": "#f23f43", "status_offline": "#80848e",
    },
}
_BANNER_TITLES = ["Discordo"]
_THEME_NAMES = ["dark", "light", "custom"]
_FONT_CACHE: Dict[str, Optional[bytes]] = {}
_IMAGE_CACHE: Dict[str, Optional[bytes]] = {}


def _hex_to_rgb(value: str):
    value = value.lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


class Discordo(ModuleBase):
    name = "Discordo"
    version = "1.0.1"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Показывает вашу активность в дискорде",
        "en": "Show your activity on discord",
    }

    config = ModuleConfig(
        ConfigValue(
            "user_id", "",
            description="Ваш discord userId",
            validator=String(),
        ),
        ConfigValue(
            "banners", "Discordo",
            description="Баннер, который отображается командой dsnow",
            validator=Choice(choices=_BANNER_TITLES),
        ),
        ConfigValue(
            "user_banners", "",
            description="URL пользовательских баннеров через запятую "
                        "(в MCUB-порте чужой код по сети не загружается, "
                        "значение только хранится)",
            validator=String(),
        ),
        ConfigValue(
            "theme", "dark",
            description="Тема баннера: dark, light или custom",
            validator=Choice(choices=_THEME_NAMES),
        ),
        ConfigValue(
            "font_url", "",
            description="URL своего шрифта (.ttf/.otf) для баннера",
            validator=String(),
        ),
        ConfigValue(
            "custom_message", "",
            description="Свой формат подписи: {name} - активность, "
                        "{details} - детали, {timestamp} - длительность",
            validator=String(),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_dsguide": "Гайд как начать пользоваться модулем",
            "cmd_dsnow": "Показать дискорд активность",
            "cmd_ctheme": "[название] {\"ключ\": \"значение\"} — цвета для баннера (текстом, ответом на сообщение или .json файл)",
        },
        "en": {
            "cmd_dsguide": "Usage guide for module",
            "cmd_dsnow": "Show discord activity",
            "cmd_ctheme": "[name] {\"key\": \"value\"} — custom colors for a banner (in the command, as a reply to a message or to a .json file)",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    _UI_RU = {
        "banner_not_loaded": "<b>Баннер не загружен.</b> Подробности в логах.",
        "guide": (
            "<b>Как начать пользоваться модулем?</b>\n\n"
            "<b>1. Получение Discord UserId</b>\n"
            "Переходим в Настройки =&gt; режим разработчика =&gt; включаем "
            "его. После чего нажимаем на наш профиль и копируем оттуда "
            "наш ID.\n\n"
            "После чего прописываем <code>{p}fcfg Discordo</code> и "
            "задаём <code>user_id</code> своим id.\n\n"
            "<b>2. Войти в Lanyard для отслеживания активности</b>\n"
            "{link} <a href=\"https://discord.gg/lanyard\">Войти!!!!</a>"
        ),
        "no_data": "<b>Не удалось получить данные от API или воспользуйтесь командой {p}dsguide</b>",
        "nothing": "<b>В данный момент активностий не наблюдается...</b>",
        "ctheme_usage": "<b>Использование: <code>{p}ctheme название {{\"ключ\": \"значение\"}}</code>\n\nЦвета можно передать текстом, ответом на сообщение или на .json файл.\nЕсли не указать названия берётся выбранный баннер.\n\nконфигурация баннера:</b> {keys}",
        "ctheme_unknown_banner": "<b>Такого баннера нет.</b>",
        "ctheme_bad_json": "<b>Нужен вид:</b> <code>{\"ключ\": \"значение\"}</code>",
        "ctheme_error": "<b>Цвета не сохранены.</b> Подробности в логах.",
        "ctheme_saved": "<b>Цвета для custom сохранены.</b>",
        "def_inf": "<strong>сейчас в:</strong> <code>{name}</code><strong>\nдоп.инфо:</strong> <code>{details}</code>\n{sparkle}<code>{timestamp}</code>",
        "log_colors": "Неверные цвета custom: {errors}",
    }
    _UI_EN = {
        "banner_not_loaded": "<b>Banner is not loaded.</b> Details in logs.",
        "guide": (
            "<b>How to start using the module?</b>\n\n"
            "<b>1. Getting Discord UserId</b>\n"
            "Go to Settings =&gt; developer mode =&gt; enable it. Then "
            "click on our profile and copy our ID from there.\n\n"
            "After that write <code>{p}fcfg Discordo</code> and set "
            "<code>user_id</code> to your id.\n\n"
            "<b>2. Join Lanyard to track activity</b>\n"
            "{link} <a href=\"https://discord.gg/lanyard\">Join!!!!</a>"
        ),
        "no_data": "<b>Could not get data from API or use {p}dsguide command</b>",
        "nothing": "<b>No activities at the moment...</b>",
        "ctheme_usage": "<b>Usage: <code>{p}ctheme name {{\"key\": \"value\"}}</code>\n\nColors can be passed as text, reply to message or .json file.\nIf not specified, selected banner is used.\n\nbanner configuration:</b> {keys}",
        "ctheme_unknown_banner": "<b>No such banner.</b>",
        "ctheme_bad_json": "<b>Need format:</b> <code>{\"key\": \"value\"}</code>",
        "ctheme_error": "<b>Colors not saved.</b> Details in logs.",
        "ctheme_saved": "<b>Colors for custom saved.</b>",
        "def_inf": "<strong>app name:</strong> <code>{name}</code><strong>\ndetails:</strong> <code>{details}</code>\n{sparkle}<code>{timestamp}</code>",
        "log_colors": "Invalid custom colors: {errors}",
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.lanyard_api = "https://api.lanyard.rest/v1/users/"
        self.custom_themes: Dict[str, Dict[str, str]] = {}

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        data = await self._db_get_json("custom_themes", {})
        self.custom_themes = data if isinstance(data, dict) else {}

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

    def _ui(self, key: str) -> str:
        table = self._UI_EN if self._lang() == "en" else self._UI_RU
        return table.get(key) or self._UI_RU.get(key, key)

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
        cb = getattr(callback, "__name__", "").lower()
        if any(w in text or w in cb for w in (
                "удалить", "закрыть", "delete", "close", "cancel")):
            return "danger"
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
        chat_id = getattr(event, "chat_id", None) or getattr(
            self._msg(event), "chat_id", None)
        try:
            rich_form = getattr(self.subinline, "rich_form", None)
            if rich_form is not None and chat_id:
                success, _msg = await rich_form(
                    chat_id, self._rich_html(text, rows), ttl=ttl)
                if success:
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

    # ---------- Lanyard ----------
    async def _fetch_json(self, url: str):
        try:
            import aiohttp  # лениво: модуль грузится без aiohttp
            timeout = aiohttp.ClientTimeout(total=15)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url) as response:
                    if response.status != 200:
                        return None
                    return await response.json(content_type=None)
        except Exception:
            pass
        try:
            return await asyncio.to_thread(self._fetch_json_sync, url)
        except Exception:
            return None

    @staticmethod
    def _fetch_json_sync(url: str):
        import urllib.request
        with urllib.request.urlopen(url, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))

    @staticmethod
    def _fetch_bytes_sync(url: str) -> Optional[bytes]:
        import urllib.request
        with urllib.request.urlopen(url, timeout=15) as resp:
            return resp.read()

    async def _fetch_bytes(self, url: str,
                           cache: Dict[str, Optional[bytes]]):
        if not url:
            return None
        if url in cache:
            return cache[url]
        data = None
        try:
            import aiohttp
            timeout = aiohttp.ClientTimeout(total=15)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url) as response:
                    if response.status == 200:
                        data = await response.read()
        except Exception:
            try:
                data = await asyncio.to_thread(self._fetch_bytes_sync, url)
            except Exception:
                data = None
        cache[url] = data
        return data

    async def _data_lanyard(self):
        user_id = self._cfg("user_id").strip()
        if not user_id:
            return None
        response = await self._fetch_json(self.lanyard_api + user_id)
        if not response or not response.get("success"):
            return None
        return response.get("data")

    @staticmethod
    def _format_timestamp(activity: dict) -> str:
        stamps = activity.get("timestamps", {}) or {}
        start = stamps.get("start")
        end = stamps.get("end")
        if not start:
            return ""
        elapsed = max(0, time.time() - start / 1000)
        if end:
            duration = (end - start) / 1000
            position = min(elapsed, duration)
            return (f"{int(position // 60):02}:{int(position % 60):02}/"
                    f"{int(duration // 60):02}:{int(duration % 60):02}")
        hours = int(elapsed // 3600)
        minutes = int((elapsed % 3600) // 60)
        seconds = int(elapsed % 60)
        if hours:
            return f"{hours}:{minutes:02}:{seconds:02}"
        return f"{minutes}:{seconds:02}"

    # ---------- баннер ----------
    def _theme_colors(self, theme_name: str) -> Dict[str, str]:
        colors = dict(_THEMES["dark"])
        if theme_name in _THEMES:
            colors.update(_THEMES[theme_name])
        elif theme_name == "custom":
            custom = self.custom_themes.get(self._cfg("banners", "Discordo"),
                                            {})
            for key, value in (custom or {}).items():
                if key in _COLOR_KEYS and _HEX_RE.match(str(value)):
                    colors[key] = str(value)
        return colors

    @staticmethod
    def _color_errors(colors: dict):
        errors = []
        for key, value in colors.items():
            if key not in _COLOR_KEYS:
                errors.append(f"unknown key: {key}")
            elif not _HEX_RE.match(str(value)):
                errors.append(f"bad color: {key}={value}")
        return errors

    async def _render_banner(self, data: dict, theme_name: str):
        """Нативный PIL-баннер; None если pillow недоступен."""
        try:
            from PIL import Image, ImageDraw, ImageFont  # noqa: F401
        except Exception:
            logger.warning("%s: pillow unavailable, banner skipped",
                           self.name)
            return None
        user = data.get("discord_user", {}) or {}
        activities = data.get("activities", []) or []
        activity = activities[0] if activities else {}
        avatar_url = ""
        if user.get("id") and user.get("avatar"):
            avatar_url = (f"https://cdn.discordapp.com/avatars/"
                          f"{user['id']}/{user['avatar']}.png?size=256")
        asset_url = ""
        assets = activity.get("assets", {}) or {}
        large = assets.get("large_image") or ""
        if large.startswith("spotify:"):
            spotify = data.get("spotify", {}) or {}
            asset_url = spotify.get("album_art_url") or ""
        elif large.startswith("mp:"):
            asset_url = f"https://media.discordapp.net/{large[3:]}"
        elif large and activity.get("application_id"):
            asset_url = (f"https://cdn.discordapp.com/app-assets/"
                         f"{activity['application_id']}/{large}.png")
        avatar_bytes = await self._fetch_bytes(avatar_url, _IMAGE_CACHE)
        asset_bytes = await self._fetch_bytes(asset_url, _IMAGE_CACHE)
        font_bytes = await self._fetch_bytes(
            self._cfg("font_url").strip(), _FONT_CACHE)
        colors = self._theme_colors(theme_name)
        return await asyncio.to_thread(
            self._draw_banner, data, activity, colors,
            avatar_bytes, asset_bytes, font_bytes)

    def _draw_banner(self, data, activity, colors,
                     avatar_bytes, asset_bytes, font_bytes):
        from PIL import Image, ImageDraw, ImageFont

        def font(size):
            if font_bytes:
                try:
                    return ImageFont.truetype(io.BytesIO(font_bytes), size)
                except Exception:
                    pass
            try:
                return ImageFont.load_default(size=size)
            except TypeError:
                return ImageFont.load_default()

        def fit(draw, text, fnt, max_width):
            text = str(text or "")
            while text and draw.textlength(text, font=fnt) > max_width:
                text = text[:-1]
            return text

        width, height = 1200, 420
        bg = _hex_to_rgb(colors["background"])
        card = _hex_to_rgb(colors["card"])
        text_color = _hex_to_rgb(colors["text"])
        sub_color = _hex_to_rgb(colors["subtext"])
        accent = _hex_to_rgb(colors["accent"])
        image = Image.new("RGB", (width, height), bg)
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((24, 24, width - 24, height - 24),
                               radius=36, fill=card)
        draw.rounded_rectangle((24, 24, 44, height - 24), radius=10,
                               fill=accent)

        user = data.get("discord_user", {}) or {}
        username = (user.get("global_name") or user.get("username")
                    or "Discord")
        status = data.get("discord_status") or "offline"
        status_color = _hex_to_rgb(
            colors.get(f"status_{status}", colors["status_offline"]))

        # аватар кругом + точка статуса
        avatar_box = (72, 72, 72 + 180, 72 + 180)
        if avatar_bytes:
            try:
                avatar = Image.open(io.BytesIO(avatar_bytes)).convert("RGBA")
                avatar = avatar.resize((180, 180))
                mask = Image.new("L", (180, 180), 0)
                ImageDraw.Draw(mask).ellipse((0, 0, 180, 180), fill=255)
                image.paste(avatar, (72, 72), mask)
            except Exception:
                draw.ellipse(avatar_box, fill=accent)
        else:
            draw.ellipse(avatar_box, fill=accent)
        draw.ellipse((72 + 132, 72 + 132, 72 + 180, 72 + 180),
                     fill=status_color, outline=card, width=8)

        x = 292
        draw.text((x, 72), fit(draw, username, font(54), width - x - 260),
                  font=font(54), fill=text_color)
        draw.text((x, 140), status, font=font(34), fill=sub_color)

        # иконка активности справа
        if asset_bytes:
            try:
                asset = Image.open(io.BytesIO(asset_bytes)).convert("RGBA")
                asset = asset.resize((180, 180))
                mask = Image.new("L", (180, 180), 0)
                ImageDraw.Draw(mask).rounded_rectangle(
                    (0, 0, 180, 180), radius=28, fill=255)
                image.paste(asset, (width - 252, 72), mask)
            except Exception:
                pass

        name = activity.get("name") or ""
        details = activity.get("details") or ""
        state = activity.get("state") or ""
        timestamp = self._format_timestamp(activity)
        y = 212
        if name:
            draw.text((x, y), fit(draw, name, font(46), width - x - 72),
                      font=font(46), fill=text_color)
            y += 62
        for line in (details, state):
            if line:
                draw.text((x, y),
                          fit(draw, line, font(36), width - x - 72),
                          font=font(36), fill=sub_color)
                y += 50
        if timestamp:
            draw.text((x, y), timestamp, font=font(36), fill=accent)

        output = io.BytesIO()
        image.save(output, format="PNG")
        output.seek(0)
        output.name = "discordo.png"
        return output

    # ---------- команды ----------
    @command("dsguide", doc_ru="Гайд как начать пользоваться модулем",
             doc_en="Usage guide for module")
    async def dsguide_cmd(self, event) -> None:
        text = self._ui("guide").format(p=self._p(), link=EMOJI["link"])
        rows = [[{"text": "Lanyard", "callback": self._cb_noop,
                  "style": "link"}]]
        await self._send_form(event, text, rows)

    async def _cb_noop(self, call) -> None:
        await self._answer_call(call, "https://discord.gg/lanyard",
                                alert=True)

    @command("dsnow", doc_ru="Показать дискорд активность",
             doc_en="Show discord activity")
    async def dsnow_cmd(self, event) -> None:
        message = self._msg(event)
        chat_id = getattr(event, "chat_id", None) or getattr(
            message, "chat_id", None)
        data = await self._data_lanyard()
        if not data:
            await self._answer(
                event, f"{EMOJI['error']} "
                       + self._ui("no_data").format(p=self._p()))
            return
        activities = data.get("activities", []) or []
        if not activities:
            await self._answer(event, self._ui("nothing"))
            return
        theme_name = self._cfg("theme", "dark") or "dark"
        if theme_name == "custom":
            errors = self._color_errors(
                self.custom_themes.get(self._cfg("banners", "Discordo"), {})
                or {})
            if errors:
                logger.error(self._ui("log_colors").format(
                    errors="; ".join(errors)))
        image = await self._render_banner(data, theme_name)
        activity = activities[0]
        msg_format = self._cfg("custom_message").strip() \
            or self._ui("def_inf")
        try:
            caption = msg_format.format(
                name=html.escape(str(activity.get("name", ""))),
                details=html.escape(str(activity.get("details", ""))),
                timestamp=self._format_timestamp(activity),
                sparkle=EMOJI["sparkle"],
            )
        except Exception:
            caption = self._ui("def_inf").format(
                name=html.escape(str(activity.get("name", ""))),
                details=html.escape(str(activity.get("details", ""))),
                timestamp=self._format_timestamp(activity),
                sparkle=EMOJI["sparkle"],
            )
        if image is not None and chat_id:
            try:
                await self.client.send_file(
                    chat_id, image, caption=caption, parse_mode="html")
                try:
                    await message.delete()
                except Exception:
                    pass
                return
            except Exception as e:
                logger.warning("%s: banner send failed: %s", self.name, e)
        if image is None:
            caption += f"\n{EMOJI['warning']} {self._ui('banner_not_loaded')}"
        await self._answer(event, caption)

    @command("ctheme",
             doc_ru="[название] {\"ключ\": \"значение\"} — цвета для баннера (текстом, ответом на сообщение или .json файл)",
             doc_en="[name] {\"key\": \"value\"} — custom colors for a banner (in the command, as a reply to a message or to a .json file)")
    async def ctheme_cmd(self, event) -> None:
        args = self._args_raw(event)
        json_start = args.find("{")
        if json_start == -1:
            title_str, json_str = args, ""
        else:
            title_str, json_str = args[:json_start], args[json_start:]
        title = self._fetch_title(title_str.strip())
        if title is None:
            await self._answer(
                event, f"{EMOJI['error']} {self._ui('ctheme_unknown_banner')}")
            return
        await self._save_theme(event, title, json_str)

    def _fetch_title(self, name: str):
        name = name or self._cfg("banners", "Discordo")
        for title in _BANNER_TITLES:
            if title.lower() == name.lower():
                return title
        return None

    async def _save_theme(self, event, title: str, json_str: str) -> None:
        message = self._msg(event)
        if not json_str:
            reply = None
            try:
                reply = await message.get_reply_message()
            except Exception:
                reply = None
            if reply is not None:
                if getattr(reply, "file", None):
                    try:
                        raw = await reply.download_media(bytes)
                        json_str = (raw or b"").decode("utf-8",
                                                       errors="ignore")
                    except Exception:
                        json_str = ""
                else:
                    json_str = getattr(reply, "raw_text", "") or ""
        if not json_str.strip():
            await self._answer(event, self._ui("ctheme_usage").format(
                p=self._p(),
                keys=html.escape(", ".join(_COLOR_KEYS))))
            return
        try:
            colors = json.loads(json_str)
        except ValueError:
            colors = None
        if not isinstance(colors, dict):
            await self._answer(
                event, f"{EMOJI['error']} {self._ui('ctheme_bad_json')}")
            return
        errors = self._color_errors(colors)
        if errors:
            logger.error(self._ui("log_colors").format(
                errors="; ".join(errors)))
            await self._answer(
                event, f"{EMOJI['error']} {self._ui('ctheme_error')}")
            return
        self.custom_themes[title] = {str(k): str(v)
                                     for k, v in colors.items()}
        await self._db_set_json("custom_themes", self.custom_themes)
        if title == self._cfg("banners", "Discordo"):
            await self._set_config("theme", "custom")
        await self._answer(
            event, f"{EMOJI['check']} {self._ui('ctheme_saved')}")
