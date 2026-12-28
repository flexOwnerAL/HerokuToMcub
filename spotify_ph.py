# meta developer: @H_SunMods && ported to mcub by @rootslop
# meta banner: https://r2.fakecrime.bio/uploads/7103b4ca-5fb1-4512-8a70-e720780c29c8.jpg

# name: spotify_ph
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Прогресс-бар играющего трека в Spotify (нативный порт под MCUB)
"""
spotify_ph — нативный MCUB-fork порт модуля @H_SunMods.

Плейсхолдеры в своих исходящих сообщениях (watcher подставляет
значение правкой сообщения, как Heroku-плейсхолдеры оригинала):
  {sp_track}    — артист и песня
  {sp_duration} — прогресс-бар трека (премиум-сегменты, если
                  у аккаунта есть Premium, иначе текстовый бар)
Нужен установленный модуль SpotifyMod с авторизованным клиентом
(sp) — ищется среди загруженных модулей ядра.

Команды (префикс свой, динамический; добавлены как фолбэк,
в оригинале были только плейсхолдеры):
  sptrack    — текущий трек
  spduration — прогресс-бар

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import logging
from typing import Any

from core.lib.loader.module_base import ModuleBase, command, watcher
from core.lib.loader.module_config import Choice, ConfigValue, ModuleConfig

logger = logging.getLogger(__name__)


def _ce(emoji_id: str, char: str) -> str:
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


# Премиум-эмодзи Material Expressive, реальные ID (href-форма).
_CHECK = _ce("5118861066981344121", "✅")
_ERROR = _ce("5352826511328061481", "✖️")
_WARNING = _ce("5348171325124943057", "🔺")
_SPARKLE = _ce("5352775628850505976", "💫")


class spotifyph(ModuleBase):
    name = "spotify_ph"
    version = "1.0.1"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Прогресс бар играющего трека в спотифай",
        "en": "Progress bar current track in spotify",
    }

    config = ModuleConfig(
        ConfigValue(
            "show_text_time", "true",
            description="Показывать текстовое время рядом с прогресс-баром, true/false",
            validator=Choice(choices=["true", "false"]),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_sptrack": "Текущий трек Spotify ({sp_track})",
            "cmd_spduration": "Прогресс-бар трека Spotify ({sp_duration})",
            "not_installed": _WARNING + " <b>SpotifyMod не установлен</b>",
            "nothing_plays": _SPARKLE + " <b>Ничего не играет</b>",
            "err": _ERROR + " <b>Еррорь</b>",
        },
        "en": {
            "cmd_sptrack": "Current Spotify track ({sp_track})",
            "cmd_spduration": "Spotify track progress bar ({sp_duration})",
            "not_installed": _WARNING + " <b>SpotifyMod is not installed</b>",
            "nothing_plays": _SPARKLE + " <b>Nothing plays</b>",
            "err": _ERROR + " <b>Error</b>",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    # Сегменты бара: премиум-id оригинала, но в href-форме.
    _bar = {
        "start_duration": _ce("5255953176074425678", "🎶") + _ce("5384507693341906264", "🎶"),
        "start_full_duration": _ce("5255953176074425678", "🎶") + _ce("5384401375721463792", "🎶"),
        "mid_duration": _ce("5386623003389888935", "🎶"),
        "empty_mid": _ce("5384267235302870604", "🎶"),
        "end_duration": _ce("5386826786703186322", "🎶"),
        "end_duration_full": _ce("5386623003389888935", "🎶"),
        "empty_end": _ce("5386826786703186322", "🎶"),
        "no_prem_start_duration": "ᵔᴥᵔ [---",
        "no_prem_start_full_duration": "ᵔᴥᵔ [~~~",
        "no_prem_mid_duration": "~~~",
        "no_prem_empty_mid": "---",
        "no_prem_end_duration_full": "~~~]",
        "no_prem_empty_end": "---]",
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._is_premium = False

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        try:
            me = await self.client.get_me()
            self._is_premium = bool(getattr(me, "premium", False))
        except Exception:
            pass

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

    def _store_config_schema(self) -> None:
        try:
            self.kernel.store_module_config_schema(self.name, self.config)
        except Exception:
            pass

    # ---------- SpotifyMod lookup ----------
    def _spotify_module(self):
        # Аналог Hikka self.lookup("SpotifyMod"): ищем среди модулей ядра.
        lookup = getattr(self, "lookup", None)
        if callable(lookup):
            try:
                found = lookup("SpotifyMod")
                if found is not None:
                    return found
            except Exception:
                pass
        kernel = getattr(self, "kernel", None)
        for attr in ("modules", "loaded_modules", "all_modules",
                     "_modules", "module_instances"):
            registry = getattr(kernel, attr, None)
            candidates = []
            if isinstance(registry, dict):
                candidates = list(registry.values())
                direct = registry.get("SpotifyMod") or registry.get("spotify")
                if direct is not None:
                    candidates.insert(0, direct)
            elif isinstance(registry, (list, tuple, set)):
                candidates = list(registry)
            for mod in candidates:
                if mod is self:
                    continue
                mod_name = str(getattr(mod, "name", "") or "")
                if mod_name.lower() in ("spotifymod", "spotify") or \
                        type(mod).__name__.lower() in ("spotifymod", "spotify"):
                    return mod
        return None

    def _sp_client(self):
        mod = self._spotify_module()
        if not mod:
            return None
        sp = getattr(mod, "sp", None)
        return sp or None

    async def _run_sync(self, func, *args):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, func, *args)

    # ---------- placeholders ----------
    async def get_sp_track(self) -> str:
        try:
            sp = self._sp_client()
            if not sp:
                return self._s("not_installed")
            playing = await self._run_sync(sp.current_user_playing_track)
            if not (playing and playing.get("item")):
                return self._s("nothing_plays")
            artist = playing["item"]["artists"][0]["name"]
            track_name = playing["item"]["name"]
            return html.escape(f"{artist} — {track_name}")
        except Exception as e:
            logger.error("Error in sp_track: %s", e)
            return self._s("err")

    async def sp_duration(self) -> str:
        try:
            sp = self._sp_client()
            if not sp:
                return self._s("not_installed")
            playback = await self._run_sync(sp.current_playback)
            if not playback or not playback.get("item"):
                return self._s("nothing_plays")
            prog_ms = playback.get("progress_ms", 0) or 0
            dur_ms = playback["item"].get("duration_ms", 0) or 0
            if dur_ms == 0:
                return "00:00 / 00:00"
            percent = (prog_ms / dur_ms) * 100
            filled_units = int(percent // 16.66)
            pref = "" if self._is_premium else "no_prem_"
            bar = self._bar[
                f"{pref}start_full_duration" if filled_units >= 1
                else f"{pref}start_duration"]
            for i in range(2, 6):
                bar += self._bar[
                    f"{pref}mid_duration" if filled_units >= i
                    else f"{pref}empty_mid"]
            bar += self._bar[
                f"{pref}end_duration_full" if filled_units >= 6
                else f"{pref}empty_end"]
            if self._cfg_flag("show_text_time", True):
                prog_t = f"{prog_ms // 60000:02}:{(prog_ms // 1000) % 60:02}"
                dur_t = f"{dur_ms // 60000:02}:{(dur_ms // 1000) % 60:02}"
                return f"{bar} <code>{prog_t} / {dur_t}</code>"
            return bar
        except Exception as e:
            logger.error("Error in sp_duration: %s", e)
            return self._s("err")

    # ---------- commands (фолбэк, в оригинале только плейсхолдеры) ----------
    @command("sptrack",
             doc_ru="Текущий трек Spotify ({sp_track})",
             doc_en="Current Spotify track ({sp_track})")
    async def cmd_sptrack(self, event) -> None:
        await self._answer(event, await self.get_sp_track())

    @command("spduration",
             doc_ru="Прогресс-бар трека Spotify ({sp_duration})",
             doc_en="Spotify track progress bar ({sp_duration})")
    async def cmd_spduration(self, event) -> None:
        await self._answer(event, await self.sp_duration())

    # ---------- placeholder watcher ----------
    @watcher()
    async def placeholder_watcher(self, event) -> None:
        message = self._msg(event)
        if not getattr(message, "out", False):
            return
        text = getattr(message, "raw_text", None) or ""
        if "{sp_track}" not in text and "{sp_duration}" not in text:
            return
        # Не трогаем сами команды модуля.
        if text.startswith(self._p()):
            return
        result = html.escape(text)
        if "{sp_track}" in result:
            result = result.replace("{sp_track}", await self.get_sp_track())
        if "{sp_duration}" in result:
            result = result.replace("{sp_duration}", await self.sp_duration())
        try:
            await message.edit(result, parse_mode="html", link_preview=False)
        except Exception:
            pass
