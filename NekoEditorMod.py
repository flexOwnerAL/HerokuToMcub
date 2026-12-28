# meta developer: @SenkoGuardianModules && ported to mcub by @rootslop

# name: NekoEditor
# author: @SenkoGuardianModules && ported to mcub by @rootslop
# version: 1.0.2
# description: Neko-редактор сообщений (нативный порт под MCUB)
"""
NekoEditor — нативный MCUB-fork порт модуля @SenkoGuardianModules.
Владелецы оригинала: @SstAngelStar × @ilovesenko.

Watcher автоматически редактирует свои исходящие сообщения в
neko-стиле: добавляет Nya~/UwU/OwO/＞_＜/^^/(≧▽≦) в начало или
конец и заменяет р→w, л→w, но→ня, на→ня. Премиум-эмодзи
оригинала сохранены в href-форме <a href="tg://emoji?id=...">
(показываются при Premium, как в оригинале).

Команды (префикс свой, динамический):
  nekoed [on/off] — управление Neko-режимом

Состояние хранится в конфиге модуля (enabled, true/false),
меняется также через fcfg.

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import logging
import random
from typing import Any

from core.lib.loader.module_base import ModuleBase, command, watcher
from core.lib.loader.module_config import Choice, ConfigValue, ModuleConfig

logger = logging.getLogger(__name__)


def _ce(emoji_id: str, char: str) -> str:
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


# Премиум-эмодзи оригинала, реальные ID (href-форма).
_ON_EMOJI = _ce("5335044582218412321", "☺️")
_OFF_EMOJI = _ce("5377309873614627829", "👌")

_TEXTS = {
    "ru": {
        "status": "🐱 NekoEditor: {status} ({p}nekoed on/off)",
        "status_on": "включён",
        "status_off": "выключен",
        "enabled_premium": f"{_ON_EMOJI} Режим включён! Nya~",
        "enabled": "🐾 Режим включён! Nya~",
        "disabled_premium": f"{_OFF_EMOJI} Режим выключен... ＞_＜",
        "disabled": "🌀 Режим выключен... >_<",
    },
    "en": {
        "status": "🐱 NekoEditor: {status} ({p}nekoed on/off)",
        "status_on": "enabled",
        "status_off": "disabled",
        "enabled_premium": f"{_ON_EMOJI} Mode enabled! Nya~",
        "enabled": "🐾 Mode enabled! Nya~",
        "disabled_premium": f"{_OFF_EMOJI} Mode disabled... ＞_＜",
        "disabled": "🌀 Mode disabled... >_<",
    },
}


class NekoEditor(ModuleBase):
    name = "NekoEditor"
    version = "1.0.1"
    author = "@SenkoGuardianModules && ported to mcub by @rootslop"
    description = {
        "ru": "Neko-редактор сообщений",
        "en": "Neko message editor",
    }

    # Булево значение хранится строкой ("true"/"false") и парсится
    # в _cfg_flag(); Choice даёт кнопки выбора в fcfg.
    config = ModuleConfig(
        ConfigValue(
            "enabled",
            "false",
            description="Автоматическое редактирование",
            validator=Choice(choices=["true", "false"]),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_nekoed": "[on/off] — управление Neko-режимом",
        },
        "en": {
            "cmd_nekoed": "[on/off] — control Neko mode",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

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

    def _t(self, key: str) -> str:
        table = _TEXTS.get(self._lang()) or {}
        return table.get(key) or _TEXTS["ru"].get(key) or key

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

    async def _answer(self, event, text: str, parse_mode: Any = "html") -> None:
        if parse_mode == "html":
            try:
                await self.edit(event, text, as_html=True)
                return
            except Exception:
                pass
        message = self._msg(event)
        try:
            await message.edit(text, parse_mode=parse_mode,
                               link_preview=False)
        except Exception:
            try:
                await message.reply(text, parse_mode=parse_mode,
                                    link_preview=False)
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

    def _store_config_schema(self) -> None:
        try:
            self.kernel.store_module_config_schema(self.name, self.config)
        except Exception:
            pass

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()

    # ---------- command / watcher (как в оригинале) ----------
    @command("nekoed",
             doc_ru="[on/off] — управление Neko-режимом",
             doc_en="[on/off] — control Neko mode")
    async def cmd_nekoed(self, event) -> None:
        args = self._args_raw(event)
        me = await self.client.get_me()
        is_premium = getattr(me, 'premium', False)
        if not args:
            status = self._t(
                "status_on" if self._cfg_flag("enabled") else "status_off")
            await self._answer(
                event, self._t("status").format(status=status, p=self._p()))
            return
        if args.lower() in ["on", "вкл", "1"]:
            await self._set_config("enabled", "true")
            if is_premium:
                await self._answer(event, self._t("enabled_premium"))
            else:
                await self._answer(event, self._t("enabled"))
        elif args.lower() in ["off", "выкл", "0"]:
            await self._set_config("enabled", "false")
            if is_premium:
                await self._answer(event, self._t("disabled_premium"))
            else:
                await self._answer(event, self._t("disabled"),
                                   parse_mode=None)

    @watcher()
    async def neko_watcher(self, event) -> None:
        message = self._msg(event)
        if (
            not self._cfg_flag("enabled")
            or not getattr(message, "out", False)
            or getattr(message, "fwd_from", None)
            or getattr(message, "forward", None)
            or not message.text
            or "nekoed" in (message.raw_text or "").lower()
        ):
            return
        neko_words = ["Nya~", "UwU", "OwO", "＞_＜", "^^", "(≧▽≦)"]
        modified_text = message.text
        neko_word = random.choice(neko_words)
        if random.random() < 0.5:
            modified_text = f"{neko_word} {modified_text}"
        else:
            modified_text = f"{modified_text} {neko_word}"
        replacements = {
            "р": "w",
            "л": "w",
            "но": "ня",
            "на": "ня",
        }
        for old, new in replacements.items():
            modified_text = modified_text.replace(old, new)
        try:
            if message.text != modified_text:
                await message.edit(modified_text)
        except Exception:
            pass
