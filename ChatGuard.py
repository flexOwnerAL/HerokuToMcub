# meta developer: @KaguraReMM && ported to mcub by @rootslop

# meta banner: https://github.com/KaguraReMM/presidential/raw/refs/heads/main/1797771578206.jpg

# name: ChatGuard
# author: @KaguraReMM && ported to mcub by @rootslop
# version: 1.0.3
# description: Защита чатов и лс от спама, ссылок, стикерпаков и запрещенных слов (нативный порт под MCUB)
"""
ChatGuard — нативный MCUB-fork порт.

Удаляет в группах и ЛС сообщения со ссылками, упоминаниями, стикерами
(всех или из забаненных паков) и запрещёнными словами (с нормализацией
омоглифов), опционально мутит/банит в группах или блокирует в ЛС.
Проверка подписки на канал из оригинала убрана. Премиум-эмодзи — в
href-форме <a href="tg://emoji?id=...">.
"""

from __future__ import annotations

import html
import json
import logging
import re
from typing import Any

from telethon.tl.functions.channels import EditBannedRequest
from telethon.tl.functions.contacts import BlockRequest
from telethon.tl.functions.messages import GetStickerSetRequest
from telethon.tl.types import (
    ChatBannedRights,
    DocumentAttributeSticker,
    InputStickerSetID,
)

from core.lib.loader.module_base import ModuleBase, command, watcher
from core.lib.loader.module_config import Choice, ConfigValue, ModuleConfig

logger = logging.getLogger(__name__)


def _ce(emoji_id: str, char: str) -> str:
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


# Премиум-эмодзи Material Expressive, реальные ID (как в firstcomment).
_CHECK = _ce("5118861066981344121", "✅")
_SHIELD = _ce("5350363386238512939", "🔘")
_WARNING = _ce("5348171325124943057", "🔺")
_ERROR = _ce("5352826511328061481", "✖️")
_FILE = _ce("5352957447701047124", "📝")
_FOLDER = _ce("5352954217885639975", "💭")

_UI = {
    "off": f"{_SHIELD} <b>Защита выключена в этом чате (исключение добавлено)</b>",
    "on": f"{_CHECK} <b>Защита снова работает в этом чате</b>",
    "global_on": f"{_CHECK} <b>Защита включена для ВСЕХ групп и лс (исключения сброшены)</b>",
    "global_off": f"{_ERROR} <b>Защита полностью выключена везде</b>",
    "added": f"{_CHECK} <b>Слово добавлено в фильтр:</b> <code>{{}}</code>",
    "removed": f"{_ERROR} <b>Слово удалено из фильтра:</b> <code>{{}}</code>",
    "not_found": f"{_WARNING} <b>Не найдено в списке</b>",
    "list": f"{_FILE} <b>Запрещенные слова:</b>\n{{}}",
    "empty": f"{_FOLDER} <b>Список пуст</b>",
    "no_args": f"{_WARNING} <b>Укажи текст</b>",
    "pack_added": f"{_CHECK} <b>Стикерпак добавлен в бан:</b> <code>{{}}</code>",
    "pack_removed": f"{_ERROR} <b>Стикерпак убран из бана:</b> <code>{{}}</code>",
    "pack_list": f"{_FILE} <b>Забаненные стикерпаки:</b>\n{{}}",
    "reply_sticker": f"{_WARNING} <b>Ответь этой командой на стикер из нужного пака или укажи его id</b>",
}


