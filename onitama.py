# requires: pillow requests
# meta developer: @H_SunMods && ported to mcub by @rootslop
# meta banner: https://r2.fakecrime.bio/uploads/00b416c7-4987-4eed-a314-497c159b5403.jpg
# meta pic: https://r2.fakecrime.bio/uploads/00b416c7-4987-4eed-a314-497c159b5403.jpg
# meta fhsdesc: mini-game, game, onitama, strategy, sunnex
# meta tags: mini-game, game, onitama, strategy, sunnex

# name: Onitama
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Мини-игра Онитама для двоих, поле 5×5, карты ходов и баннер партии (нативный порт под MCUB)
"""
Onitama — нативный MCUB-fork порт модуля @H_SunMods.

Игра для двоих на поле 5×5: приглашение кнопками, случайные цвета,
16 карт ходов оригинала, запасная карта, выбор карты -> фигуры -> клетки,
подсветка легальных ходов, победа захватом короля или заходом в храм.
Баннер партии рисуется PIL как в оригинале и отправляется фото-сообщением
(при ходе старое фото заменяется новым: rich-форма MCUB фото не редактирует).

Команды (префикс свой, динамический):
  ot [ответ/@username/id] — пригласить в игру
  othelp                  — правила (ссылка на гайд автора)

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import io
import logging
import random
import re
from typing import Any, Dict, Optional

from core.lib.loader.module_base import ModuleBase, command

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

# --- карты ходов оригинала: 1 = фигура, 2 = клетка хода ---
_CARDS_RAW = {
    "tiger": [[0, 0, 2, 0, 0], [0, 0, 0, 0, 0], [0, 0, 1, 0, 0],
              [0, 0, 2, 0, 0], [0, 0, 0, 0, 0]],
    "crab": [[0, 0, 0, 0, 0], [0, 0, 2, 0, 0], [2, 0, 1, 0, 2],
             [0, 0, 0, 0, 0], [0, 0, 0, 0, 0]],
    "monkey": [[0, 0, 0, 0, 0], [0, 2, 0, 2, 0], [0, 0, 1, 0, 0],
               [0, 2, 0, 2, 0], [0, 0, 0, 0, 0]],
    "crane": [[0, 0, 0, 0, 0], [0, 0, 2, 0, 0], [0, 0, 1, 0, 0],
              [0, 2, 0, 2, 0], [0, 0, 0, 0, 0]],
    "dragon": [[0, 0, 0, 0, 0], [2, 0, 0, 0, 2], [0, 0, 1, 0, 0],
               [0, 2, 0, 2, 0], [0, 0, 0, 0, 0]],
    "elephant": [[0, 0, 0, 0, 0], [0, 2, 0, 2, 0], [0, 2, 1, 2, 0],
                 [0, 0, 0, 0, 0], [0, 0, 0, 0, 0]],
    "mantis": [[0, 0, 0, 0, 0], [0, 2, 0, 2, 0], [0, 0, 1, 0, 0],
               [0, 0, 2, 0, 0], [0, 0, 0, 0, 0]],
    "boar": [[0, 0, 0, 0, 0], [0, 0, 2, 0, 0], [0, 2, 1, 2, 0],
             [0, 0, 0, 0, 0], [0, 0, 0, 0, 0]],
    "frog": [[0, 0, 0, 0, 0], [0, 2, 0, 0, 0], [2, 0, 1, 0, 0],
             [0, 0, 0, 2, 0], [0, 0, 0, 0, 0]],
    "goose": [[0, 0, 0, 0, 0], [0, 2, 0, 0, 0], [0, 2, 1, 2, 0],
              [0, 0, 0, 2, 0], [0, 0, 0, 0, 0]],
    "horse": [[0, 0, 0, 0, 0], [0, 0, 2, 0, 0], [0, 2, 1, 0, 0],
              [0, 0, 2, 0, 0], [0, 0, 0, 0, 0]],
    "eel": [[0, 0, 0, 0, 0], [0, 2, 0, 0, 0], [0, 0, 1, 2, 0],
            [0, 2, 0, 0, 0], [0, 0, 0, 0, 0]],
    "rabbit": [[0, 0, 0, 0, 0], [0, 0, 0, 2, 0], [0, 0, 1, 0, 2],
               [0, 2, 0, 0, 0], [0, 0, 0, 0, 0]],
    "rooster": [[0, 0, 0, 0, 0], [0, 0, 0, 2, 0], [0, 2, 1, 2, 0],
                [0, 2, 0, 0, 0], [0, 0, 0, 0, 0]],
    "ox": [[0, 0, 0, 0, 0], [0, 0, 2, 0, 0], [0, 0, 1, 2, 0],
           [0, 0, 2, 0, 0], [0, 0, 0, 0, 0]],
    "cobra": [[0, 0, 0, 0, 0], [0, 0, 0, 2, 0], [0, 2, 1, 0, 0],
              [0, 0, 0, 2, 0], [0, 0, 0, 0, 0]],
}
_CARD_NAMES = list(_CARDS_RAW)

# --- геометрия баннера из макета автора (как в оригинале) ---
_MAKET_SIZE = (1746, 1203)
_BG_COLOR = (112, 150, 37, 255)
_CARD_BG_COLOR = (178, 239, 58, 255)
_BLOCKS_COLORS = {0: (43, 183, 90, 255), 1: (255, 170, 146, 255),
                  2: (255, 107, 64, 255)}
_CARD_BORDER = (146, 255, 105, 255)
_CARD_MARGIN = 18
_CARD_BLOCK = 50
_WHITE_CARD_BOXES = [(383, 257, 668, 542), (724, 257, 1009, 542)]
_BLACK_CARD_BOXES = [(383, 661, 668, 946), (724, 661, 1009, 946)]
_SPARE_CARD_BOX = (1205, 459, 1490, 744)
_WHITE_KING_POS = (632, 50)
_BLACK_KING_POS = (632, 1026)
_EMJ_SIZE = (127, 127)

_IMAGE_CACHE: Dict[str, Optional[bytes]] = {}


def _dl_img(url: str) -> Optional[bytes]:
    if not url:
        return None
    if url in _IMAGE_CACHE:
        return _IMAGE_CACHE[url]
    data = None
    try:
        import requests  # лениво: модуль грузится без requests
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        data = response.content
    except Exception:
        try:
            import urllib.request
            with urllib.request.urlopen(url, timeout=10) as resp:
                data = resp.read()
        except Exception:
            data = None
    _IMAGE_CACHE[url] = data
    return data


def _init_board():
    board = [[None for _ in range(5)] for _ in range(5)]
    for column in range(5):
        piece_type = "king" if column == 2 else "pawn"
        board[0][column] = {"color": True, "type": piece_type}
        board[4][column] = {"color": False, "type": piece_type}
    return board


def _skin(cell) -> str:
    if cell is None:
        return "⠀"
    if cell["color"] is True:
        return "🤴🏻" if cell["type"] == "king" else "👶🏻"
    return "🤴🏿" if cell["type"] == "king" else "👶🏿"


class _Game:
    def __init__(self, white_player: dict, black_player: dict):
        self.players = {True: white_player, False: black_player}
        self.board = _init_board()
        sample = random.sample(_CARD_NAMES, 5)
        self.hands = {True: [sample[0], sample[1]],
                      False: [sample[2], sample[3]]}
        self.spare_card = sample[4]
        self.turn = random.choice((True, False))
        self.selected_card = None
        self.selected_piece = None
        self.finished = False
        self.winner = None
        self.photo_msg = None  # сообщение с баннером партии

    def move_offsets(self, card_name: str, color: bool):
        matrix = _CARDS_RAW[card_name]
        offsets = []
        for row in range(5):
            for column in range(5):
                if matrix[row][column] == 2:
                    d_row, d_column = row - 2, column - 2
                    if color is True:
                        d_row, d_column = -d_row, -d_column
                    offsets.append((d_row, d_column))
        return offsets

    def approved_moves(self, row: int, column: int, card_name: str, color: bool):
        moves = []
        for d_row, d_column in self.move_offsets(card_name, color):
            to_row, to_column = row + d_row, column + d_column
            if not (0 <= to_row <= 4 and 0 <= to_column <= 4):
                continue
            cell = self.board[to_row][to_column]
            if cell is None or cell["color"] != color:
                moves.append((to_row, to_column))
        return moves

    def done_move(self, from_row, from_column, to_row, to_column):
        piece = self.board[from_row][from_column]
        self.board[from_row][from_column] = None
        self.board[to_row][to_column] = piece
        hand = self.hands[self.turn]
        played = self.selected_card
        hand[hand.index(played)] = self.spare_card
        self.spare_card = played

    def check_winner(self):
        for color in (True, False):
            alive = any(
                cell and cell["color"] != color and cell["type"] == "king"
                for row in self.board for cell in row)
            if not alive:
                return color
        cell = self.board[4][2]
        if cell and cell["color"] is True and cell["type"] == "king":
            return True
        cell = self.board[0][2]
        if cell and cell["color"] is False and cell["type"] == "king":
            return False
        return None


class Onitama(ModuleBase):
    name = "Onitama"
    version = "1.0.1"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Мини-игра Онитама для двоих, поле 5×5",
        "en": "Onitama two-player mini-game on a 5x5 board",
    }

    _ui_texts = {
        "ru": {
            "cmd_ot": "[ответ/@username/id] — начать игру в Онитаму",
            "cmd_othelp": "Показать правила игры",
        },
        "en": {
            "cmd_ot": "[reply/@username/id] — start an Onitama game",
            "cmd_othelp": "Show game rules",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    _UI = {
        "invite_msg": "<b>{owner_name}</b> приглашает тебя сыграть в Онитаму!\nПринять вызов?",
        "accept_button": "Принять",
        "decline_button": "Отклонить",
        "othelp_btn": "Перейти",
        "cant_accept_own": "Сам с собой что ли играть собрался? Давай уж в другой раз",
        "not_for_u": "Это приглашение не для тебя",
        "invite_cancelled": "Приглашение отменено",
        "invite_declined": "Приглашение отклонено",
        "invalid_user": "Не удалось найти этого пользователя",
        "move_msg": "<b>{white} VS {black}\n{w_arrow}🤴🏻 {white}\n{b_arrow}🤴🏿 {black}</b>",
        "win_msg": "<b>{win_name} победил(а)!</b>",
        "game_not_found": "Эта игра уже мертва",
        "not_ur_turn": "Сейчас не твой ход",
        "not_u_card": "Это не твоя карта, дурак!",
        "first_selectt": "Сначала выбери карту",
        "select_own_piece": "Выбери одну из своих фигур",
        "illegal_move": "Ты не можешь сделать ход на эту клетку.",
        "oth_msg": "Подробный гайд можно посмотреть у меня в канале,так как мне было лень писать целуюю полноценную команду.",
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.games: Dict[int, _Game] = {}
        self.king_white_img = "https://github.com/SunnexGB/Heroku-Modules/blob/main/Assets/onitama/white.png?raw=true"
        self.king_black_img = "https://github.com/SunnexGB/Heroku-Modules/blob/main/Assets/onitama/black.png?raw=true"
        self.win_img = "https://github.com/SunnexGB/Heroku-Modules/blob/main/Assets/onitama/win_img.png?raw=true"
        self.urlhelp = "https://t.me/H_SunMods/86"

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
        return self._UI.get(key, key)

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

    @staticmethod
    def _button_style(label, callback, style=None) -> str:
        if style in ("primary", "success", "danger", "link"):
            return style
        text = str(label or "").lower()
        cb = getattr(callback, "__name__", "").lower()
        if any(w in text or w in cb for w in (
                "отклонить", "удалить", "закрыть", "decline", "delete",
                "close", "cancel")):
            return "danger"
        if any(w in text or w in cb for w in (
                "принять", "играть", "accept", "play")):
            return "success"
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
                         ttl: int = 86400) -> bool:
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
    def _caller_id(call) -> int:
        user = getattr(call, "from_user", None)
        if user is not None:
            if isinstance(user, int):
                return user
            if isinstance(user, dict):
                return int(user.get("id", 0) or 0)
            uid = getattr(user, "id", None)
            if uid:
                return int(uid)
        for attr in ("user_id", "sender_id"):
            uid = getattr(call, attr, None)
            if uid:
                return int(uid)
        for attr in ("_call", "_query", "callback_query", "event", "query"):
            raw = getattr(call, attr, None)
            if raw is not None:
                uid = getattr(raw, "user_id", None) or getattr(
                    raw, "sender_id", None)
                if uid:
                    return int(uid)
                user = getattr(raw, "from_user", None)
                if user is not None and getattr(user, "id", None):
                    return int(user.id)
        return 0

    @staticmethod
    def _call_chat_id(call):
        chat_id = getattr(call, "chat_id", None)
        if chat_id:
            return chat_id
        msg = getattr(call, "message", None)
        return getattr(msg, "chat_id", None)

    async def _user_name(self, user_id: int) -> str:
        try:
            entity = await self.client.get_entity(user_id)
            name = (getattr(entity, "first_name", None) or "").strip()
            if name:
                return html.escape(name)
        except Exception:
            pass
        return "Player"

    # ---------- команды ----------
    @command("othelp", doc_ru="Показать правила игры",
             doc_en="Show game rules")
    async def othelp_cmd(self, event) -> None:
        text = (f"{EMOJI['file']} {self._ui('oth_msg')}\n"
                f"{EMOJI['link']} <a href=\"{self.urlhelp}\">"
                f"{self._ui('othelp_btn')}</a>")
        await self._send_form(event, text)

    @command("ot", doc_ru="[ответ/@username/id] — начать игру в Онитаму",
             doc_en="[reply/@username/id] — start an Onitama game")
    async def ot_cmd(self, event) -> None:
        message = self._msg(event)
        chat_id = getattr(event, "chat_id", None) or getattr(
            message, "chat_id", None)
        guest_id = 0
        reply = None
        try:
            if getattr(message, "is_reply", False):
                reply = await message.get_reply_message()
        except Exception:
            reply = None
        if reply is not None:
            guest_id = int(getattr(reply, "sender_id", 0) or 0)
        else:
            args = self._args_raw(event).strip()
            if args:
                try:
                    entity = await self.client.get_entity(args)
                    guest_id = int(entity.id)
                except Exception:
                    await self._answer(
                        event,
                        f"{EMOJI['error']} <b>{self._ui('invalid_user')}</b>")
                    return
        owner_id = 0
        owner_name = "Player"
        try:
            owner = await message.get_sender()
            owner_id = int(owner.id)
            owner_name = html.escape(
                (getattr(owner, "first_name", None) or "Player").strip()
                or "Player")
        except Exception:
            try:
                me = await self.client.get_me()
                owner_id = int(me.id)
                owner_name = html.escape(
                    (getattr(me, "first_name", None) or "Player").strip()
                    or "Player")
            except Exception:
                pass
        rows = [[
            {"text": self._ui("accept_button"),
             "callback": self._cb_accept,
             "args": (owner_id, guest_id, chat_id), "style": "success"},
            {"text": self._ui("decline_button"),
             "callback": self._cb_decline,
             "args": (owner_id, guest_id, chat_id), "style": "danger"},
        ]]
        await self._send_form(
            event,
            self._ui("invite_msg").format(owner_name=owner_name),
            rows)

    # ---------- приглашение ----------
    async def _cb_accept(self, call, owner_id: int, guest_id: int,
                         chat_id) -> None:
        caller = self._caller_id(call)
        if caller == owner_id:
            await self._answer_call(call, self._ui("cant_accept_own"),
                                    alert=True)
            return
        if guest_id and caller != guest_id:
            await self._answer_call(call, self._ui("not_for_u"), alert=True)
            return
        chat_id = chat_id or self._call_chat_id(call)
        owner_player = {"id": int(owner_id),
                        "name": await self._user_name(int(owner_id)),
                        "color": None}
        opponent_player = {"id": caller,
                           "name": await self._user_name(caller),
                           "color": None}
        if random.choice((True, False)):
            white_player, black_player = owner_player, opponent_player
        else:
            white_player, black_player = opponent_player, owner_player
        white_player["color"] = True
        black_player["color"] = False
        game = _Game(white_player, black_player)
        self.games[chat_id] = game
        await self._answer_call(call)
        await self._kb_upd(call, game, chat_id)

    async def _cb_decline(self, call, owner_id: int, guest_id: int,
                          chat_id) -> None:
        caller = self._caller_id(call)
        if caller == owner_id:
            await self._edit_call(call, self._ui("invite_cancelled"))
            await self._answer_call(call)
            return
        if guest_id and caller != guest_id:
            await self._answer_call(call, self._ui("not_for_u"), alert=True)
            return
        await self._edit_call(call, self._ui("invite_declined"))
        await self._answer_call(call)

    # ---------- ход ----------
    def _game_of(self, call, chat_id):
        chat_id = chat_id or self._call_chat_id(call)
        return chat_id, self.games.get(chat_id)

    async def _cb_card(self, call, chat_id, card_name: str) -> None:
        chat_id, game = self._game_of(call, chat_id)
        if not game or game.finished:
            await self._answer_call(call, self._ui("game_not_found"),
                                    alert=True)
            return
        color = game.turn
        if self._caller_id(call) != game.players[color]["id"]:
            await self._answer_call(call, self._ui("not_ur_turn"), alert=True)
            return
        if card_name not in game.hands[color]:
            await self._answer_call(call, self._ui("not_u_card"), alert=True)
            return
        game.selected_card = None if game.selected_card == card_name \
            else card_name
        game.selected_piece = None
        await self._answer_call(call)
        await self._r_kb(call, game, chat_id)

    async def _cb_cell(self, call, chat_id, row: int, column: int) -> None:
        chat_id, game = self._game_of(call, chat_id)
        if not game or game.finished:
            await self._answer_call(call, self._ui("game_not_found"),
                                    alert=True)
            return
        color = game.turn
        if self._caller_id(call) != game.players[color]["id"]:
            await self._answer_call(call, self._ui("not_ur_turn"), alert=True)
            return
        if game.selected_card is None:
            await self._answer_call(call, self._ui("first_selectt"),
                                    alert=True)
            return
        row, column = int(row), int(column)
        clicked = game.board[row][column]
        if game.selected_piece is None:
            if clicked is None or clicked["color"] != color:
                await self._answer_call(call, self._ui("select_own_piece"),
                                        alert=True)
                return
            game.selected_piece = (row, column)
            await self._answer_call(call)
            await self._r_kb(call, game, chat_id)
            return
        piece_row, piece_column = game.selected_piece
        if (row, column) == (piece_row, piece_column):
            game.selected_piece = None
            await self._answer_call(call)
            await self._r_kb(call, game, chat_id)
            return
        if clicked is not None and clicked["color"] == color:
            game.selected_piece = (row, column)
            await self._answer_call(call)
            await self._r_kb(call, game, chat_id)
            return
        if (row, column) not in game.approved_moves(
                piece_row, piece_column, game.selected_card, color):
            await self._answer_call(call, self._ui("illegal_move"),
                                    alert=True)
            return
        game.done_move(piece_row, piece_column, row, column)
        winner = game.check_winner()
        game.selected_card = None
        game.selected_piece = None
        await self._answer_call(call)
        if winner is not None:
            game.finished = True
            game.winner = winner
            await self._kb_upd(call, game, chat_id)
            self.games.pop(chat_id, None)
            return
        game.turn = not game.turn
        await self._kb_upd(call, game, chat_id)

    # ---------- рендер ----------
    def _header_text(self, game: _Game) -> str:
        if game.finished:
            return self._ui("win_msg").format(
                win_name=game.players[game.winner]["name"])
        return self._ui("move_msg").format(
            white=game.players[True]["name"],
            black=game.players[False]["name"],
            w_arrow=" >" if game.turn is True else "",
            b_arrow="" if game.turn is True else " >",
        )

    def _hands_row(self, game: _Game, color: bool, chat_id):
        row = []
        for card_name in game.hands[color]:
            selected = game.turn == color and game.selected_card == card_name
            row.append({
                "text": card_name.capitalize(),
                "callback": self._cb_card,
                "args": (chat_id, card_name),
                "style": "primary" if selected else "link",
            })
        return row

    def _board_rows(self, game: _Game, chat_id):
        approved = []
        if game.selected_card and game.selected_piece:
            piece_row, piece_column = game.selected_piece
            approved = game.approved_moves(
                piece_row, piece_column, game.selected_card, game.turn)
        rows = [self._hands_row(game, True, chat_id)]
        for row_index in range(5):
            board_row = []
            for column_index in range(5):
                legal = (row_index, column_index) in approved
                selected = game.selected_piece == (row_index, column_index)
                board_row.append({
                    "text": _skin(game.board[row_index][column_index]),
                    "callback": self._cb_cell,
                    "args": (chat_id, row_index, column_index),
                    "style": "success" if legal else
                             ("primary" if selected else "link"),
                })
            rows.append(board_row)
        rows.append(self._hands_row(game, False, chat_id))
        return rows

    async def _r_kb(self, call, game: _Game, chat_id) -> None:
        await self._edit_call(call, self._header_text(game),
                              self._board_rows(game, chat_id))

    async def _kb_upd(self, call, game: _Game, chat_id) -> None:
        if game.finished:
            await self._edit_call(
                call, f"{EMOJI['sparkle']} {self._header_text(game)}")
            await self._send_photo(chat_id, game, self.win_img)
            return
        await self._edit_call(call, self._header_text(game),
                              self._board_rows(game, chat_id))
        image = await asyncio.to_thread(self._render_banner, game)
        if image is not None:
            await self._send_photo(chat_id, game, image)

    async def _send_photo(self, chat_id, game: _Game, file) -> None:
        """Баннер отдельным фото; старое удаляем (rich-форма фото не правит)."""
        if not chat_id:
            return
        old = game.photo_msg
        try:
            game.photo_msg = await self.client.send_file(chat_id, file)
        except Exception as e:
            logger.warning("%s: banner send failed: %s", self.name, e)
            return
        if old is not None:
            try:
                await old.delete()
            except Exception:
                pass

    def _render_banner(self, game: _Game):
        """Баннер партии PIL-ом как в оригинале; None если pillow нет."""
        try:
            from PIL import Image, ImageDraw
        except Exception:
            logger.warning("%s: pillow unavailable, banner skipped",
                           self.name)
            return None
        try:
            lanczos = Image.Resampling.LANCZOS
        except AttributeError:
            lanczos = Image.LANCZOS

        def draw_card(image, box, card_name, rotated):
            draw = ImageDraw.Draw(image)
            draw.rectangle(box, fill=_CARD_BG_COLOR)
            matrix = _CARDS_RAW[card_name]
            rows = matrix[::-1] if rotated else matrix
            scale = 4
            grid_size = _CARD_BLOCK * 5
            layer = Image.new("RGBA", (grid_size * scale, grid_size * scale),
                              (0, 0, 0, 0))
            layer_draw = ImageDraw.Draw(layer)
            for row_index, row in enumerate(rows):
                cells = row[::-1] if rotated else row
                for column_index, value in enumerate(cells):
                    left = column_index * _CARD_BLOCK * scale
                    top = row_index * _CARD_BLOCK * scale
                    layer_draw.rounded_rectangle(
                        (left, top, left + _CARD_BLOCK * scale,
                         top + _CARD_BLOCK * scale),
                        radius=6 * scale,
                        fill=_BLOCKS_COLORS.get(value, _BLOCKS_COLORS[0]),
                        outline=_CARD_BORDER, width=2 * scale)
            small = layer.resize((grid_size, grid_size), lanczos)
            image.paste(small, (box[0] + _CARD_MARGIN, box[1] + _CARD_MARGIN),
                        small)

        image = Image.new("RGBA", _MAKET_SIZE, _BG_COLOR)
        for url, pos in ((self.king_white_img, _WHITE_KING_POS),
                         (self.king_black_img, _BLACK_KING_POS)):
            data = _dl_img(url)
            if data:
                try:
                    king = Image.open(io.BytesIO(data)).convert("RGBA")
                    king = king.resize(_EMJ_SIZE)
                    image.paste(king, pos, king)
                except Exception:
                    pass
        for box, card_name in zip(_WHITE_CARD_BOXES, game.hands[True]):
            draw_card(image, box, card_name, True)
        for box, card_name in zip(_BLACK_CARD_BOXES, game.hands[False]):
            draw_card(image, box, card_name, False)
        draw_card(image, _SPARE_CARD_BOX, game.spare_card, False)
        output = io.BytesIO()
        image.convert("RGB").save(output, format="PNG")
        output.seek(0)
        output.name = "onitama.png"
        return output
