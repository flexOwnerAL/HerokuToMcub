# meta developer: @Scp079Modules && ported to mcub by @rootslop
# License: MIT - You can modify this file but must keep author credit
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/game2048_banner.jpg

# name: Game2048
# author: @Scp079Modules && ported to mcub by @rootslop
# version: 1.1.3
# description: Игра 2048 с лобби, настройками партии и таблицей лидеров (нативный порт под MCUB)
"""
Game2048 — нативный MCUB-fork порт модуля @Scp079Modules.

Лобби: сессию занимает нажавший «Играть» (если в конфиге разрешено
другим), дальше поле кнопками, ходы стрелками, отмена хода, настройки
размера/цели прямо в партии, победа с продолжением в вечном режиме,
таблица лидеров по размерам поля (хранится в db модуля).
Тексты игры — русские, как в оригинале. Премиум-эмодзи в сообщениях
модуля — href-форма, в rich-форме — tg-emoji форма.

Команды (префикс свой, динамический):
  g2048 [размер 3-6] [цель | 0=вечный] — открыть лобби
  g2048top [reset]                     — таблица лидеров / сброс

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import copy
import html
import json
import logging
import random
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import ConfigValue, ModuleConfig, String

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



class _Board2048:
    def __init__(self, size: int = 4, target: int = 2048, endless: bool = False):
        self.size = size
        self.target = target
        self.endless = endless or target <= 0
        self.player_id: Optional[int] = None
        self.player_name: str = ""
        self.score = 0
        self.moves = 0
        self.won = False
        self.won_prompt = False
        self.game_over = False
        self.history: List[Tuple[List[List[int]], int, int]] = []
        self.grid: List[List[int]] = [[0] * size for _ in range(size)]
        self._spawn()
        self._spawn()

    def _spawn(self) -> bool:
        empty = [
            (r, c)
            for r in range(self.size)
            for c in range(self.size)
            if self.grid[r][c] == 0
        ]
        if not empty:
            return False
        r, c = random.choice(empty)
        self.grid[r][c] = 4 if random.random() < 0.1 else 2
        return True

    @staticmethod
    def _compress_and_merge(row: List[int]) -> Tuple[List[int], int]:
        vals = [x for x in row if x != 0]
        merged: List[int] = []
        gained = 0
        i = 0
        while i < len(vals):
            if i + 1 < len(vals) and vals[i] == vals[i + 1]:
                new_val = vals[i] * 2
                merged.append(new_val)
                gained += new_val
                i += 2
            else:
                merged.append(vals[i])
                i += 1
        merged.extend([0] * (len(row) - len(merged)))
        return merged, gained

    def _has_moves(self) -> bool:
        n = self.size
        for r in range(n):
            for c in range(n):
                v = self.grid[r][c]
                if v == 0:
                    return True
                if c + 1 < n and self.grid[r][c + 1] == v:
                    return True
                if r + 1 < n and self.grid[r + 1][c] == v:
                    return True
        return False

    def max_tile(self) -> int:
        return max(max(row) for row in self.grid)

    def move(self, direction: str) -> bool:
        if self.game_over or self.won_prompt:
            return False

        old_grid = copy.deepcopy(self.grid)
        old_score = self.score
        old_moves = self.moves

        n = self.size
        new_grid = [[0] * n for _ in range(n)]
        gained_total = 0

        if direction == "left":
            for r in range(n):
                new_grid[r], g = self._compress_and_merge(self.grid[r])
                gained_total += g
        elif direction == "right":
            for r in range(n):
                rev, g = self._compress_and_merge(self.grid[r][::-1])
                new_grid[r] = rev[::-1]
                gained_total += g
        elif direction == "up":
            for c in range(n):
                col = [self.grid[r][c] for r in range(n)]
                merged, g = self._compress_and_merge(col)
                gained_total += g
                for r in range(n):
                    new_grid[r][c] = merged[r]
        elif direction == "down":
            for c in range(n):
                col = [self.grid[r][c] for r in range(n)][::-1]
                merged, g = self._compress_and_merge(col)
                merged = merged[::-1]
                gained_total += g
                for r in range(n):
                    new_grid[r][c] = merged[r]
        else:
            return False

        if new_grid == old_grid:
            return False

        self.history.append((old_grid, old_score, old_moves))
        if len(self.history) > 5:
            self.history.pop(0)

        self.grid = new_grid
        self.score += gained_total
        self.moves += 1
        self._spawn()

        if not self.endless and not self.won and self.max_tile() >= self.target:
            self.won = True
            self.won_prompt = True

        if not self._has_moves():
            self.game_over = True

        return True

    def undo(self) -> bool:
        if not self.history:
            return False
        self.grid, self.score, self.moves = self.history.pop()
        self.game_over = False
        self.won_prompt = False
        return True



class Game2048(ModuleBase):
    name = "Game2048"
    version = "1.1.2"
    author = "@Scp079Modules && ported to mcub by @rootslop"
    description = {
        "ru": "Игра 2048 с лобби и таблицей лидеров",
        "en": "2048 game with lobby and leaderboard",
    }

    config = ModuleConfig(
        ConfigValue(
            "grid_size", "4",
            description="Размер поля по умолчанию (от 3 до 6 клеток)",
            validator=String(),
        ),
        ConfigValue(
            "win_target", "2048",
            description="Число для победы (0 = вечный режим)",
            validator=String(),
        ),
        ConfigValue(
            "endless_mode", "false",
            description="Вечный режим по умолчанию, true/false (игра не останавливается при достижении цели)",
            validator=String(),
        ),
        ConfigValue(
            "allow_others", "true",
            description="Разрешить другим участникам чата нажимать «Играть» и занимать сессию, true/false",
            validator=String(),
        ),
    )

    _ui_texts = {
        "ru": {'cmd_g2048': '[размер 3-6] [цель | 0=вечный] — Открыть лобби 2048', 'cmd_g2048top': '[reset] — Таблица лидеров 2048'},
        "en": {'cmd_g2048': '[size 3-6] [target | 0=endless] — Start 2048 lobby', 'cmd_g2048top': '[reset] — Show or reset 2048 player leaderboard'},
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._games: Dict[str, _Board2048] = {}
        self._name_cache: Dict[int, str] = {}
        self._owner_id: int = 0
        self._leaderboard: Dict[str, Dict[str, Any]] = {}
        self._lb_save_task: asyncio.Task | None = None

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        data = await self._db_get_json("leaderboard", {})
        self._leaderboard = data if isinstance(data, dict) else {}
        try:
            me = await self.client.get_me()
            self._owner_id = me.id
            owner_name = self._extract_name(me, me.id)
            if owner_name:
                self._name_cache[me.id] = owner_name
        except Exception:
            pass

    async def on_unload(self) -> None:
        if self._lb_save_task and not self._lb_save_task.done():
            self._lb_save_task.cancel()
        await super().on_unload()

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

    # ----- rich forms / buttons (как в FirstComment) -----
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
                "save", "apply", "enable")):
            return "success"
        if "❌" in text and any(w in cb for w in ("toggle", "set_name")):
            return "link"
        if "move" not in cb and (
                any(w in text or w in cb for w in (
                    "назад", "вернуться", "back", "return", "prev",
                    "next", "page")) or any(
                    m in text for m in ("◀", "🔙", "«", "↩"))
                or re.fullmatch(r"[\d\s/]+", text.strip())):
            return "link"
        return "primary"

    def _rich_button(self, label: str, callback, args: tuple = (),
                     style: str | None = None) -> str:
        # Без allow_user: кнопки этих модулей должны нажимать другие юзеры,
        # доступ проверяют сами callback-и по id нажавшего.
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

    @staticmethod
    def _caller_obj(call):
        user = getattr(call, "from_user", None)
        if user is not None:
            return user
        for attr in ("_call", "_query", "callback_query", "event", "query"):
            raw = getattr(call, attr, None)
            if raw is not None:
                user = getattr(raw, "from_user", None)
                if user is not None:
                    return user
        return None

    @classmethod
    def _caller_id_of(cls, call) -> int:
        user = cls._caller_obj(call)
        if isinstance(user, int):
            return user
        if isinstance(user, dict):
            return int(user.get("id", 0) or 0)
        uid = getattr(user, "id", None) if user is not None else None
        if uid is None:
            for attr in ("user_id", "sender_id"):
                uid = getattr(call, attr, None)
                if uid:
                    break
        if not uid:
            for attr in ("_call", "_query", "callback_query", "event", "query"):
                raw = getattr(call, attr, None)
                if raw is not None:
                    uid = getattr(raw, "user_id", None) or getattr(
                        raw, "sender_id", None)
                    if uid:
                        break
        try:
            return int(uid or 0)
        except (TypeError, ValueError):
            return 0


    @staticmethod
    def _is_valid_name(name: str, uid_str: str) -> bool:
        clean = (name or "").strip()
        return bool(clean and clean != uid_str and clean != "Игрок")

    @staticmethod
    def _get_caller_obj(call) -> Any:
        user = getattr(call, "from_user", None)
        if user is not None:
            return user
        for attr in ("_call", "_query", "callback_query"):
            raw = getattr(call, attr, None)
            if raw is not None:
                user = getattr(raw, "from_user", None)
                if user is not None:
                    return user
        return None

    @classmethod
    def _caller_id(cls, call) -> int:
        user = cls._get_caller_obj(call)
        if isinstance(user, int):
            return user
        if isinstance(user, dict):
            return int(user.get("id", 0) or 0)
        uid = getattr(user, "id", None) if user is not None else None
        if uid is None:
            uid = getattr(call, "user_id", 0) or getattr(call, "sender_id", 0)
        return int(uid or 0)

    @staticmethod
    def _extract_name(user_obj: Any, uid: int) -> str:
        if not user_obj or isinstance(user_obj, int):
            return ""
        if isinstance(user_obj, dict):
            first = (user_obj.get("first_name") or "").strip()
            last = (user_obj.get("last_name") or "").strip()
            full = (user_obj.get("full_name") or user_obj.get("title") or "").strip()
            username = (user_obj.get("username") or "").strip()
        else:
            first = (getattr(user_obj, "first_name", None) or "").strip()
            last = (getattr(user_obj, "last_name", None) or "").strip()
            full = (
                getattr(user_obj, "full_name", None)
                or getattr(user_obj, "title", None)
                or ""
            ).strip()
            username = (getattr(user_obj, "username", None) or "").strip()

        name = " ".join(p for p in (first, last) if p).strip()
        if not name:
            name = full
        if not name and username:
            name = f"@{username.lstrip('@')}"
        if not name or name == str(uid):
            return ""
        return name[:32]

    async def _resolve_user_name(
        self, uid: int, user_obj: Any = None, saved_name: str = ""
    ) -> str:
        uid_str = str(uid)
        name = self._extract_name(user_obj, uid)
        if name:
            self._name_cache[uid] = name
            return name

        cached = self._name_cache.get(uid, "")
        if self._is_valid_name(cached, uid_str):
            return cached

        if uid:
            try:
                entity = await self.client.get_entity(uid)
                resolved = self._extract_name(entity, uid)
                if resolved:
                    self._name_cache[uid] = resolved
                    return resolved
            except Exception:
                pass

        if self._is_valid_name(saved_name, uid_str):
            return saved_name.strip()[:32]

        return "Игрок"

    async def _caller_info(self, call) -> Tuple[int, str]:
        uid = self._caller_id(call)
        user_obj = self._get_caller_obj(call)
        saved_name = (self._get_leaderboard().get(str(uid)) or {}).get("name", "")
        name = await self._resolve_user_name(uid, user_obj=user_obj, saved_name=saved_name)
        return uid, name

    def _get_leaderboard(self) -> Dict[str, Dict[str, Any]]:
        return self._leaderboard

    def _save_leaderboard(self, lb: Dict[str, Dict[str, Any]]):
        self._leaderboard = lb
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._lb_save_task and not self._lb_save_task.done():
            return
        self._lb_save_task = loop.create_task(
            self._db_set_json("leaderboard", self._leaderboard))

    def _record_game_start(self, uid: int, name: str):
        lb = self._get_leaderboard()
        key = str(uid)
        entry = lb.get(
            key,
            {
                "name": "",
                "best_score": 0,
                "best_tile": 0,
                "best_size": 4,
                "games": 0,
                "by_size": {},
            },
        )
        if self._is_valid_name(name, key):
            entry["name"] = name
        entry["games"] = int(entry.get("games", 0)) + 1
        lb[key] = entry
        self._save_leaderboard(lb)

    def _update_player_score(self, board: _Board2048) -> int:
        if not board.player_id:
            return board.score
        lb = self._get_leaderboard()
        key = str(board.player_id)
        skey = str(board.size)
        tile = board.max_tile()

        entry = lb.get(
            key,
            {
                "name": "",
                "best_score": 0,
                "best_tile": 0,
                "best_size": board.size,
                "games": 1,
                "by_size": {},
            },
        )

        changed = False
        if self._is_valid_name(board.player_name, key) and entry.get("name") != board.player_name:
            entry["name"] = board.player_name
            changed = True

        by_size = entry.setdefault("by_size", {})
        sz_rec = by_size.get(skey, {"score": 0, "tile": 0})
        if board.score > int(sz_rec.get("score", 0)):
            sz_rec["score"] = board.score
            changed = True
        if tile > int(sz_rec.get("tile", 0)):
            sz_rec["tile"] = tile
            changed = True
        by_size[skey] = sz_rec

        if board.score > int(entry.get("best_score", 0)):
            entry["best_score"] = board.score
            entry["best_size"] = board.size
            changed = True
        if tile > int(entry.get("best_tile", 0)):
            entry["best_tile"] = tile
            changed = True

        if changed or key not in lb:
            lb[key] = entry
            self._save_leaderboard(lb)

        return int(sz_rec["score"])

    def _register_game(self, board: _Board2048) -> str:
        if len(self._games) >= 30:
            self._games.pop(next(iter(self._games)))
        gid = uuid.uuid4().hex[:8]
        self._games[gid] = board
        return gid

    def _render_lobby(self, board: _Board2048) -> str:
        goal_str = "♾ Вечный" if board.endless else f"<code>{board.target}</code>"
        return (
            f"🎮 <b>2048</b>\n"
            f"📐 <b>Поле:</b> <code>{board.size}×{board.size}</code>  |  🎯 <b>Цель:</b> {goal_str}\n\n"
            f"Нажми <b>«▶️ Играть»</b>, чтобы начать партию.\n"
            f"<i>Управлять полем сможет только тот, кто занял сессию.</i>"
        )

    def _lobby_markup(self, gid: str) -> List[List[Dict[str, Any]]]:
        return [
            [{"text": "▶️ Играть", "callback": self._cb_join, "args": (gid,)}],
            [
                {"text": "🏆 Топ игроков", "callback": self._cb_lobby_top, "args": (gid, 0)},
                {"text": "🗑 Удалить", "callback": self._cb_close, "args": (gid,)},
            ],
        ]

    def _render_header(self, board: _Board2048) -> str:
        best = self._update_player_score(board)
        goal_str = "♾ Вечный" if board.endless else f"<code>{board.target}</code>"
        player = html.escape(board.player_name)

        lines = [
            f"🎮 <b>2048</b>  |  👤 <b>{player}</b>  |  <code>{board.size}×{board.size}</code>",
            f"🏆 <b>Счёт:</b> <code>{board.score}</code>  |  <b>Личный рекорд:</b> <code>{best}</code>",
            f"🎯 <b>Цель:</b> {goal_str}  |  <b>Ходов:</b> <code>{board.moves}</code>",
        ]
        if board.won_prompt:
            lines.append(
                f"\n🎉 <b>Победа!</b> Собрана плитка <code>{board.target}</code>. Продолжить в вечном режиме?"
            )
        elif board.game_over:
            lines.append(f"\n💀 <b>Игра окончена.</b> Макс. плитка: <code>{board.max_tile()}</code>")
        return "\n".join(lines)

    def _build_markup(self, gid: str, board: _Board2048) -> List[List[Dict[str, Any]]]:
        rows: List[List[Dict[str, Any]]] = []

        for r in range(board.size):
            row_btns = []
            for c in range(board.size):
                val = board.grid[r][c]
                label = str(val) if val else "·"
                row_btns.append({"text": label, "callback": self._cb_noop, "args": (gid,)})
            rows.append(row_btns)

        if board.won_prompt:
            rows.append(
                [
                    {"text": "♾ Продолжить", "callback": self._cb_continue, "args": (gid,)},
                    {"text": "🔄 Заново", "callback": self._cb_restart, "args": (gid,)},
                ]
            )
            rows.append(
                [
                    {"text": "⚙️ Настройки", "callback": self._cb_settings, "args": (gid,)},
                    {"text": "🗑 Удалить", "callback": self._cb_close, "args": (gid,)},
                ]
            )
            return rows

        rows.append(
            [
                {"text": "↩️", "callback": self._cb_undo, "args": (gid,)},
                {"text": "⬆️", "callback": self._cb_move, "args": (gid, "up")},
                {"text": "⚙️", "callback": self._cb_settings, "args": (gid,)},
            ]
        )
        rows.append(
            [
                {"text": "⬅️", "callback": self._cb_move, "args": (gid, "left")},
                {"text": "⬇️", "callback": self._cb_move, "args": (gid, "down")},
                {"text": "➡️", "callback": self._cb_move, "args": (gid, "right")},
            ]
        )
        rows.append(
            [
                {"text": "🔄 Заново", "callback": self._cb_restart, "args": (gid,)},
                {"text": "🗑 Удалить", "callback": self._cb_close, "args": (gid,)},
            ]
        )
        return rows

    def _build_settings_markup(self, gid: str, board: _Board2048) -> List[List[Dict[str, Any]]]:
        size_row = [
            {
                "text": f"{'✅ ' if board.size == s else ''}{s}×{s}",
                "callback": self._cb_set_size,
                "args": (gid, s),
            }
            for s in (3, 4, 5, 6)
        ]

        def _t_btn(t: int) -> Dict[str, Any]:
            active = (board.endless and t == 0) or (not board.endless and board.target == t)
            lbl = "♾ Вечный" if t == 0 else str(t)
            return {
                "text": f"{'✅ ' if active else ''}{lbl}",
                "callback": self._cb_set_target,
                "args": (gid, t),
            }

        return [
            size_row,
            [_t_btn(t) for t in (512, 1024, 2048)],
            [_t_btn(t) for t in (4096, 8192, 0)],
            [{"text": "« Вернуться к игре", "callback": self._cb_back, "args": (gid,)}],
        ]

    async def _render_top_text(self, size_filter: int = 0) -> str:
        lb = self._get_leaderboard()
        title = (
            "🏆 <b>Топ игроков 2048 (Общий)</b>"
            if size_filter == 0
            else f"🏆 <b>Топ игроков 2048 ({size_filter}×{size_filter})</b>"
        )

        rows: List[Tuple[int, int, int, str, int]] = []
        for uid_str, data in lb.items():
            games = int(data.get("games", 0))
            if size_filter == 0:
                score = int(data.get("best_score", 0))
                tile = int(data.get("best_tile", 0))
                sz = int(data.get("best_size", 4))
            else:
                sz_data = (data.get("by_size") or {}).get(str(size_filter))
                if not sz_data:
                    continue
                score = int(sz_data.get("score", 0))
                tile = int(sz_data.get("tile", 0))
                sz = size_filter
            if score > 0 or games > 0:
                rows.append((score, tile, games, uid_str, sz))

        if not rows:
            return f"{title}\n\n<i>Пока никто не играл в этом режиме.</i>"

        rows.sort(key=lambda x: (x[0], x[1]), reverse=True)
        medals = ("🥇", "🥈", "🥉")
        lines = [title, ""]
        changed = False

        for i, (score, tile, games, uid_str, sz) in enumerate(rows[:10]):
            entry = lb[uid_str]
            saved = (entry.get("name") or "").strip()
            if self._is_valid_name(saved, uid_str):
                name = saved[:32]
            else:
                uid_int = int(uid_str) if uid_str.lstrip("-").isdigit() else 0
                name = await self._resolve_user_name(uid_int, saved_name=saved)
                if self._is_valid_name(name, uid_str):
                    entry["name"] = name
                    changed = True

            pos = medals[i] if i < 3 else f"<b>{i + 1}.</b>"
            sz_tag = f" • {sz}×{sz}" if size_filter == 0 else ""
            lines.append(
                f"{pos} <b>{html.escape(name)}</b> — <code>{score}</code> "
                f"(плитка <code>{tile}</code> • игр: <code>{games}</code>{sz_tag})"
            )

        if changed:
            self._save_leaderboard(lb)

        return "\n".join(lines)

    def _top_markup(self, size_filter: int, gid: Optional[str] = None) -> List[List[Dict[str, Any]]]:
        cb = self._cb_lobby_top if gid else self._cb_top_filter

        def _args(s: int):
            return (gid, s) if gid else (s,)

        row1 = [
            {"text": f"{'✅ ' if size_filter == 0 else ''}Все", "callback": cb, "args": _args(0)},
            {"text": f"{'✅ ' if size_filter == 3 else ''}3×3", "callback": cb, "args": _args(3)},
            {"text": f"{'✅ ' if size_filter == 4 else ''}4×4", "callback": cb, "args": _args(4)},
            {"text": f"{'✅ ' if size_filter == 5 else ''}5×5", "callback": cb, "args": _args(5)},
            {"text": f"{'✅ ' if size_filter == 6 else ''}6×6", "callback": cb, "args": _args(6)},
        ]
        if gid:
            row2 = [{"text": "« Назад в лобби", "callback": self._cb_lobby_back, "args": (gid,)}]
        else:
            row2 = [{"text": "🗑 Удалить", "callback": self._cb_top_close}]
        return [row1, row2]

    async def _require_player(self, call, gid: str) -> Optional[_Board2048]:
        board = self._games.get(gid)
        if not board:
            await self._answer_call(call, f"Сессия игры устарела. Запусти новую: {self._p()}g2048", alert=True)
            return None
        uid = self._caller_id(call)
        if board.player_id != uid:
            await self._answer_call(
                call,
                f"Эту партию играет {board.player_name}. Остальные нажимать не могут.",
                alert=True,
            )
            return None
        return board

    # ---------- Callbacks ----------

    async def _cb_join(self, call, gid: str):
        board = self._games.get(gid)
        if not board:
            return await self._answer_call(call, "Сессия устарела.", alert=True)

        uid = self._caller_id(call)
        if not self._cfg_flag("allow_others", True) and uid != self._owner_id:
            return await self._answer_call(call, "Владелец бота ограничил запуск игры только для себя.", alert=True)

        if board.player_id is not None:
            return await self._answer_call(call, f"Сессию уже занял {board.player_name}.", alert=True)

        board.player_id = uid
        board.player_name = self._extract_name(self._get_caller_obj(call), uid) or "Игрок"
        _, name = await self._caller_info(call)
        board.player_name = name
        self._record_game_start(uid, name)
        await self._edit_call(call, self._render_header(board), self._build_markup(gid, board))

    async def _cb_lobby_top(self, call, gid: str, size_filter: int):
        if gid not in self._games:
            return await self._answer_call(call, "Сессия устарела.", alert=True)
        text = await self._render_top_text(size_filter)
        await self._edit_call(call, text, self._top_markup(size_filter, gid=gid))

    async def _cb_lobby_back(self, call, gid: str):
        board = self._games.get(gid)
        if not board:
            return await self._answer_call(call, "Сессия устарела.", alert=True)
        if board.player_id is not None:
            return await self._edit_call(call, self._render_header(board), self._build_markup(gid, board))
        await self._edit_call(call, self._render_lobby(board), self._lobby_markup(gid))

    async def _cb_noop(self, call, gid: str):
        board = await self._require_player(call, gid)
        if not board:
            return
        await self._answer_call(call, f"Макс. плитка: {board.max_tile()} | Ходов: {board.moves}")

    async def _cb_move(self, call, gid: str, direction: str):
        board = await self._require_player(call, gid)
        if not board:
            return
        if board.game_over:
            return await self._answer_call(call, "Ходов больше нет. Нажми «Заново».", alert=False)
        if not board.move(direction):
            return await self._answer_call(call, "Нет хода в эту сторону", alert=False)
        await self._edit_call(call, self._render_header(board), self._build_markup(gid, board))

    async def _cb_undo(self, call, gid: str):
        board = await self._require_player(call, gid)
        if not board:
            return
        if not board.undo():
            return await self._answer_call(call, "Нечего отменять", alert=False)
        await self._edit_call(call, self._render_header(board), self._build_markup(gid, board))

    async def _cb_continue(self, call, gid: str):
        board = await self._require_player(call, gid)
        if not board:
            return
        board.endless = True
        board.won_prompt = False
        await self._edit_call(call, self._render_header(board), self._build_markup(gid, board))

    async def _cb_restart(self, call, gid: str):
        old = await self._require_player(call, gid)
        if not old:
            return
        board = _Board2048(size=old.size, target=old.target, endless=old.endless)
        board.player_id = old.player_id
        board.player_name = old.player_name
        self._games[gid] = board
        self._record_game_start(board.player_id, board.player_name)
        await self._edit_call(call, self._render_header(board), self._build_markup(gid, board))

    async def _cb_settings(self, call, gid: str):
        board = await self._require_player(call, gid)
        if not board:
            return
        text = (
            f"{EMOJI['settings']} <b>Настройки текущей партии</b>\n\n"
            "• Смена размера поля начнёт новую игру.\n"
            f"• Дефолты и произвольное число для победы задаются в <code>{self._p()}config Game2048</code>."
        )
        await self._edit_call(call, text, self._build_settings_markup(gid, board))

    async def _cb_set_size(self, call, gid: str, size: int):
        old = await self._require_player(call, gid)
        if not old:
            return
        board = _Board2048(size=size, target=old.target, endless=old.endless)
        board.player_id = old.player_id
        board.player_name = old.player_name
        self._games[gid] = board
        self._record_game_start(board.player_id, board.player_name)
        await self._edit_call(call, self._render_header(board), self._build_markup(gid, board))

    async def _cb_set_target(self, call, gid: str, target: int):
        board = await self._require_player(call, gid)
        if not board:
            return
        if target == 0:
            board.endless = True
            board.won_prompt = False
        else:
            board.endless = False
            board.target = target
            board.won = board.max_tile() >= target
            board.won_prompt = False
        await self._edit_call(call, self._render_header(board), self._build_markup(gid, board))

    async def _cb_back(self, call, gid: str):
        board = await self._require_player(call, gid)
        if not board:
            return
        await self._edit_call(call, self._render_header(board), self._build_markup(gid, board))

    async def _cb_close(self, call, gid: str):
        uid = self._caller_id(call)
        if uid != self._owner_id:
            return await self._answer_call(call, "Удалить сообщение может только владелец бота.", alert=True)
        self._games.pop(gid, None)
        try:
            await call.delete()
        except Exception:
            await self._edit_call(call, f"{EMOJI['error']} <b>Игра удалена владельцем.</b>")

    async def _cb_top_filter(self, call, size_filter: int):
        text = await self._render_top_text(size_filter)
        await self._edit_call(call, text, self._top_markup(size_filter))

    async def _cb_top_close(self, call):
        uid = self._caller_id(call)
        if uid != self._owner_id:
            return await self._answer_call(call, "Удалить сообщение может только владелец бота.", alert=True)
        try:
            await call.delete()
        except Exception:
            await self._edit_call(call, f"{EMOJI['error']} <b>Закрыто.</b>")

    # ---------- Commands ----------

    @command("g2048",
             doc_ru="[размер 3-6] [цель | 0=вечный] — Открыть лобби 2048",
             doc_en="[size 3-6] [target | 0=endless] — Start 2048 lobby")
    async def cmd_g2048(self, message):
        """[size 3-6] [target | 0=endless] — Start 2048 lobby"""
        message = self._msg(message)
        args = self._args_raw(message).split()

        size = self._cfg_int("grid_size", 4, 3, 6)
        target = self._cfg_int("win_target", 2048, 0, 131072)
        endless = self._cfg_flag("endless_mode", False) or target == 0

        if len(args) >= 1 and args[0].isdigit():
            val = int(args[0])
            if 3 <= val <= 6:
                size = val
            elif val == 0 or val >= 16:
                target = val
                endless = val == 0

        if len(args) >= 2 and args[1].isdigit():
            val = int(args[1])
            target = val
            endless = val == 0

        board = _Board2048(size=size, target=target, endless=endless)
        gid = self._register_game(board)

        await self._send_form(message, self._render_lobby(board),
                              self._lobby_markup(gid), ttl=86400)

    @command("g2048top",
             doc_ru="[reset] — Таблица лидеров 2048",
             doc_en="[reset] — Show or reset 2048 player leaderboard")
    async def cmd_g2048top(self, message):
        """[reset] — Show or reset 2048 player leaderboard"""
        message = self._msg(message)
        if self._args_raw(message).strip().lower() == "reset":
            self._save_leaderboard({})
            return await self._answer(message, f"{EMOJI['error']} <b>Таблица лидеров 2048 сброшена.</b>")

        text = await self._render_top_text(0)
        await self._send_form(message, text, self._top_markup(0), ttl=86400)
