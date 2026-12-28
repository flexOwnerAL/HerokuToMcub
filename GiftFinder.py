# meta developer: @SenkoGuardianModules && ported to mcub by @rootslop

# name: GiftFinder
# author: @SenkoGuardianModules && ported to mcub by @rootslop
# version: 1.0.2
# description: Парсер пользователей с NFT-подарками в чате (нативный порт под MCUB)
"""
GiftFinder — нативный MCUB-fork порт модуля @SenkoGuardianModules.

Сканирует участников чата (если список неполон или скрыт —
дополнительно авторов сообщений) и показывает тех, у кого есть
уникальные (NFT) звёздные подарки, с количеством подарков.
Премиум-эмодзи оригинала сохранены в href-форме
<a href="tg://emoji?id=...">, при DocumentInvalidError — фолбэк
на обычные эмодзи, как в оригинале.

Команды (префикс свой, динамический):
  giftscan [лимит]                — сканировать текущий чат
  giftscan [ID чата] [лимит]      — сканировать указанный чат

Нужен Telethon с payments.GetSavedStarGiftsRequest и
StarGiftUnique (свежие версии); импорт ленивый, при отсутствии —
честная ошибка в чат, а не падение модуля при загрузке.

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import logging
import random
import re
from types import SimpleNamespace

from core.lib.loader.module_base import ModuleBase, command

logger = logging.getLogger(__name__)


def _ce(emoji_id: str, char: str) -> str:
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


# Премиум-эмодзи оригинала, реальные ID (href-форма).
_HOURGLASS = _ce("5464429933543628237", "⏳")
_BOOKMARK = _ce("5237868881267153432", "🔖")
_STAR = _ce("5274026806477857971", "⭐️")
_FLOOD = _ce("5212102117953384237", "😖")

_TEXTS = {
    "ru": {
        "not_a_chat": "🚫 <b>Не удалось найти указанный чат.</b>",
        "scanning": f"{_HOURGLASS} <b>Сканирую участников...</b>",
        "scanning_supplement": (
            f"{_HOURGLASS} <b>Список участников неполон. "
            "Дополнительно сканирую сообщения...</b>"
        ),
        "scanning_messages_only": (
            f"{_HOURGLASS} <b>Участники скрыты. "
            "Сканирую только сообщения...</b>"
        ),
        "header": f"{_BOOKMARK} Те у кого есть НФТ подарки:",
        "header_safe": "🔖 Те у кого есть НФТ подарки:",
        "premium_star": _STAR,
        "flood_wait": (
            f"\n{_FLOOD} Поймал FloodWait на {{}} секунд. "
            "Увеличиваю задержку и жду..."
        ),
        "scanning_safe": "⏳ <b>Сканирую участников...</b>",
        "scanning_supplement_safe": (
            "⏳ <b>Список участников неполон. "
            "Дополнительно сканирую сообщения...</b>"
        ),
        "scanning_messages_only_safe": (
            "⏳ <b>Участники скрыты. Сканирую только сообщения...</b>"
        ),
        "flood_wait_safe": (
            "\n😖 Поймал FloodWait на {} секунд. "
            "Увеличиваю задержку и жду..."
        ),
        "no_users_found": (
            "🚫 <b>В этом чате не найдено пользователей "
            "с NFT-подарками.</b>"
        ),
        "no_telethon": (
            "🚫 <b>В Telethon этого MCUB нет "
            "GetSavedStarGiftsRequest/StarGiftUnique (старая версия "
            "Telethon) — сканирование невозможно. Обнови Telethon "
            "и повтори {p}giftscan.</b>\n<code>{error}</code>"
        ),
    },
    "en": {
        "not_a_chat": "🚫 <b>Could not find the specified chat.</b>",
        "scanning": f"{_HOURGLASS} <b>Scanning participants...</b>",
        "scanning_supplement": (
            f"{_HOURGLASS} <b>Participant list is incomplete. "
            "Additionally scanning messages...</b>"
        ),
        "scanning_messages_only": (
            f"{_HOURGLASS} <b>Participants are hidden. "
            "Scanning messages only...</b>"
        ),
        "header": f"{_BOOKMARK} Those who have NFT gifts:",
        "header_safe": "🔖 Those who have NFT gifts:",
        "premium_star": _STAR,
        "flood_wait": (
            f"\n{_FLOOD} Caught FloodWait for {{}} seconds. "
            "Increasing the delay and waiting..."
        ),
        "scanning_safe": "⏳ <b>Scanning participants...</b>",
        "scanning_supplement_safe": (
            "⏳ <b>Participant list is incomplete. "
            "Additionally scanning messages...</b>"
        ),
        "scanning_messages_only_safe": (
            "⏳ <b>Participants are hidden. "
            "Scanning messages only...</b>"
        ),
        "flood_wait_safe": (
            "\n😖 Caught FloodWait for {} seconds. "
            "Increasing the delay and waiting..."
        ),
        "no_users_found": (
            "🚫 <b>No users with NFT gifts found in this chat.</b>"
        ),
        "no_telethon": (
            "🚫 <b>This MCUB's Telethon has no "
            "GetSavedStarGiftsRequest/StarGiftUnique (old Telethon "
            "version) — scanning is impossible. Update Telethon "
            "and retry {p}giftscan.</b>\n<code>{error}</code>"
        ),
    },
}


class _NeverError(Exception):
    """Заглушка вместо отсутствующего класса ошибки Telethon."""


def _load_tl() -> SimpleNamespace:
    """Ленивый импорт Telethon TL; ImportError пробрасывается наверх."""
    from telethon.tl.functions.channels import GetFullChannelRequest
    from telethon.tl.functions.payments import GetSavedStarGiftsRequest
    from telethon.tl.types import Channel, StarGiftUnique
    from telethon.utils import get_display_name

    try:
        from telethon.errors.rpcerrorlist import (
            ChatAdminRequiredError,
            DocumentInvalidError,
        )
    except Exception:
        ChatAdminRequiredError = _NeverError
        DocumentInvalidError = _NeverError
    try:
        from telethon.errors import FloodWaitError
    except Exception:
        FloodWaitError = _NeverError

    return SimpleNamespace(
        GetSavedStarGiftsRequest=GetSavedStarGiftsRequest,
        GetFullChannelRequest=GetFullChannelRequest,
        Channel=Channel,
        StarGiftUnique=StarGiftUnique,
        get_display_name=get_display_name,
        DocumentInvalidError=DocumentInvalidError,
        FloodWaitError=FloodWaitError,
        ChatAdminRequiredError=ChatAdminRequiredError,
    )


class GiftFinder(ModuleBase):
    name = "GiftFinder"
    version = "1.0.1"
    author = "@SenkoGuardianModules && ported to mcub by @rootslop"
    description = {
        "ru": "Парсер пользователей с NFT-подарками в чате",
        "en": "Parser of users with NFT gifts in a chat",
    }

    _ui_texts = {
        "ru": {
            "cmd_giftscan": (
                "[лимит] или [ID чата] [лимит] — ищет пользователей "
                "с NFT-подарками в чате"
            ),
        },
        "en": {
            "cmd_giftscan": (
                "[limit] or [chat ID] [limit] — find users "
                "with NFT gifts in a chat"
            ),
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

    async def on_load(self) -> None:
        await super().on_load()

    # ---------- logic (как в оригинале) ----------
    async def _safe_edit(self, msg, text_premium: str, text_safe: str,
                         doc_invalid) -> None:
        try:
            await msg.edit(text_premium, parse_mode="html",
                           link_preview=False)
        except doc_invalid:
            await msg.edit(text_safe, parse_mode="html",
                           link_preview=False)
        except Exception:
            pass

    @command("giftscan",
             doc_ru=("[лимит] или [ID чата] [лимит] — ищет пользователей "
                     "с NFT-подарками в чате"),
             doc_en=("[limit] or [chat ID] [limit] — find users "
                     "with NFT gifts in a chat"))
    async def cmd_giftscan(self, event) -> None:
        message = self._msg(event)
        try:
            tl = _load_tl()
        except Exception as exc:
            await self._answer(
                event,
                self._t("no_telethon").format(
                    p=self._p(), error=html.escape(str(exc))),
            )
            return

        args = self._args_raw(event)
        chat_arg = None
        msgs_limit = 3000
        if args:
            parts = args.split()
            first_arg = parts[0]
            if first_arg.lstrip('-').isdigit():
                chat_arg = int(first_arg)
                if len(parts) > 1 and parts[1].isdigit():
                    msgs_limit = int(parts[1])
            else:
                chat_arg = first_arg
                if len(parts) > 1 and parts[1].isdigit():
                    msgs_limit = int(parts[1])
        if not chat_arg and args and args.isdigit():
            msgs_limit = int(args)
        try:
            msg = await message.edit(
                self._t("scanning"), parse_mode="html", link_preview=False)
        except tl.DocumentInvalidError:
            msg = await message.edit(
                self._t("scanning_safe"), parse_mode="html",
                link_preview=False)
        msg = msg or message
        try:
            chat = (await self.client.get_entity(chat_arg)
                    if chat_arg is not None else await message.get_chat())
        except Exception:
            await self._safe_edit(msg, self._t("not_a_chat"),
                                  self._t("not_a_chat"),
                                  tl.DocumentInvalidError)
            return
        user_ids = set()
        scan_messages_mode = False
        try:
            if isinstance(chat, tl.Channel):
                full_chat = await self.client(
                    tl.GetFullChannelRequest(channel=chat))
                total_participants = full_chat.full_chat.participants_count
            else:
                total_participants = chat.participants_count
            participants = await self.client.get_participants(
                chat, limit=None)
            user_ids.update(user.id for user in participants)
            if len(participants) < total_participants:
                scan_messages_mode = True
                await self._safe_edit(
                    msg, self._t("scanning_supplement"),
                    self._t("scanning_supplement_safe"),
                    tl.DocumentInvalidError)
        except (tl.ChatAdminRequiredError, AttributeError, TypeError,
                ValueError):
            scan_messages_mode = True
            await self._safe_edit(
                msg, self._t("scanning_messages_only"),
                self._t("scanning_messages_only_safe"),
                tl.DocumentInvalidError)
        if scan_messages_mode:
            async for m in self.client.iter_messages(chat, limit=msgs_limit):
                if m.from_id and hasattr(m.from_id, 'user_id'):
                    user_ids.add(m.from_id.user_id)
        found_users = []
        base_delay_min, base_delay_max, flood_penalty = 0.5, 1.5, 0.0
        for user_id in user_ids:
            try:
                user = await self.client.get_entity(user_id)
                if user.bot or user.is_self:
                    continue
            except Exception:
                continue
            await asyncio.sleep(random.uniform(
                base_delay_min + flood_penalty,
                base_delay_max + flood_penalty))
            while True:
                try:
                    all_gifts = await self.client(
                        tl.GetSavedStarGiftsRequest(
                            peer=user, offset="", limit=100))
                    if gifts := [g for g in all_gifts.gifts
                                 if isinstance(g.gift, tl.StarGiftUnique)]:
                        raw_name = tl.get_display_name(user)
                        s_name = re.sub(
                            r'[\u2066-\u2069\u200e\u200f\u202a-\u202e'
                            r'\u3164\u115f\u2800]', '', raw_name).strip()
                        link_text = (
                            f"@{user.username}"
                            if not s_name and user.username
                            else (f"User ID: {user.id}" if not s_name
                                  else html.escape(s_name)))
                        link = (
                            f'<a href="https://t.me/{user.username}">'
                            f'{link_text}</a>'
                            if user.username
                            else f'<a href="tg://user?id={user.id}">'
                                 f'{link_text}</a>')
                        p_icon = (self._t('premium_star')
                                  if getattr(user, 'premium', False)
                                  else "")
                        found_users.append(
                            f"• {p_icon} {link}  -  {len(gifts)}")
                    break
                except tl.FloodWaitError as e:
                    try:
                        current_text = (await self.client.get_messages(
                            msg.chat_id, ids=msg.id)).text
                    except Exception:
                        current_text = ""
                    premium_text = current_text + self._t(
                        "flood_wait").format(e.seconds)
                    safe_text = current_text + self._t(
                        "flood_wait_safe").format(e.seconds)
                    await self._safe_edit(msg, premium_text, safe_text,
                                          tl.DocumentInvalidError)
                    flood_penalty += 0.2
                    await asyncio.sleep(e.seconds)
                    continue
                except Exception:
                    break
        if not found_users:
            await self._safe_edit(msg, self._t("no_users_found"),
                                  self._t("no_users_found"),
                                  tl.DocumentInvalidError)
            return
        user_list = "\n".join(found_users)
        response_text = (
            f"{self._t('header')}\n"
            f"<blockquote expandable>{user_list}</blockquote>")
        safe_list = [line.replace(self._t("premium_star"), "⭐️")
                     for line in found_users]
        safe_user_list = '\n'.join(safe_list)
        response_text_safe = (
            f"{self._t('header_safe')}\n"
            f"<blockquote expandable>{safe_user_list}</blockquote>")
        await self._safe_edit(msg, response_text, response_text_safe,
                              tl.DocumentInvalidError)
