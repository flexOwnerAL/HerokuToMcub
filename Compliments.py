# meta developer: @Scp079Modules && ported to mcub by @rootslop
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/Compliments_banner.jpeg

# name: Compliments
# author: @Scp079Modules && ported to mcub by @rootslop
# version: 4.0.5
# description: Инлайн-комплименты с распределением по полу (нативный порт под MCUB)
"""
Compliments — нативный MCUB-fork порт модуля @Scp079Modules.

Инлайн-комплимент: сообщение с кнопкой 🥺, нажать может только та,
кому адресовано (или все, если all); дальше анимация строк по одной
или накоплением, кнопка пропуска ⏩ и финальная строка. Свой список
комплиментов правится командой cmp и хранится в db модуля.
Как в оригинале: обычная inline-форма (subinline.form) и обычные
inline-кнопки (Button.inline). Никакого rich — в оригинале его нет.
Премиум-эмодзи в сообщениях модуля — href-форма; в подписях кнопок
премиум-эмодзи нет, как в оригинале.

Команды (префикс свой, динамический):
  ilike [all | @username | id | реплай] — отправить комплимент
  cmp [set|add|del|list|export|reset]   — управление списком

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import io
import json
import logging
import random
import re
import uuid
from typing import Any, Dict, List, Optional

from telethon.errors import FloodWaitError, MessageIdInvalidError

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import Choice, ConfigValue, ModuleConfig, String

logger = logging.getLogger(__name__)

# Премиум-эмодзи Material Expressive, реальные ID (пул как в firstcomment).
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
# href-форма для обычных сообщений модуля.
EMOJI = {
    key: f'<a href="tg://emoji?id={emoji_id}">{char}</a>'
    for key, (emoji_id, char) in _EMOJI_IDS.items()
}
_HREF_EMOJI_RE = re.compile(
    r'<a\s+href=["\']tg://emoji\?id=(\d+)["\']\s*>(.*?)</a>', re.S)

MAX_TEXT_LEN = 3800

INTRO_SINGLE = (
    "Ты...",
    "Ты... прекрасная...",
    "Ты... прекрасная, а ещё...",
)
HEADER_SINGLE = "Ты... прекрасная, а ещё..."

INTRO_ALL = (
    "Каждая девушка в этом чате...",
    "Каждая девушка в этом чате прекрасна...",
    "Каждая девушка в этом чате прекрасна, а ещё каждая из них:",
)
HEADER_ALL = "Каждая девушка в этом чате прекрасна, а ещё каждая из них:"

DEFAULT_FINAL = "И САМАЯ ЛУЧШАЯ НА СВЕТЕ ❤️"

DEFAULT_COMPLIMENTS: List[str] = [
    "🌺 красивая",
    "🪴 заботливая",
    "👐 добрая",
    "🎓 умная",
    "💫 трогательная",
    "✨ изумительная",
    "🌹 прелестная",
    "☁️ мечтательная",
    "🫂 понимающая",
    "🗣 дружелюбная",
    "🤍 искренняя",
    "🌸 безупречная",
    "😊 ласковая",
    "😻 симпатичная",
    "🦄 сказочная",
    "🎨 креативная",
    "☀️ весёлая",
    "🔥 обалденная",
    "⚡ яркая",
    "🕊 ангельская",
    "💘 шикарная",
    "⭐ незабываемая",
    "😎 неповторимая",
    "🧸 очаровательная",
    "🥺 милая",
    "🍬 привлекательная",
]

INTRO_MALE = (
    "Ты...",
    "Ты... замечательный...",
    "Ты... замечательный, а ещё...",
)
HEADER_MALE = "Ты... замечательный, а ещё..."
INTRO_NEUTRAL = (
    "Ты...",
    "Ты... замечательный человек...",
    "Ты... замечательный человек, а ещё...",
)
HEADER_NEUTRAL = "Ты... замечательный человек, а ещё..."
INTRO_ALL_MALE = (
    "Каждый парень в этом чате...",
    "Каждый парень в этом чате замечательный...",
    "Каждый парень в этом чате замечательный, а ещё каждый из них:",
)
HEADER_ALL_MALE = "Каждый парень в этом чате замечательный, а ещё каждый из них:"
INTRO_ALL_NEUTRAL = (
    "Каждый в этом чате...",
    "Каждый в этом чате замечательный...",
    "Каждый в этом чате замечательный, а ещё:",
)
HEADER_ALL_NEUTRAL = "Каждый в этом чате замечательный, а ещё:"
FINAL_MALE = "И САМЫЙ ЛУЧШИЙ НА СВЕТЕ ❤️"
FINAL_NEUTRAL = "И САМЫЙ ЗАМЕЧАТЕЛЬНЫЙ ЧЕЛОВЕК НА СВЕТЕ ❤️"

DEFAULT_COMPLIMENTS_MALE: List[str] = [
    "🔥 крутой",
    "💪 сильный",
    "🎓 умный",
    "👐 добрый",
    "😎 уверенный",
    "⚡ яркий",
    "⭐ незабываемый",
    "🧸 очаровательный",
    "🥺 милый",
    "🍬 привлекательный",
    "🎨 креативный",
    "☀️ весёлый",
    "💫 харизматичный",
    "🛡 надёжный",
    "🤍 искренний",
    "🗣 дружелюбный",
    "🫂 понимающий",
    "🦁 смелый",
    "🚀 целеустремлённый",
    "🎯 собранный",
    "🌟 талантливый",
    "😊 тёплый",
    "✨ изумительный",
    "💘 шикарный",
    "😻 симпатичный",
    "🏆 лучший",
]

DEFAULT_COMPLIMENTS_NEUTRAL: List[str] = [
    "✨ изумительный человек",
    "👐 добрый человек",
    "🎓 умный человек",
    "💫 трогательный человек",
    "🫂 понимающий человек",
    "🗣 дружелюбный человек",
    "🤍 искренний человек",
    "🎨 креативный человек",
    "☀️ весёлый человек",
    "⚡ яркий человек",
    "⭐ незабываемый человек",
    "😎 неповторимый человек",
    "🥺 милый человек",
    "🌟 талантливый человек",
    "😊 тёплый человек",
    "🏆 замечательный человек",
]

_FEMALE_NAMES = {
    "анна","мария","екатерина","елена","ольга","наталья","татьяна","юлия",
    "анастасия","дарья","ксения","александра","виктория","полина","софия",
    "софья","алиса","варвара","вера","надежда","любовь","людмила","галина",
    "ирина","светлана","оксана","марина","алёна","алена","ева","милана",
    "кира","вероника","диана","арина","ульяна","мирослава","эмилия","эмили",
    "эми","яна","лиза","елизавета","маргарита","кристина","валерия","анжелика",
    "снежана","регина","карина","лина","ника","злата","майя","майа","тая",
}
_MALE_NAMES = {
    "александр","дмитрий","максим","сергей","андрей","алексей","артём","артем",
    "илья","кирилл","михаил","никита","матвей","роман","егор","арсений",
    "иван","денис","евгений","даниил","данил","тимофей","владимир","павел",
    "ярослав","фёдор","федор","георгий","константин","владислав","антон",
    "игорь","олег","борис","виктор","николай","василий","петр","пётр",
    "семён","семен","лев","марк","платон","савелий","григорий","степан",
    "тимур","руслан","артур","дамир","захар","леонид","всеволод","макар",
}
_UNISEX_NAMES = {"саша","женя","валя","слава","шура","юра","лёша","леша","дима","миша","костя","гоша","сева","паша","вова","коля","петя","вася","гриша","стёпа","степа","толя","лёня","леня","витя","боря","игря"}



class Compliments(ModuleBase):
    name = "Compliments"
    version = "4.0.5"
    author = "@Scp079Modules && ported to mcub by @rootslop"
    description = {
        "ru": "Инлайн-комплименты для девушек и мальчиков",
        "en": "Inline compliments for girls and boys",
    }

    config = ModuleConfig(
        ConfigValue(
            "mode", "append",
            description="Режим анимации: append (накопление строк) или replace (по одной, в конце всё)",
            validator=String(),
        ),
        ConfigValue(
            "delay", "1.2",
            description="Задержка между кадрами в секундах (0.5-5.0, рекомендуется 1.0–1.5)",
            validator=String(),
        ),
        ConfigValue(
            "shuffle", "false",
            description="Перемешивать порядок комплиментов при каждом запуске, true/false",
            validator=String(),
        ),
        ConfigValue(
            "max_items", "0",
            description="Максимум строк за одну анимацию (0 = все строки)",
            validator=String(),
        ),
        ConfigValue(
            "allow_skip", "true",
            description="Показывать кнопку пропуска (⏩) во время анимации, true/false",
            validator=String(),
        ),
        ConfigValue(
            "gender", "auto",
            description="Пол комплиментов: auto (по имени адресата), female, male или neutral",
            validator=Choice(choices=["auto", "female", "male", "neutral"]),
        ),
        ConfigValue(
            "final_line", DEFAULT_FINAL,
            description="Финальная строка в конце анимации",
            validator=String(),
        ),
    )

    strings = {
        "ru": {"cmd_ilike": "[all | @username | id | реплай] — отправить инлайн-комплимент", "cmd_cmp": "[set|add|del|list|export|reset] — управление списком комплиментов"},
        "en": {"cmd_ilike": "[all | @username | id | reply] — send inline compliment", "cmd_cmp": "[set|add|del|list|export|reset] — manage compliments list"},
    }

    _ui_texts = {
        "ru": {'cfg_mode': 'Режим анимации: append (накопление строк) или replace (по одной, в конце всё)', 'cfg_delay': 'Задержка между кадрами в секундах (рекомендуется 1.0–1.5)', 'cfg_shuffle': 'Перемешивать порядок комплиментов при каждом запуске', 'cfg_max_items': 'Максимум строк за одну анимацию (0 = все строки)', 'cfg_allow_skip': 'Показывать кнопку пропуска (⏩) во время анимации', 'cfg_final': 'Финальная строка в конце анимации', 'user_not_found': '<a href="tg://emoji?id=5352826511328061481">✖️</a> Не удалось найти указанного пользователя.', 'not_for_you': 'Эта кнопка не для тебя 👀', 'no_close_perm': 'Закрыть может только отправитель или получатель.', 'already_running': 'Анимация уже идёт ⏳', 'skipped': 'Пропущено до конца ⏩', 'prompt_all': 'Я должен кое-что сказать...', 'prompt_user': '<a href="tg://user?id={uid}">{name}</a>, я должен кое-что сказать...', 'list_updated': '<a href="tg://emoji?id=5118861066981344121">✅</a> Свой список обновлён ({count} строк).', 'list_added': '<a href="tg://emoji?id=5118861066981344121">✅</a> Добавлено строк: {added}. Всего в своём списке: {total}.', 'list_deleted': '🗑️ Удалена строка #{index}: <code>{line}</code>', 'list_reset': '<a href="tg://emoji?id=5348038425951904524">🎚️</a> Свой список очищен. Возвращён стандартный ({count} строк).', 'list_empty': '<a href="tg://emoji?id=5352826511328061481">✖️</a> Не найдено ни одной непустой строки.', 'list_no_custom': '<a href="tg://emoji?id=5352775628850505976">💫</a> Свой список пуст. Используй <code>{prefix}cmp set</code> (реплай на текст/.txt) или <code>{prefix}cmp add &lt;текст&gt;</code>.', 'invalid_index': '<a href="tg://emoji?id=5352826511328061481">✖️</a> Неверный номер строки. Допустимо: 1–{total}.', 'not_txt': '<a href="tg://emoji?id=5352826511328061481">✖️</a> Поддерживаются только текстовые файлы <code>.txt</code>.', 'source_custom': 'свой', 'source_default': 'стандартный', 'cmp_panel': '<a href="tg://emoji?id=5352775628850505976">💫</a> <b>Compliments — управление списком</b>\n\n• Активный список: <code>{source}</code> (<b>{count}</b> строк)\n• Режим: <code>{mode}</code> | Задержка: <code>{delay}s</code>\n\n<b>Команды:</b>\n• <code>{prefix}cmp set</code> — реплай на текст или .txt\n• <code>{prefix}cmp add &lt;текст&gt;</code> — добавить строки\n• <code>{prefix}cmp del &lt;номер&gt;</code> — удалить строку\n• <code>{prefix}cmp list</code> — показать список с номерами\n• <code>{prefix}cmp export</code> — выгрузить список в .txt\n• <code>{prefix}cmp reset</code> — вернуть стандартный список', 'export_caption': '<a href="tg://emoji?id=5352957447701047124">📝</a> Активный список комплиментов (<code>{source}</code>, {count} строк)', 'list_header': '<a href="tg://emoji?id=5352957447701047124">📝</a> <b>Комплименты ({source}, {count}):</b>\n\n', 'btn_export': '📝 Экспорт .txt', 'btn_reset': '🎚️ Сбросить', 'btn_close': '🚫 Закрыть', 'owner_only': 'Доступно только владельцу бота.', 'cmd_ilike': '[all | @username | id | реплай] — отправить инлайн-комплимент', 'cmd_cmp': '[set|add|del|list|export|reset] — управление списком комплиментов'},
        "en": {'cfg_mode': 'Animation mode: append (stack lines) or replace (one by one, then all)', 'cfg_delay': 'Delay between frames in seconds (recommended 1.0–1.5)', 'cfg_shuffle': 'Shuffle compliments order on each run', 'cfg_max_items': 'Max lines per animation (0 = all lines)', 'cfg_allow_skip': 'Show a skip button (⏩) during animation', 'cfg_final': 'Final line at the end of the animation', 'user_not_found': '<a href="tg://emoji?id=5352826511328061481">✖️</a> Could not find the specified user.', 'not_for_you': 'This button is not for you 👀', 'no_close_perm': 'Only the sender or recipient can close this.', 'already_running': 'Animation is already running ⏳', 'skipped': 'Skipped to the end ⏩', 'prompt_all': 'Я должен кое-что сказать...', 'prompt_user': '<a href="tg://user?id={uid}">{name}</a>, я должен кое-что сказать...', 'list_updated': '<a href="tg://emoji?id=5118861066981344121">✅</a> Custom list updated ({count} lines).', 'list_added': '<a href="tg://emoji?id=5118861066981344121">✅</a> Added {added} line(s). Total in custom list: {total}.', 'list_deleted': '🗑️ Removed line #{index}: <code>{line}</code>', 'list_reset': '<a href="tg://emoji?id=5348038425951904524">🎚️</a> Custom list cleared. Switched back to default ({count} lines).', 'list_empty': '<a href="tg://emoji?id=5352826511328061481">✖️</a> No valid lines found.', 'list_no_custom': '<a href="tg://emoji?id=5352775628850505976">💫</a> Custom list is empty. Use <code>{prefix}cmp set</code> (reply to text/.txt) or <code>{prefix}cmp add &lt;text&gt;</code>.', 'invalid_index': '<a href="tg://emoji?id=5352826511328061481">✖️</a> Invalid line number. Valid range: 1–{total}.', 'not_txt': '<a href="tg://emoji?id=5352826511328061481">✖️</a> Only <code>.txt</code> files are supported.', 'source_custom': 'custom', 'source_default': 'default', 'cmp_panel': '<a href="tg://emoji?id=5352775628850505976">💫</a> <b>Compliments — List Manager</b>\n\n• Active list: <code>{source}</code> (<b>{count}</b> lines)\n• Mode: <code>{mode}</code> | Delay: <code>{delay}s</code>\n\n<b>Commands:</b>\n• <code>{prefix}cmp set</code> — reply to text or .txt\n• <code>{prefix}cmp add &lt;text&gt;</code> — add line(s)\n• <code>{prefix}cmp del &lt;num&gt;</code> — delete line by number\n• <code>{prefix}cmp list</code> — show numbered list\n• <code>{prefix}cmp export</code> — export active list to .txt\n• <code>{prefix}cmp reset</code> — restore default list', 'export_caption': '<a href="tg://emoji?id=5352957447701047124">📝</a> Active compliments list (<code>{source}</code>, {count} lines)', 'list_header': '<a href="tg://emoji?id=5352957447701047124">📝</a> <b>Compliments ({source}, {count}):</b>\n\n', 'btn_export': '📝 Export .txt', 'btn_reset': '🎚️ Reset to default', 'btn_close': '🚫 Close', 'owner_only': 'Only the bot owner can use this.', 'cmd_ilike': '[all | @username | id | reply] — send inline compliment', 'cmd_cmp': '[set|add|del|list|export|reset] — manage compliments list'},
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._owner_id: Optional[int] = None
        self._active_sessions: Dict[str, asyncio.Event] = {}
        self._custom_list: List[str] = []
        self._save_task: asyncio.Task | None = None

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        data = await self._db_get_json("custom_list", [])
        self._custom_list = [str(x) for x in data] if isinstance(data, list) else []
        try:
            self._owner_id = (await self.client.get_me()).id
        except Exception:
            pass

    async def on_unload(self) -> None:
        if self._save_task and not self._save_task.done():
            self._save_task.cancel()
        await super().on_unload()

    # --- Data helpers ---
    def _get_custom_list(self) -> List[str]:
        return list(self._custom_list)

    def _set_custom_list(self, items: List[str]) -> None:
        self._custom_list = list(items)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._save_task and not self._save_task.done():
            self._save_task.cancel()
        self._save_task = loop.create_task(
            self._db_set_json("custom_list", self._custom_list))

    def _get_active_list(self, gender: str = "female") -> tuple[str, List[str]]:
        custom = self._get_custom_list()
        if custom:
            return self._s("source_custom"), list(custom)
        if gender == "male":
            return self._s("source_default"), list(DEFAULT_COMPLIMENTS_MALE)
        if gender == "neutral":
            return self._s("source_default"), list(DEFAULT_COMPLIMENTS_NEUTRAL)
        return self._s("source_default"), list(DEFAULT_COMPLIMENTS)

    @staticmethod
    def _detect_gender(name: str = "", username: str = "") -> str:
        """female / male / neutral по имени; неуверенно — neutral."""
        first = re.split(r"[^A-Za-zА-Яа-яЁё]+", (name or "").strip().lower())[0] if name else ""
        if first in _FEMALE_NAMES:
            return "female"
        if first in _MALE_NAMES:
            return "male"
        if first in _UNISEX_NAMES or not first:
            return "neutral"
        # Русские имена: женские чаще на -а/-я/-ия, мужские на согласный/-й/-ий.
        if first.endswith(("ия", "ья")) and first not in ("илья",):
            return "female"
        if first.endswith(("а", "я")) and first not in (
                "никита", "илья", "кузьма", "фома", "савва", "лука"):
            return "female"
        if first.endswith(("овь", "евь", "ость")):
            return "female"
        if first.endswith(("ий", "ый", "ой", "ей", "ай", "уй")):
            return "male"
        if re.search(r"[бвгджзклмнпрстфхцчшщ]$", first):
            return "male"
        return "neutral"

    def _resolve_gender(self, forced: str = "", name: str = "",
                        username: str = "") -> str:
        if forced in ("female", "male", "neutral"):
            return forced
        cfg = self._cfg("gender", "auto").strip().lower()
        if cfg in ("female", "male", "neutral"):
            return cfg
        return self._detect_gender(name, username)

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
        for table_src in (getattr(self, "_ui_texts", None), getattr(self, "strings", None)):
            if not isinstance(table_src, dict):
                continue
            table = table_src.get(lang) or {}
            if isinstance(table, dict) and key in table:
                return table[key]
        for fallback in ("ru", "en"):
            for table_src in (getattr(self, "_ui_texts", None), getattr(self, "strings", None)):
                if not isinstance(table_src, dict):
                    continue
                table = table_src.get(fallback) or {}
                if isinstance(table, dict) and key in table:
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

    def _cfg_int(self, key: str, default: int,
                 lo: int | None = None, hi: int | None = None) -> int:
        try:
            value = int(float(str(self._cfg(key, str(default))).replace(",", ".")))
        except (TypeError, ValueError):
            value = default
        if lo is not None:
            value = max(lo, value)
        if hi is not None:
            value = min(hi, value)
        return value

    def _cfg_float(self, key: str, default: float,
                   lo: float | None = None, hi: float | None = None) -> float:
        try:
            value = float(str(self._cfg(key, str(default))).replace(",", "."))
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

    # ----- обычная inline-форма, как в оригинале (без rich) -----
    @staticmethod
    def _button_style(label, callback, style=None):
        """Style обычной inline-кнопки: primary/success/danger.

        link у обычных inline-кнопок нет (он только у rich), поэтому
        для навигационных кнопок style не задаётся.
        """
        if style in ("primary", "success", "danger"):
            return style
        text = str(label or "").lower()
        cb = getattr(callback, "__name__", "").lower()
        if "noop" in cb:
            return None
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
                "save", "apply", "enable")):
            return "success"
        if any(w in text or w in cb for w in (
                "назад", "вернуться", "back", "return", "prev",
                "next", "page")):
            return None
        return "primary"

    def _inline_button(self, btn):
        label = _HREF_EMOJI_RE.sub(
            lambda m: m.group(2), str(btn.get("text", ""))).strip() or " "
        # allow_user="all": кнопку комплимента нажимает адресат, а не
        # владелец; без этого MCUB режет нажатия чужих (и панель).
        # Доступ проверяют сами callback-и по id нажавшего.
        kwargs = {"args": tuple(btn.get("args") or ()), "ttl": 86400,
                  "allow_user": "all"}
        style = self._button_style(label, btn.get("callback"),
                                   btn.get("style"))
        if style:
            kwargs["style"] = style
        try:
            return self.Button.inline(label, btn.get("callback"), **kwargs)
        except Exception:
            kwargs.pop("style", None)
            try:
                return self.Button.inline(label, btn.get("callback"), **kwargs)
            except Exception:
                kwargs.pop("allow_user", None)
                return self.Button.inline(label, btn.get("callback"), **kwargs)

    def _buttons(self, rows):
        if not rows:
            return None
        return [[self._inline_button(btn) if isinstance(btn, dict) else btn
                 for btn in row] for row in rows]

    async def _send_form(self, event, text: str, rows=None,
                         ttl: int = 3600) -> bool:
        """Обычная inline-форма с кнопками в чат команды."""
        chat_id = getattr(event, "chat_id", None) or getattr(
            self._msg(event), "chat_id", None)
        form = getattr(self.subinline, "form", None)
        if form is not None and chat_id:
            try:
                success, _msg = await form(
                    chat_id, text, buttons=self._buttons(rows),
                    ttl=ttl, parse_mode="html")
                if success:
                    try:
                        await self._msg(event).delete()
                    except Exception:
                        pass
                    return True
            except Exception as e:
                logger.warning("%s: inline form failed: %s", self.name, e)
        await self._answer(event, text)
        return False

    async def _edit_call(self, call, text: str, rows=None) -> bool:
        """Правка обычной inline-формы: текст + кнопки."""
        buttons = self._buttons(rows)
        targets = [call]
        try:
            from core.lib.types.inline_message import InlineMessage
            targets.append(InlineMessage.from_event(call, kernel=self.kernel))
        except Exception:
            pass
        for target in targets:
            try:
                await target.edit(text, buttons=buttons, parse_mode="html")
                return True
            except Exception as e:
                if "MessageNotModified" in type(e).__name__:
                    return True
                logger.warning("%s: form edit failed: %s", self.name, e)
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

    @classmethod
    def _caller_id_of(cls, call) -> int:
        """Id нажавшего из любого вида MCUB/Telethon callback-объекта."""
        seen = set()
        stack = [call]
        while stack:
            obj = stack.pop()
            if obj is None or id(obj) in seen:
                continue
            seen.add(id(obj))
            if isinstance(obj, dict):
                for key in ("user_id", "sender_id", "from_id", "id"):
                    val = obj.get(key)
                    if isinstance(val, int) and val:
                        return val
                stack.extend(obj.values())
                continue
            for attr in ("user_id", "sender_id"):
                val = getattr(obj, attr, None)
                if isinstance(val, int) and val:
                    return val
            for attr in ("from_user", "from_id", "sender", "_call", "_query",
                         "callback_query", "event", "query", "original_update",
                         "_event", "peer_id"):
                val = getattr(obj, attr, None)
                if val is not None and not isinstance(val, (str, float, bool)):
                    if isinstance(val, int) and val:
                        return val
                    stack.append(val)
            val = getattr(obj, "id", None)
            # id берём только у user-объектов, не у call/message.
            if isinstance(val, int) and val and (
                    hasattr(obj, "username") or hasattr(obj, "first_name")
                    or hasattr(obj, "user_id")):
                return val
        return 0

    async def _ensure_owner_id(self) -> Optional[int]:
        if self._owner_id:
            return self._owner_id
        for attr in ("tg_id", "me_id", "_me_id", "owner_id"):
            val = getattr(self, attr, None) or getattr(
                getattr(self, "kernel", None), attr, None)
            if isinstance(val, int) and val:
                self._owner_id = val
                return val
        try:
            me = await self.client.get_me()
            self._owner_id = getattr(me, "id", None)
        except Exception:
            self._owner_id = None
        return self._owner_id

    async def _is_owner(self, call) -> bool:
        owner = await self._ensure_owner_id()
        caller = self._caller_id_of(call)
        return bool(owner and caller and int(caller) == int(owner))

    @staticmethod
    def _fit_block(header: str, lines: List[str], final_line: str = "") -> str:
        """Assemble escaped HTML text without exceeding Telegram message limits."""
        parts = [html.escape(header)]
        current_len = len(parts[0])
        reserve = len(html.escape(final_line)) + 32 if final_line else 32

        for line in lines:
            escaped = html.escape(line)
            if current_len + len(escaped) + 1 + reserve > MAX_TEXT_LEN:
                break
            parts.append(escaped)
            current_len += len(escaped) + 1

        if final_line:
            parts.append(html.escape(final_line))

        return "\n".join(parts)

    async def _safe_edit(self, call, text: str, reply_markup=None) -> bool:
        try:
            return await self._edit_call(call, text, reply_markup)
        except FloodWaitError as e:
            await asyncio.sleep(e.seconds + 1)
            try:
                return await self._edit_call(call, text, reply_markup)
            except Exception:
                return False
        except (MessageIdInvalidError, Exception):
            return False

    async def _sleep_or_skip(self, delay: float, skip_event: asyncio.Event) -> bool:
        """Sleep for `delay` seconds or return True immediately if skipped."""
        try:
            await asyncio.wait_for(skip_event.wait(), timeout=delay)
            return True
        except asyncio.TimeoutError:
            return False

    # --- Animation engine ---

    async def _play_animation(
        self,
        call,
        target_id: int,
        session_id: str,
        skip_event: asyncio.Event,
        gender: str = "female",
    ):
        _, items = self._get_active_list(gender)

        if self._cfg_flag("shuffle", False):
            random.shuffle(items)

        max_items = self._cfg_int("max_items", 0, 0, 100)
        if max_items > 0:
            items = items[:max_items]

        mode = self._cfg("mode", "append").strip().lower()
        if mode not in ("append", "replace"):
            mode = "append"
        delay = self._cfg_float("delay", 1.2, 0.5, 5.0)
        final_line = self._cfg("final_line", DEFAULT_FINAL).strip() or DEFAULT_FINAL
        if final_line == DEFAULT_FINAL:
            if gender == "male":
                final_line = FINAL_MALE
            elif gender == "neutral":
                final_line = FINAL_NEUTRAL

        target_id = target_id or None
        is_all = target_id is None
        if is_all:
            intro = {"female": INTRO_ALL, "male": INTRO_ALL_MALE}.get(
                gender, INTRO_ALL_NEUTRAL)
            header = {"female": HEADER_ALL, "male": HEADER_ALL_MALE}.get(
                gender, HEADER_ALL_NEUTRAL)
        else:
            intro = {"female": INTRO_SINGLE, "male": INTRO_MALE}.get(
                gender, INTRO_NEUTRAL)
            header = {"female": HEADER_SINGLE, "male": HEADER_MALE}.get(
                gender, HEADER_NEUTRAL)

        skip_markup = (
            [[{"text": "⏩", "callback": self._on_skip, "args": (target_id, session_id)}]]
            if self._cfg_flag("allow_skip", True)
            else None
        )

        if mode == "append":
            shown: List[str] = []
            for line in items:
                if skip_event.is_set():
                    break
                shown.append(line)
                body = self._fit_block(header, shown)
                if not await self._safe_edit(call, f"<i>{body}</i>", reply_markup=skip_markup):
                    return
                if await self._sleep_or_skip(delay, skip_event):
                    break
        else:
            for step in intro:
                if skip_event.is_set():
                    break
                if not await self._safe_edit(
                    call,
                    f"<i>{html.escape(step)}</i>",
                    reply_markup=skip_markup,
                ):
                    return
                if await self._sleep_or_skip(delay, skip_event):
                    break

            for line in items:
                if skip_event.is_set():
                    break
                frame = f"<i>{html.escape(header)}\n{html.escape(line)}</i>"
                if not await self._safe_edit(call, frame, reply_markup=skip_markup):
                    return
                if await self._sleep_or_skip(delay, skip_event):
                    break

        final_body = self._fit_block(header, items, final_line)
        await self._safe_edit(call, f"<b><i>{final_body}</i></b>", reply_markup=None)

    # --- Inline callbacks ---

    async def _on_open(
        self,
        call,
        target_id: int,
        session_id: str,
        gender: str = "female",
    ):
        target_id = target_id or None
        caller = self._caller_id_of(call)
        if target_id is not None and caller != target_id and not await self._is_owner(call):
            await self._answer_call(call, self._s("not_for_you"), alert=True)
            return

        if session_id in self._active_sessions:
            await self._answer_call(call, self._s("already_running"))
            return

        skip_event = asyncio.Event()
        self._active_sessions[session_id] = skip_event
        try:
            await self._play_animation(call, target_id, session_id, skip_event, gender)
        finally:
            self._active_sessions.pop(session_id, None)

    async def _on_skip(
        self,
        call,
        target_id: int,
        session_id: str,
    ):
        target_id = target_id or None
        allowed = {await self._ensure_owner_id()}
        if target_id is not None:
            allowed.add(target_id)
        if target_id is not None and self._caller_id_of(call) not in allowed:
            await self._answer_call(call, self._s("not_for_you"), alert=True)
            return

        event = self._active_sessions.get(session_id)
        if event:
            event.set()
            await self._answer_call(call, self._s("skipped"))

    async def _on_close(self, call, target_id: int):
        target_id = target_id or None
        allowed = {await self._ensure_owner_id()}
        if target_id is not None:
            allowed.add(target_id)
        if self._caller_id_of(call) not in allowed:
            await self._answer_call(call, self._s("no_close_perm"), alert=True)
            return

        await call.delete()

    async def _on_panel_export(self, call, chat_id: int):
        if not await self._is_owner(call):
            await self._answer_call(call, self._s("owner_only"), alert=True)
            return

        source, items = self._get_active_list()
        buf = io.BytesIO("\n".join(items).encode("utf-8"))
        buf.name = "compliments.txt"
        await self.client.send_file(
            chat_id,
            buf,
            caption=self._s("export_caption").format(
                source=source,
                count=len(items),
            ),
            parse_mode="html",
        )
        await self._answer_call(call, "✅")

    async def _on_panel_reset(self, call):
        if not await self._is_owner(call):
            await self._answer_call(call, self._s("owner_only"), alert=True)
            return

        self._set_custom_list([])
        await self._edit_call(
            call,
            self._s("list_reset").format(count=len(DEFAULT_COMPLIMENTS)),
        )

    async def _send_panel(self, message):
        message = self._msg(message)
        source, items = self._get_active_list()
        text = self._s("cmp_panel").format(
            source=source,
            count=len(items),
            mode=self._cfg("mode", "append"),
            delay=self._cfg_float("delay", 1.2, 0.5, 5.0),
            prefix=self._p(),
        )
        await self._send_form(
            message,
            text,
            [
                [
                    {"text": self._s("btn_export"),
                     "callback": self._on_panel_export,
                     "args": (message.chat_id,)},
                    {"text": self._s("btn_reset"),
                     "callback": self._on_panel_reset},
                ],
                [
                    {"text": self._s("btn_close"),
                     "callback": self._on_close,
                     "args": ((await self._ensure_owner_id()) or 0,)},
                ],
            ],
            ttl=3600,
        )

    # --- Commands ---

    @command("ilike",
             doc_ru="[all | @username | id | реплай] — отправить инлайн-комплимент",
             doc_en="[all | @username | id | reply] — send inline compliment")
    async def cmd_ilike(self, message):
        """[all | @username | id | reply] — send inline compliment"""
        message = self._msg(message)
        args = self._args_raw(message).strip()
        reply = await message.get_reply_message()

        target_id: int = None
        is_all = False
        name = "ты"
        username = ""
        raw_name = ""
        forced_gender = ""
        # ilike boy|girl|neutral [цель], ilike boys|girls|all
        words = args.split()
        gender_words = {
            "boy": "male", "male": "male", "man": "male",
            "мальчик": "male", "парень": "male", "мужчина": "male",
            "girl": "female", "female": "female", "woman": "female",
            "девочка": "female", "девушка": "female", "женщина": "female",
            "neutral": "neutral", "нейтрально": "neutral",
        }
        all_words = {"boys": "male", "парни": "male", "мальчики": "male",
                     "girls": "female", "девушки": "female",
                     "девочки": "female"}
        if words and words[0].lower() in all_words:
            is_all = True
            forced_gender = all_words[words[0].lower()]
            args = ""
        elif words and words[0].lower() in gender_words:
            forced_gender = gender_words[words[0].lower()]
            args = " ".join(words[1:])

        if args.lower() == "all":
            is_all = True
            args = ""
        elif args:
            target_arg = args.split()[0]
            try:
                lookup = int(target_arg) if target_arg.lstrip("-").isdigit() else target_arg
                entity = await self.client.get_entity(lookup)
                target_id = entity.id
                raw_name = (getattr(entity, "first_name", None)
                            or getattr(entity, "title", None) or "ты")
                username = getattr(entity, "username", "") or ""
                name = html.escape(raw_name)
            except Exception:
                await self._answer(message, self._s("user_not_found"))
                return
        elif reply and reply.sender_id:
            sender = await reply.get_sender()
            if sender is None:
                is_all = True
                target_id = None
                name = "ты"
            else:
                target_id = sender.id
                raw_name = getattr(sender, "first_name", None) or "ты"
                username = getattr(sender, "username", "") or ""
                name = html.escape(raw_name)
        elif message.is_private:
            chat = await message.get_chat()
            target_id = chat.id
            raw_name = getattr(chat, "first_name", None) or "ты"
            username = getattr(chat, "username", "") or ""
            name = html.escape(raw_name)
        else:
            is_all = True

        text = (
            self._s("prompt_all")
            if is_all
            else self._s("prompt_user").format(uid=target_id, name=name)
        )
        gender = self._resolve_gender(
            forced_gender, "" if is_all else raw_name, username)
        if is_all and not forced_gender and self._cfg("gender", "auto") == "auto":
            gender = "neutral"
        session_id = uuid.uuid4().hex[:8]

        await self._send_form(
            message,
            text,
            [
                [{"text": "🥺", "callback": self._on_open,
                  "args": (target_id or 0, session_id, gender)}],
                [{"text": "🚫", "callback": self._on_close,
                  "args": (target_id or 0,)}],
            ],
            ttl=86400,
        )

    @command("cmp",
             doc_ru="[set|add|del|list|export|reset] — управление списком комплиментов",
             doc_en="[set|add|del|list|export|reset] — manage compliments list")
    async def cmd_cmp(self, message):
        """[set|add|del|list|export|reset] — manage compliments list"""
        message = self._msg(message)
        raw = self._args_raw(message).strip()
        parts = raw.split(maxsplit=1)
        sub = parts[0].lower() if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""
        prefix = self._p()

        if not sub:
            await self._send_panel(message)
            return

        if sub in ("reset", "default"):
            self._set_custom_list([])
            await self._answer(
                message,
                self._s("list_reset").format(count=len(DEFAULT_COMPLIMENTS)),
            )
            return

        if sub == "set":
            reply = await message.get_reply_message()
            raw_text = ""
            if rest:
                raw_text = rest
            elif reply and reply.document:
                file_name = (reply.file.name or "").lower()
                if not file_name.endswith(".txt"):
                    await self._answer(message, self._s("not_txt"))
                    return
                data = await reply.download_media(bytes)
                raw_text = data.decode("utf-8", errors="ignore")
            elif reply and reply.text:
                raw_text = reply.text

            lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
            if not lines:
                await self._answer(message, self._s("list_empty"))
                return

            self._set_custom_list(lines)
            await self._answer(
                message,
                self._s("list_updated").format(count=len(lines)),
            )
            return

        if sub == "add":
            reply = await message.get_reply_message()
            source = rest or (reply.text if reply and reply.text else "")
            new_lines = [line.strip() for line in source.splitlines() if line.strip()]
            if not new_lines:
                await self._answer(message, self._s("list_empty"))
                return

            current = self._get_custom_list()
            current.extend(new_lines)
            self._set_custom_list(current)
            await self._answer(
                message,
                self._s("list_added").format(
                    added=len(new_lines),
                    total=len(current),
                ),
            )
            return

        if sub == "del":
            current = self._get_custom_list()
            if not current:
                await self._answer(
                    message,
                    self._s("list_no_custom").format(prefix=prefix),
                )
                return

            if not rest.isdigit():
                await self._answer(
                    message,
                    self._s("invalid_index").format(total=len(current)),
                )
                return

            idx = int(rest)
            if not (1 <= idx <= len(current)):
                await self._answer(
                    message,
                    self._s("invalid_index").format(total=len(current)),
                )
                return

            removed = current.pop(idx - 1)
            self._set_custom_list(current)
            await self._answer(
                message,
                self._s("list_deleted").format(
                    index=idx,
                    line=html.escape(removed),
                ),
            )
            return

        if sub == "list":
            source, items = self._get_active_list()
            header = self._s("list_header").format(
                source=source,
                count=len(items),
            )
            numbered = [f"{i}. {html.escape(line)}" for i, line in enumerate(items, 1)]
            full_text = header + "\n".join(numbered)
            if len(full_text) <= MAX_TEXT_LEN:
                await self._answer(message, full_text)
            else:
                buf = io.BytesIO("\n".join(items).encode("utf-8"))
                buf.name = "compliments.txt"
                await self.client.send_file(
                    message.chat_id,
                    buf,
                    caption=self._s("export_caption").format(
                        source=source,
                        count=len(items),
                    ),
                    parse_mode="html",
                )
                await message.delete()
            return

        if sub == "export":
            source, items = self._get_active_list()
            buf = io.BytesIO("\n".join(items).encode("utf-8"))
            buf.name = "compliments.txt"
            await self.client.send_file(
                message.chat_id,
                buf,
                caption=self._s("export_caption").format(
                    source=source,
                    count=len(items),
                ),
            )
            await message.delete()
            return

        await self._send_panel(message)
