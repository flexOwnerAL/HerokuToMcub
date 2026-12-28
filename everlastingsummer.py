# meta developer: @H_SunMods && ported to mcub by @rootslop
# meta banner: https://i.ibb.co/LdN9FXjc/logo.webp

# name: EverlastingSummer
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.0.1
# description: Бесконечное лето: пролог визуальной новеллы с сохранениями (нативный порт под MCUB)
"""
EverlastingSummer — нативный MCUB-fork порт модуля @H_SunMods.

Пролог «Бесконечного лета»: сценарий и маршруты грузятся с GitHub
оригинала, диалоги листаются большой кнопкой «ДАЛЕЕ», выборы ведут по веткам,
5 слотов сохранений (state/slots хранятся в db модуля).
Картинка сцены встраивается в rich-форму через rich_media
(<img src="tg://media?id=scene"/> + загрузка файла ботом MCUB,
кэш по URL); если загрузка не удалась — ссылка «Сцена» над текстом.

Команды (префикс свой, динамический):
  bl — запустить пролог (меню игры)

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import copy
import html
import json
import logging
import re
from typing import Any, Dict, List, Optional
from urllib.request import Request, urlopen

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

PROLOGUE_DIALOGS_URL = "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Everlasting_Summer/ddialogs/prologue_only.json"
ROUTES_URL = "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Everlasting_Summer/ddialogs/routes_prologue.json"
MENU_BACKGROUND_URL = "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Everlasting_Summer/images/1920/in_telegram_images/Start_Menu.jpg"
SAVE_BACKGROUND_URL = "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Everlasting_Summer/images/1920/in_telegram_images/Save_Menu.png"

_UI = {
    "menu": "<b>Пролог</b>",
    "disclaimer": (
        "Игра является плодом фантазии её разработчиков\n"
        "и не ставит перед собой цели затронуть или иным\n"
        "образом оскорбить кого-либо по религиозному,расовому,\n"
        "социальному, экономическому или видовому признаку.\n"
        "Также любое ущемление чувства прекрасного, активной\n"
        "гражданской позиции или иных высоких душевных порывов\n"
        "игроков разработчики оставляют на их совести.\n"
        "Совпадения героев с вашими реальными (и воображаемыми)\n"
        "знакомыми,соседями,коллегами, тульпами считать случайным.\n"
        "Все героини достигли восемнадцатилетнего возраста,\n"
        "и они дали письменное согласие на участие в игре\n"
        "(выписка из истории болезни сценариста предоставляется по требованию).\n"
        "При разработке не пострадало ни одного маскота, животного или человека. Приятной игры!"
    ),
    "bad": f"{EMOJI['error']} <b>Не удалось загрузить сценарий</b>",
    "end": "<b>{}</b>",
    "save_header": "<b>Сохранения</b>",
    "load_header": "<b>Загрузить игру</b>",
    "default_route_question": "<b>Что выберете?</b>",
    "or_game": "Игра",
    "or_character": "Персонаж",
    "cutscene_text": EMOJI["sparkle"],
    "opening_title": "<b>Опенинг</b>",
    "opening_next": "Пропустить опенинг",
    "saved": "игра сохранена в слот № {}",
    "loaded": "Сохранение № {} загружено",
    "empty": "Слот {} пуст",
    "rewrite": "Слот {} уже занят. Перезаписать?",
}


class EverlastingSummer(ModuleBase):
    name = "EverlastingSummer"
    version = "1.0.1"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Бесконечное лето: пролог визуальной новеллы с сохранениями",
        "en": "Everlasting Summer: visual novel prologue with save slots",
    }

    config = ModuleConfig(
        ConfigValue(
            "cut_speed", "3",
            description="Длительность катсцены в секундах, если в сценарии не указана своя",
            validator=String(),
        ),
    )

    strings = {
        "ru": {"cmd_bl": "Запустить ваше бесконечное лето, нууу точнее пока что его пролог"},
        "en": {"cmd_bl": "Start your Everlasting Summer, well, its prologue for now"},
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.dialogs_url = PROLOGUE_DIALOGS_URL
        self.routes_url = ROUTES_URL
        self.menu_image = MENU_BACKGROUND_URL
        self.save_image = SAVE_BACKGROUND_URL
        self.dialogs_data: Optional[Dict[str, Any]] = None
        self.routes_data: Optional[Dict[str, Any]] = None
        self.label_index: Dict[str, Any] = {}
        self._state: Dict[str, Any] = self._default_state()
        self._slots: Dict[str, Any] = {}
        # url сцены -> rich_files (InputRichFilePhoto), чтобы не
        # перезагружать картинку на каждой реплике той же сцены.
        self._scene_files: Dict[str, Any] = {}

    @staticmethod
    def _default_state() -> Dict[str, Any]:
        return {"mode": "menu", "chapter": "prologue", "idx": 0,
                "pending": None, "scene": {}, "vars": {}}

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        state = await self._db_get_json("state", {})
        if isinstance(state, dict) and state:
            self._state = {**self._default_state(), **state}
        slots = await self._db_get_json("slots", {})
        self._slots = slots if isinstance(slots, dict) else {}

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
        table = self.strings.get(lang) or {}
        if key in table:
            return table[key]
        for fallback in ("ru", "en"):
            table = self.strings.get(fallback) or {}
            if key in table:
                return table[key]
        return key

    @staticmethod
    def _msg(event):
        return getattr(event, "message", event)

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
                "удалить", "закрыть", "сброс", "заново", "остановить",
                "очистить", "отмена", "delete", "close", "reset",
                "restart", "stop", "clear", "cancel", "remove")) or any(
                m in text for m in ("🗑", "✖", "🚫")):
            return "danger"
        if "✅" in text or any(w in text or w in cb for w in (
                "играть", "продолжить", "подтверд", "сохранить",
                "применить", "включить", "начать", "play", "continue",
                "confirm", "save", "apply", "enable")):
            return "success"
        if any(w in text or w in cb for w in (
                "назад", "вернуться", "back", "return", "prev",
                "next", "page")) or any(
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

    def _rich_html(self, text: str, rows=None, photo: bool = False) -> str:
        parts = []
        if photo:
            parts.append('<img src="tg://media?id=scene"/>')
        parts.append(f"<p>{self._richify(text)}</p>")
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

    async def _prepare_scene(self, rich_html: str, photo_url: str):
        """(html, rich_files) с картинкой сцены или None.

        Голый <img src="tg://photo?id=..."> без приложенного файла
        Telegram не показывает: файл надо загрузить ботом MCUB и
        передать в rich_files. Это делает InlineManager
        (_normalize_rich_media_for_form: скачивает URL, грузит ботом,
        переписывает tg://media -> tg://photo). Результат кэшируем
        по URL и переиспользуем в правках формы.
        """
        cached = self._scene_files.get(photo_url)
        if cached:
            return (rich_html.replace("tg://media?id=scene",
                                      "tg://photo?id=scene"), cached)
        normalize = getattr(self.subinline,
                            "_normalize_rich_media_for_form", None)
        if normalize is None:
            return None
        try:
            html_out, files = await normalize(
                {"scene": photo_url}, None, rich_text=rich_html)
        except Exception as e:
            logger.warning("%s: scene upload failed: %s", self.name, e)
            return None
        if not files:
            return None
        self._scene_files[photo_url] = files
        return html_out, files

    @staticmethod
    def _scene_link_text(text: str, photo_url) -> str:
        if not photo_url:
            return text
        return (f'{EMOJI["link"]} <a href="'
                f'{html.escape(str(photo_url), quote=True)}">Сцена</a>\n{text}')

    async def _send_form(self, event, text: str, rows=None,
                         ttl: int = 3600, photo=None) -> bool:
        chat_id = getattr(event, "chat_id", None) or getattr(
            self._msg(event), "chat_id", None)
        rich_form = getattr(self.subinline, "rich_form", None)
        if rich_form is not None and chat_id:
            attempts = []
            if photo:
                prepared = await self._prepare_scene(
                    self._rich_html(text, rows, photo=True), photo)
                if prepared:
                    attempts.append({"html": prepared[0],
                                     "files": prepared[1]})
                # Публичный путь rich_media, если приватного нет/упал.
                attempts.append({
                    "html": self._rich_html(text, rows, photo=True),
                    "rich_media": {"scene": photo}})
            attempts.append({
                "html": self._rich_html(
                    self._scene_link_text(text, photo), rows)})
            for attempt in attempts:
                try:
                    kwargs = {"ttl": ttl}
                    if attempt.get("files"):
                        kwargs["files"] = attempt["files"]
                    if attempt.get("rich_media"):
                        kwargs["rich_media"] = attempt["rich_media"]
                    success, _msg = await rich_form(
                        chat_id, attempt["html"], **kwargs)
                    if success:
                        try:
                            await self._msg(event).delete()
                        except Exception:
                            pass
                        return True
                except Exception as e:
                    logger.warning("%s: rich form failed: %s", self.name, e)
                    if photo:
                        self._scene_files.pop(photo, None)
        await self._answer(event, self._scene_link_text(text, photo))
        return False

    async def _edit_call(self, call, text: str, rows=None,
                         photo=None) -> bool:
        attempts = []
        if photo:
            prepared = await self._prepare_scene(
                self._rich_html(text, rows, photo=True), photo)
            if prepared:
                attempts.append((prepared[0], prepared[1]))
        attempts.append((
            self._rich_html(self._scene_link_text(text, photo), rows), None))
        for rich_html, files in attempts:
            kwargs = {"html": rich_html}
            if files:
                kwargs["files"] = files
            try:
                edit_rich = getattr(call, "edit_rich", None)
                if edit_rich is not None:
                    await edit_rich(**kwargs)
                    return True
            except Exception as e:
                if "MessageNotModified" in type(e).__name__:
                    return True
                logger.warning("%s: panel edit failed: %s", self.name, e)
            try:
                from core.lib.types.inline_message import InlineMessage
                await InlineMessage.from_event(
                    call, kernel=self.kernel).edit_rich(**kwargs)
                return True
            except Exception as e:
                if "MessageNotModified" in type(e).__name__:
                    return True
                logger.warning(
                    "%s: panel edit fallback failed: %s", self.name, e)
            if photo and files:
                # Кэш мог протухнуть (file_reference) — следующий
                # показ сцены загрузит картинку заново.
                self._scene_files.pop(photo, None)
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

    # ---------- scenario data ----------
    async def json_load(self, url: str):
        last_error = None
        for i in range(3):
            try:
                def run():
                    req = Request(url, headers={"User-Agent": "Mozilla/5.0 HSunMods"})
                    with urlopen(req, timeout=60) as x:
                        return json.loads(x.read().decode("utf-8"))
                return await asyncio.to_thread(run)
            except Exception as e:
                last_error = e
                if i < 2:
                    await asyncio.sleep(1.5 * (i + 1))
        raise last_error

    async def load_data(self, force: bool = False) -> bool:
        if self.dialogs_data is not None and self.routes_data is not None and not force:
            return True
        try:
            dialogs = await self.json_load(self.dialogs_url)
            routes = await self.json_load(self.routes_url)
        except Exception:
            return False
        prologue_nodes = dialogs.get("prologue") if isinstance(dialogs, dict) else None
        if not isinstance(prologue_nodes, list):
            return False
        self.dialogs_data = {"prologue": prologue_nodes}
        self.routes_data = routes if isinstance(routes, dict) else {}
        self.label_index = {}
        for node_index, node in enumerate(prologue_nodes):
            if isinstance(node, dict) and node.get("type") == "label":
                self.label_index[node.get("name")] = ("prologue", node_index)
        return True

    # ---------- state ----------
    def state_get(self) -> Dict[str, Any]:
        return self._state

    async def state_set(self, state_data: Dict[str, Any]) -> None:
        self._state = state_data
        await self._db_set_json("state", state_data)

    def slots_get(self) -> Dict[str, Any]:
        return self._slots

    async def slots_set(self, slots_data: Dict[str, Any]) -> None:
        self._slots = slots_data
        await self._db_set_json("slots", slots_data)

    # ---------- UI ----------
    async def ui(self, target, text, kb=None, photo=None, is_call=False):
        # Картинка сцены встраивается в rich-форму (rich_media);
        # ссылка «Сцена» осталась только фолбэком внутри send/edit.
        if is_call:
            await self._edit_call(target, text, kb, photo=photo)
        else:
            await self._send_form(target, text, kb, ttl=86400, photo=photo)

    def menu_kb(self):
        return [
            [{"text": "▶️  НАЧАТЬ ПРОЛОГ  ▶️", "callback": self._cb_new_game,
              "style": "success"}],
            [{"text": "💾  Сохранения", "callback": self._cb_save_menu,
              "args": ("load",), "style": "primary"}],
            [{"text": "📜  Дисклеймер", "callback": self._cb_disclaimer,
              "style": "link"}],
        ]

    def start_kb(self):
        # Одна большая кнопка на всю ширину — по маленькой стрелочке
        # пальцем не попасть.
        return [
            [{"text": "▶️▶️▶️   ДАЛЕЕ   ▶️▶️▶️",
              "callback": self._cb_next_step, "style": "success"}],
            [{"text": "💾  Сохранить", "callback": self._cb_save_menu,
              "args": ("save",), "style": "primary"},
             {"text": "🏠  Меню", "callback": self._cb_menu,
              "style": "link"}],
        ]

    def save_kb(self, mode: str):
        slots = self.slots_get()
        buttons = []
        for i in range(1, 6):
            occupied = str(i) in slots
            buttons.append({
                "text": f"{'✅' if occupied else '💾'}  Слот {i}",
                "callback": self._cb_save_action, "args": (mode, i),
                "style": "success" if occupied else "primary"})
        return [buttons[:3], buttons[3:] + [
            {"text": "⬅️  Назад", "callback": self._cb_back_from_saves,
             "style": "link"}]]

    def choice_kb(self, route_id: str):
        opts = (self.routes_data or {}).get(route_id, {}).get("options", {})
        rows = [[{"text": f"👉  {txt}", "callback": self._cb_pick_option,
                  "args": (route_id, i), "style": "primary"}]
                for i, txt in enumerate(opts.keys())]
        rows.append([{"text": "💾  Сохранить", "callback": self._cb_save_menu,
                      "args": ("save",), "style": "success"},
                     {"text": "🏠  Меню", "callback": self._cb_menu,
                      "style": "link"}])
        return rows

    def opening_kb(self):
        return [[{"text": f"⏭  {_UI['opening_next']}  ⏭",
                  "callback": self._cb_opening_done, "style": "success"}]]

    @staticmethod
    def state_preservation(state_data):
        return {
            "chapter": state_data.get("chapter"),
            "idx": state_data.get("idx", 0),
            "part": state_data.get("part", 0),
            "pending": copy.deepcopy(state_data.get("pending")),
            "scene": copy.deepcopy(state_data.get("scene")),
            "vars": copy.deepcopy(state_data.get("vars", {})),
            "mode": "play",
        }

    @staticmethod
    def scene_photo(state_data):
        u = (state_data.get("scene") or {}).get("raw_url")
        return u if isinstance(u, str) else None

    @staticmethod
    def wait_text(t: str):
        return [x.strip() for x in str(t).split("{w}") if x.strip()] or [str(t)]

    def render_dialogs(self, state_data):
        pending = state_data.get("pending") or {}
        if pending.get("type") == "dialogue":
            who = (pending.get("character") or pending.get("char_id")
                   or _UI["or_character"]).strip()
            txt = " ".join(pending.get("parts", [])[: pending.get("part", 1)])
            return (f"<b>{html.escape(who)}:</b>\n"
                    f"<blockquote>{html.escape(txt)}</blockquote>")
        if pending.get("type") == "narration":
            txt = " ".join(pending.get("parts", [])[: pending.get("part", 1)])
            return html.escape(txt)
        return ""

    def is_ending_label(self, name: str):
        return name in (self.routes_data or {}).get("endings", {}).get("labels", [])

    async def go(self, call, state_data):
        cut_speed = self._cfg_float("cut_speed", 3.0)
        while True:
            chapter_nodes = (self.dialogs_data or {}).get("prologue", [])
            node_index = state_data.get("idx", 0)
            if node_index >= len(chapter_nodes):
                ending_name = (self.routes_data or {}).get(
                    "endings", {}).get("fallback", "main_bad_ending")
                state_data["mode"] = "ended"
                state_data["ending"] = ending_name
                await self.state_set(state_data)
                await self.ui(call, _UI["end"].format(html.escape(str(ending_name))),
                              self.menu_kb(), self.scene_photo(state_data),
                              is_call=True)
                return

            node = chapter_nodes[node_index]
            node_type = node.get("type") if isinstance(node, dict) else None

            if node_type == "label" and node.get("kind") != "opening":
                if self.is_ending_label(node.get("name")):
                    state_data["mode"] = "ended"
                    state_data["ending"] = node.get("name")
                    await self.state_set(state_data)
                    await self.ui(
                        call, _UI["end"].format(html.escape(str(node.get("name")))),
                        self.menu_kb(), self.scene_photo(state_data), is_call=True)
                    return
                state_data["idx"] = node_index + 1
                continue

            if node_type == "jump":
                jump_target = self.label_index.get(node.get("label"))
                if jump_target:
                    state_data["chapter"], state_data["idx"] = jump_target
                else:
                    state_data["idx"] = node_index + 1
                continue

            if node_type == "scene":
                state_data["scene"] = {
                    "raw_url": node.get("raw_url"),
                    "location": node.get("location"),
                    "action": node.get("action"),
                    "kind": node.get("kind"),
                    "name": node.get("name"),
                }
                state_data["idx"] = node_index + 1
                next_node = (chapter_nodes[state_data["idx"]]
                             if state_data["idx"] < len(chapter_nodes) else None)
                if isinstance(next_node, dict) and next_node.get("type") == "scene":
                    duration = node.get("duration")
                    try:
                        delay = float(duration) if duration is not None else cut_speed
                    except (TypeError, ValueError):
                        delay = 0.0
                    delay = max(0.0, delay)
                    await self.state_set(state_data)
                    await self.ui(call, _UI["cutscene_text"], None,
                                  self.scene_photo(state_data), is_call=True)
                    if delay > 0:
                        await asyncio.sleep(delay)
                    continue
                continue

            if node_type in ("dialogue", "narration"):
                state_data["pending"] = {
                    "type": node_type,
                    "parts": self.wait_text(node.get("text", "")),
                    "part": 1,
                    "char_id": node.get("char_id"),
                    "character": node.get("character"),
                }
                state_data["mode"] = "play"
                await self.state_set(state_data)
                await self.ui(call, self.render_dialogs(state_data),
                              self.start_kb(), self.scene_photo(state_data),
                              is_call=True)
                return

            if node_type == "route":
                route_id = node.get("id")
                question = ((self.routes_data or {}).get(route_id, {}).get("question")
                            or _UI["default_route_question"])
                state_data["pending"] = {"type": "route", "id": route_id}
                state_data["mode"] = "play"
                await self.state_set(state_data)
                await self.ui(call, question, self.choice_kb(route_id),
                              self.scene_photo(state_data), is_call=True)
                return

            if node_type == "opening" or (
                    node_type == "label" and node.get("kind") == "opening"):
                state_data["scene"] = {
                    "raw_url": node.get("raw_url"),
                    "location": node.get("location"),
                    "action": node.get("action"),
                    "kind": node.get("kind") or "opening",
                    "name": node.get("name") or "opening",
                }
                state_data["pending"] = {"type": "opening"}
                state_data["mode"] = "play"
                state_data["idx"] = node_index + 1
                await self.state_set(state_data)
                await self.ui(call, _UI["opening_title"], self.opening_kb(),
                              self.scene_photo(state_data), is_call=True)
                return

            state_data["idx"] = node_index + 1

    # ---------- callbacks ----------
    async def _cb_menu(self, call):
        state = self.state_get()
        state["mode"] = "menu"
        state["pending"] = None
        await self.state_set(state)
        await self.ui(call, _UI["menu"], self.menu_kb(), self.menu_image,
                      is_call=True)

    async def _cb_disclaimer(self, call):
        await self.ui(call, _UI["disclaimer"],
                      [[{"text": "⬅️  Назад в меню", "callback": self._cb_menu,
                         "style": "primary"}]],
                      self.menu_image, is_call=True)

    async def _cb_new_game(self, call):
        if not await self.load_data():
            await self._answer_call(
                call, "Не удалось загрузить сценарий", alert=True)
            return
        state = self.state_get()
        state.update({"chapter": "prologue", "idx": 0, "part": 0,
                      "pending": None, "scene": {}, "vars": {},
                      "mode": "play"})
        await self.state_set(state)
        await self.go(call, state)

    async def _cb_next_step(self, call):
        if not await self.load_data():
            await self._answer_call(
                call, "Не удалось загрузить сценарий", alert=True)
            return
        state = self.state_get()
        pending = state.get("pending") or {}
        if pending.get("type") == "opening":
            await self._cb_menu(call)
            return
        if pending.get("type") in ("dialogue", "narration"):
            if pending.get("part", 1) < len(pending.get("parts", [])):
                pending["part"] += 1
                state["pending"] = pending
                await self.state_set(state)
                await self.ui(call, self.render_dialogs(state), self.start_kb(),
                              self.scene_photo(state), is_call=True)
                return
            state["idx"] = state.get("idx", 0) + 1
            state["pending"] = None
            await self.state_set(state)
            await self.go(call, state)
            return
        await self.go(call, state)

    async def _cb_opening_done(self, call):
        state = self.state_get()
        state["pending"] = None
        state["mode"] = "menu"
        await self.state_set(state)
        await self._cb_menu(call)

    async def _cb_pick_option(self, call, route_id: str, option_index: int):
        if not await self.load_data():
            await self._answer_call(
                call, "Не удалось загрузить сценарий", alert=True)
            return
        state = self.state_get()
        items = list(((self.routes_data or {}).get(route_id, {})
                      .get("options") or {}).items())
        if option_index < 0 or option_index >= len(items):
            return
        _, option_data = items[option_index]
        jump_label = (option_data or {}).get("jump")
        if jump_label and jump_label in self.label_index:
            state["chapter"], state["idx"] = self.label_index[jump_label]
        else:
            state["idx"] = state.get("idx", 0) + 1
        state["pending"] = None
        await self.state_set(state)
        await self.go(call, state)

    async def _cb_save_menu(self, call, mode: str):
        state = self.state_get()
        state["slots_from_menu"] = state.get("mode") == "menu"
        state["mode"] = "slots"
        await self.state_set(state)
        title = _UI["save_header"] if mode == "save" else _UI["load_header"]
        await self.ui(call, title, self.save_kb(mode), self.save_image,
                      is_call=True)

    async def _cb_back_from_saves(self, call):
        state = self.state_get()
        if state.get("slots_from_menu"):
            state["slots_from_menu"] = False
            state["mode"] = "menu"
            state["pending"] = None
            await self.state_set(state)
            await self._cb_menu(call)
            return
        if state.get("chapter") and state.get("mode") != "menu":
            if not await self.load_data():
                await self._answer_call(
                    call, "Не удалось загрузить сценарий", alert=True)
                return
            state["mode"] = "play"
            await self.state_set(state)
            pending = state.get("pending") or {}
            if pending.get("type") == "route":
                route_id = pending.get("id")
                question = ((self.routes_data or {}).get(route_id, {})
                            .get("question") or _UI["default_route_question"])
                await self.ui(call, question, self.choice_kb(route_id),
                              self.scene_photo(state), is_call=True)
                return
            await self.ui(call, self.render_dialogs(state) or _UI["or_game"],
                          self.start_kb(), self.scene_photo(state), is_call=True)
            return
        await self._cb_menu(call)

    async def _cb_save_action(self, call, mode: str, n: int):
        slots = self.slots_get()
        state = self.state_get()
        slot_key = str(n)
        if mode == "save":
            if slot_key in slots:
                state["mode"] = "ask_rewrite"
                await self.state_set(state)
                kb = [
                    [{"text": "✅  Да, перезаписать",
                      "callback": self._cb_rewrite_true,
                      "args": (n,), "style": "success"}],
                    [{"text": "✖️  Нет, не перезаписывать",
                      "callback": self._cb_save_menu,
                      "args": ("save",), "style": "danger"}],
                    [{"text": "⬅️  Назад",
                      "callback": self._cb_back_from_saves,
                      "style": "link"}],
                ]
                await self.ui(call, _UI["rewrite"].format(n), kb,
                              self.save_image, is_call=True)
                return
            slots[slot_key] = self.state_preservation(state)
            await self.slots_set(slots)
            await self._answer_call(call, _UI["saved"].format(n), alert=True)
            await self._cb_save_menu(call, "save")
            return
        if slot_key not in slots:
            await self._answer_call(call, _UI["empty"].format(n), alert=True)
            return
        if not await self.load_data():
            await self._answer_call(
                call, "Не удалось загрузить сценарий", alert=True)
            return
        loaded_state = copy.deepcopy(slots[slot_key])
        await self.state_set(loaded_state)
        await self._answer_call(call, _UI["loaded"].format(n), alert=True)
        await self.go(call, loaded_state)

    async def _cb_rewrite_true(self, call, n: int):
        slots = self.slots_get()
        state = self.state_get()
        slots[str(n)] = self.state_preservation(state)
        await self.slots_set(slots)
        await self._answer_call(call, _UI["saved"].format(n), alert=True)
        await self._cb_save_menu(call, "save")

    # ---------- commands ----------
    @command("bl",
             doc_ru="Запустить ваше бесконечное лето, нууу точнее пока что его пролог",
             doc_en="Start your Everlasting Summer, well, its prologue for now")
    async def cmd_bl(self, message):
        """Start your Everlasting Summer, well, its prologue for now"""
        message = self._msg(message)
        if not await self.load_data():
            await self._answer(message, _UI["bad"])
            return
        await self.ui(message, _UI["menu"], self.menu_kb(), self.menu_image)