class ChatGuard(ModuleBase):
    name = "ChatGuard"
    version = "1.0.2"
    author = "@KaguraReMM && ported to mcub by @rootslop"
    description = {
        "ru": "Защита чатов и лс от спама, ссылок, стикерпаков и запрещенных слов",
        "en": "Protect chats and PMs from spam, links, sticker packs and banned words",
    }

    # Все ключи перечислимые: Choice даёт кнопки выбора в ?fcfg ChatGuard.
    # Булевы значения хранятся строками ("true"/"false") и парсятся в _flag().
    config = ModuleConfig(
        ConfigValue(
            "enabled",
            "true",
            description="Включить/выключить защиту везде",
            validator=Choice(choices=["true", "false"]),
        ),
        ConfigValue(
            "action",
            "none",
            description="Действие: none (только удалять), mute, ban или block (для лс)",
            validator=Choice(choices=["none", "mute", "ban", "block"]),
        ),
        ConfigValue(
            "links",
            "true",
            description="Блокировать ссылки",
            validator=Choice(choices=["true", "false"]),
        ),
        ConfigValue(
            "mentions",
            "false",
            description="Блокировать упоминания (@username)",
            validator=Choice(choices=["true", "false"]),
        ),
        ConfigValue(
            "stickers",
            "false",
            description="Блокировать ВСЕ стикеры подряд",
            validator=Choice(choices=["true", "false"]),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_asall": "[off] — включить защиту для всех групп и лс (off — выключить везде)",
            "cmd_astoggle": "Включить или выключить защиту в этом чате",
            "cmd_asadd": "<слово> — добавить запрещенное слово",
            "cmd_asdel": "<слово> — удалить запрещенное слово",
            "cmd_aslist": "Показать список запрещенных слов",
            "cmd_aspack": "[id/реплай на стикер] — добавить стикерпак в бан",
            "cmd_aspackdel": "[id/реплай на стикер] — убрать стикерпак из бана",
            "cmd_aspacklist": "Список забаненных id стикерпаков",
        },
        "en": {
            "cmd_asall": "[off] — enable protection for all groups and PMs (off — disable everywhere)",
            "cmd_astoggle": "Enable or disable protection in this chat",
            "cmd_asadd": "<word> — add a banned word",
            "cmd_asdel": "<word> — remove a banned word",
            "cmd_aslist": "Show the banned words list",
            "cmd_aspack": "[id/reply to a sticker] — ban a sticker pack",
            "cmd_aspackdel": "[id/reply to a sticker] — unban a sticker pack",
            "cmd_aspacklist": "List banned sticker pack ids",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    _homoglyphs = str.maketrans({
        "a": "а", "b": "в", "c": "с", "e": "е", "h": "н", "k": "к",
        "m": "м", "o": "о", "p": "р", "t": "т", "x": "х", "y": "у",
        "0": "о", "3": "з", "4": "ч", "6": "б", "ё": "е",
    })

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.disabled_chats: list[int] = []
        self.words: list[str] = []
        self.banned_packs: list[str] = []
        self._me_id = None

    # ---------- helpers ----------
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
        parts = str(raw).split(maxsplit=1)
        return parts[1] if len(parts) > 1 else ""

    def _cfg(self, key: str, default: str = "") -> str:
        try:
            value = self.config.get(key)
        except Exception:
            value = None
        return default if value is None else str(value)

    def _flag(self, key: str, default: bool = False) -> bool:
        value = self._cfg(key, "true" if default else "false")
        return value.strip().lower() in ("true", "1", "yes", "on", "да")

    async def _set_config(self, key: str, value: str) -> None:
        try:
            self.config[key] = value
        except Exception:
            pass
        try:
            clean = {k: v for k, v in self.config.to_dict().items() if v is not None}
            await self.kernel.save_module_config(self.name, clean)
        except Exception:
            pass

    # ---------- state ----------
    async def _load_state(self) -> None:
        try:
            raw = await self.db.db_get(self.name, "state")
            data = json.loads(raw) if isinstance(raw, str) and raw.strip() else {}
        except Exception:
            data = {}
        if not isinstance(data, dict):
            data = {}
        self.disabled_chats = [int(x) for x in data.get("disabled_chats", [])]
        self.words = [str(x) for x in data.get("words", [])]
        self.banned_packs = [str(x) for x in data.get("banned_packs", [])]

    async def _save_state(self) -> None:
        try:
            await self.db.db_set(self.name, "state", json.dumps({
                "disabled_chats": self.disabled_chats,
                "words": self.words,
                "banned_packs": self.banned_packs,
            }, ensure_ascii=False))
        except Exception:
            logger.warning("ChatGuard state save failed")

    # ---------- lifecycle ----------
    async def on_load(self) -> None:
        await super().on_load()
        try:
            self.kernel.store_module_config_schema(self.name, self.config)
        except Exception:
            pass
        await self._load_state()
        try:
            me = await self.client.get_me()
            self._me_id = getattr(me, "id", None)
        except Exception:
            pass

    async def on_unload(self) -> None:
        await super().on_unload()

    # ---------- filter helpers ----------
    def _norm(self, text: str) -> str:
        text = text.lower().translate(self._homoglyphs)
        return re.sub(r"[^a-zа-я0-9]", "", text)

    async def _get_pack_info(self, message, need_name: bool = False):
        if not message or not getattr(message, "sticker", None):
            return None, None
        for attr in message.sticker.attributes:
            if isinstance(attr, DocumentAttributeSticker) and attr.stickerset:
                ss = attr.stickerset
                if hasattr(ss, "id") and hasattr(ss, "access_hash"):
                    pid = str(ss.id)
                    if not need_name:
                        return pid, None
                    try:
                        res = await self.client(
                            GetStickerSetRequest(
                                stickerset=InputStickerSetID(
                                    id=ss.id, access_hash=ss.access_hash),
                                hash=0,
                            )
                        )
                        return pid, res.set.short_name
                    except Exception:
                        return pid, pid
        return None, None

    # ---------- commands ----------
    @command("asall",
             doc_ru="[off] — включить защиту для всех групп и лс (off — выключить везде)",
             doc_en="[off] — enable protection for all groups and PMs (off — disable everywhere)")
    async def cmd_asall(self, event) -> None:
        args = self._args_raw(event).lower().strip()
        if args == "off":
            await self._set_config("enabled", "false")
            await self.edit(event, _UI["global_off"], as_html=True)
        else:
            await self._set_config("enabled", "true")
            self.disabled_chats = []
            await self._save_state()
            await self.edit(event, _UI["global_on"], as_html=True)

    @command("astoggle",
             doc_ru="Включить или выключить защиту в этом чате",
             doc_en="Enable or disable protection in this chat")
    async def cmd_astoggle(self, event) -> None:
        message = self._msg(event)
        chat_id = getattr(event, "chat_id", None) or message.chat_id
        if chat_id in self.disabled_chats:
            self.disabled_chats.remove(chat_id)
            await self._save_state()
            await self.edit(event, _UI["on"], as_html=True)
        else:
            self.disabled_chats.append(chat_id)
            await self._save_state()
            await self.edit(event, _UI["off"], as_html=True)

    @command("asadd",
             doc_ru="<слово> — добавить запрещенное слово",
             doc_en="<word> — add a banned word")
    async def cmd_asadd(self, event) -> None:
        args = self._args_raw(event).lower().strip()
        if not args:
            await self.edit(event, _UI["no_args"], as_html=True)
            return
        if args not in self.words:
            self.words.append(args)
            await self._save_state()
        await self.edit(
            event, _UI["added"].format(html.escape(args)), as_html=True)

    @command("asdel",
             doc_ru="<слово> — удалить запрещенное слово",
             doc_en="<word> — remove a banned word")
    async def cmd_asdel(self, event) -> None:
        args = self._args_raw(event).lower().strip()
        if not args:
            await self.edit(event, _UI["no_args"], as_html=True)
            return
        if args in self.words:
            self.words.remove(args)
            await self._save_state()
            await self.edit(
                event, _UI["removed"].format(html.escape(args)), as_html=True)
        else:
            await self.edit(event, _UI["not_found"], as_html=True)

    @command("aslist",
             doc_ru="Показать список запрещенных слов",
             doc_en="Show the banned words list")
    async def cmd_aslist(self, event) -> None:
        if not self.words:
            await self.edit(event, _UI["empty"], as_html=True)
            return
        text = "\n".join(f"- <code>{html.escape(w)}</code>" for w in self.words)
        await self.edit(event, _UI["list"].format(text), as_html=True)

    @command("aspack",
             doc_ru="[id/реплай на стикер] — добавить стикерпак в бан",
             doc_en="[id/reply to a sticker] — ban a sticker pack")
    async def cmd_aspack(self, event) -> None:
        message = self._msg(event)
        reply = None
        if getattr(message, "is_reply", False):
            reply = await message.get_reply_message()
        args = self._args_raw(event).strip()
        pack_id, pack_name = None, None
        if reply and getattr(reply, "sticker", None):
            pack_id, pack_name = await self._get_pack_info(reply, need_name=True)
        elif args:
            pack_id = args
            pack_name = args
        if not pack_id:
            await self.edit(event, _UI["reply_sticker"], as_html=True)
            return
        if pack_id not in self.banned_packs:
            self.banned_packs.append(pack_id)
            await self._save_state()
        await self.edit(
            event,
            _UI["pack_added"].format(html.escape(str(pack_name or pack_id))),
            as_html=True)

    @command("aspackdel",
             doc_ru="[id/реплай на стикер] — убрать стикерпак из бана",
             doc_en="[id/reply to a sticker] — unban a sticker pack")
    async def cmd_aspackdel(self, event) -> None:
        message = self._msg(event)
        reply = None
        if getattr(message, "is_reply", False):
            reply = await message.get_reply_message()
        args = self._args_raw(event).strip()
        target = None
        if reply and getattr(reply, "sticker", None):
            target, _ = await self._get_pack_info(reply)
        elif args:
            target = args
        if not target:
            await self.edit(event, _UI["reply_sticker"], as_html=True)
            return
        if target in self.banned_packs:
            self.banned_packs.remove(target)
            await self._save_state()
            await self.edit(
                event, _UI["pack_removed"].format(html.escape(str(target))),
                as_html=True)
        else:
            await self.edit(event, _UI["not_found"], as_html=True)

    @command("aspacklist",
             doc_ru="Список забаненных id стикерпаков",
             doc_en="List banned sticker pack ids")
    async def cmd_aspacklist(self, event) -> None:
        if not self.banned_packs:
            await self.edit(event, _UI["empty"], as_html=True)
            return
        text = "\n".join(
            f"- <code>{html.escape(str(p))}</code>" for p in self.banned_packs)
        await self.edit(event, _UI["pack_list"].format(text), as_html=True)

    # ---------- watcher ----------
    @watcher()
    async def guard_watcher(self, event) -> None:
        message = self._msg(event)
        if not self._flag("enabled", True):
            return
        if not getattr(message, "sender_id", None) or getattr(message, "out", False):
            return
        if getattr(message, "action", None):
            return
        if message.chat_id in self.disabled_chats:
            return
        if not (getattr(message, "is_group", False)
                or getattr(message, "is_private", False)):
            return

        bad = False
        raw_text = (getattr(message, "raw_text", None) or "").lower()

        if self._flag("links", True) and re.search(
                r"(https?://\S+|t\.me/\S+)", raw_text):
            bad = True
        elif self._flag("mentions", False) and re.search(r"@\w{5,}", raw_text):
            bad = True
        elif getattr(message, "sticker", None):
            if self._flag("stickers", False):
                bad = True
            elif self.banned_packs:
                pack_id, _ = await self._get_pack_info(message)
                if pack_id in self.banned_packs:
                    bad = True
        elif raw_text and self.words:
            norm_text = self._norm(raw_text)
            for w in self.words:
                norm_w = self._norm(w)
                if w in raw_text or (norm_w and norm_w in norm_text):
                    bad = True
                    break

        if not bad:
            return

        try:
            await message.delete()
        except Exception:
            pass

        action = self._cfg("action", "none").strip().lower()
        if action == "none":
            return

        try:
            if getattr(message, "is_private", False) and action == "block":
                await self.client(BlockRequest(message.sender_id))
            elif getattr(message, "is_group", False):
                if action == "mute":
                    await self.client(
                        EditBannedRequest(
                            message.chat_id,
                            message.sender_id,
                            ChatBannedRights(until_date=None, send_messages=True),
                        )
                    )
                elif action == "ban":
                    await self.client(
                        EditBannedRequest(
                            message.chat_id,
                            message.sender_id,
                            ChatBannedRights(until_date=None, view_messages=True),
                        )
                    )
        except Exception:
            pass
