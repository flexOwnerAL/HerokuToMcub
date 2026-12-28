# name: FirstComment
# author: @ReMMods, @KaguraReMM, @remiuc && ported to mcub by @rootslop
# version: 1.0.1
# description: Автокомментарии под постами в каналах (нативный порт под MCUB)
# meta banner: https://github.com/KaguraReMM/presidential/raw/refs/heads/main/Picsart_26-12-24_01-52-46-154.png
# meta pic: https://github.com/KaguraReMM/presidential/raw/refs/heads/main/Picsart_26-12-24_01-52-46-154.png
"""
FirstComment — нативный MCUB-fork порт модуля автокомментариев.

Что делает: следит за постами выбранных каналов и сам пишет первый
комментарий в привязанную группу обсуждений. Текст выбирается случайно
из общего пула или из личного пула канала. Премиум-эмодзи в текстах и
в сообщениях модуля — в href-форме <a href="tg://emoji?id=...">.

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import math
import random
import re
import time
from collections import deque
from datetime import datetime
from functools import wraps
from typing import Any

from telethon.errors import (
    ChannelPrivateError,
    ChatWriteForbiddenError,
    FloodWaitError,
    MsgIdInvalidError,
    UserBannedInChannelError,
    UserNotParticipantError,
)
from telethon.tl.functions.channels import GetFullChannelRequest, GetParticipantRequest
from telethon.tl.functions.messages import GetDiscussionMessageRequest
from telethon.tl.types import Channel, MessageEntityCustomEmoji
from telethon.utils import get_peer_id

from core.lib.loader.module_base import ModuleBase, command, watcher
from core.lib.loader.module_config import ConfigValue, ModuleConfig, String

logger = logging.getLogger(__name__)

SUB_CHANNEL = "ReMMods"
SUB_CACHE_TTL = 120.0
SUB_FAIL_TTL = 15.0

# Премиум-эмодзи Material Expressive, реальные ID.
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
# Rich-форма игнорирует href, там нужен tg-emoji внутри ссылки.
EMOJI_RICH = {
    key: (f'<a href="tg://emoji?id={emoji_id}">'
          f'<tg-emoji emoji-id="{emoji_id}">{char}</tg-emoji></a>')
    for key, (emoji_id, char) in _EMOJI_IDS.items()
}


def _ce(key: str) -> str:
    """Премиум-эмодзи в href-форме для хранения в тексте комментария."""
    emoji_id, char = _EMOJI_IDS[key]
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


_HREF_EMOJI_RE = re.compile(
    r'<a\s+href=["\']tg://emoji\?id=(\d+)["\']\s*>(.*?)</a>', re.S)
_TG_EMOJI_RE = re.compile(
    r'<tg-emoji\s+emoji-id=["\']?(\d+)["\']?\s*>(.*?)</tg-emoji>', re.S)
_BROKEN_CLOSE_RE = re.compile(r"</\s*tg[-_]?emoji\s*>?", re.I)
_BROKEN_OPEN_RE = re.compile(
    r'<\s*tg[-_]?emoji\s+emoji-id=["\']?(\d+)["\']?\s*>', re.I)
_TAG_RE = re.compile(r"<[^>]+>")


def _utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def _normalize_markup(text: str) -> str:
    """Любую форму премиум-эмодзи приводим к href-форме хранения."""
    if not text:
        return ""
    s = _BROKEN_CLOSE_RE.sub("</tg-emoji>", str(text))
    if "<tg-emoji" in s and "</tg-emoji>" not in s:
        s = _BROKEN_OPEN_RE.sub(r'<tg-emoji emoji-id="\1">✨</tg-emoji>', s)
    s = _TG_EMOJI_RE.sub(
        lambda m: f'<a href="tg://emoji?id={m.group(1)}">'
                  f'{_TAG_RE.sub("", m.group(2)).strip() or "✨"}</a>', s)
    return s


def _extract_arg_with_emoji(message, skip_tokens: int = 0) -> str:
    """Аргумент команды с премиум-эмодзи, сохранёнными href-разметкой."""
    raw = getattr(message, "raw_text", None) or getattr(message, "text", "") or ""
    parts = raw.split(maxsplit=skip_tokens + 1)
    if len(parts) <= skip_tokens + 1:
        return ""
    arg = parts[skip_tokens + 1]
    start_char = raw.find(arg)
    if start_char == -1:
        return _normalize_markup(arg)
    entities = getattr(message, "entities", None) or []
    customs = [e for e in entities if isinstance(e, MessageEntityCustomEmoji)]
    if not customs:
        return _normalize_markup(arg)
    base_u16 = _utf16_len(raw[:start_char])
    arg_u16_end = base_u16 + _utf16_len(arg)
    arg_u16 = arg.encode("utf-16-le")
    repls = []
    for e in sorted(customs, key=lambda x: x.offset):
        e_start, e_end = e.offset, e.offset + e.length
        if e_start < base_u16 or e_end > arg_u16_end:
            continue
        rel_start, rel_end = (e_start - base_u16) * 2, (e_end - base_u16) * 2
        char = arg_u16[rel_start:rel_end].decode("utf-16-le", errors="replace")
        repls.append((rel_start, rel_end, e.document_id, char))
    if not repls:
        return _normalize_markup(arg)
    chunks, cursor = [], 0
    for rel_start, rel_end, doc_id, char in repls:
        chunks.append(arg_u16[cursor:rel_start].decode("utf-16-le", errors="replace"))
        chunks.append(f'<a href="tg://emoji?id={doc_id}">{char}</a>')
        cursor = rel_end
    chunks.append(arg_u16[cursor:].decode("utf-16-le", errors="replace"))
    return _normalize_markup("".join(chunks))


def _format_preview(text: str) -> str:
    """Текст для показа в сообщении модуля: href-эмодзи живые, остальное экранировано."""
    norm = _normalize_markup(text)
    out, pos = [], 0
    for m in _HREF_EMOJI_RE.finditer(norm):
        out.append(html.escape(norm[pos:m.start()]))
        inner = html.escape(_TAG_RE.sub("", m.group(2)).strip() or "✨")
        out.append(f'<a href="tg://emoji?id={m.group(1)}">{inner}</a>')
        pos = m.end()
    out.append(html.escape(norm[pos:]))
    return "".join(out)


def _render_comment(text: str):
    """Текст комментария -> (plain, entities) с настоящими custom emoji."""
    norm = _normalize_markup(text)
    entities, out, pos = [], [], 0
    for m in _HREF_EMOJI_RE.finditer(norm):
        out.append(_TAG_RE.sub("", norm[pos:m.start()]))
        inner = _TAG_RE.sub("", m.group(2)).strip() or "✨"
        entities.append(MessageEntityCustomEmoji(
            offset=_utf16_len("".join(out)),
            length=_utf16_len(inner),
            document_id=int(m.group(1)),
        ))
        out.append(inner)
        pos = m.end()
    out.append(_TAG_RE.sub("", norm[pos:]))
    return "".join(out), entities


def _bare_id(cid) -> str:
    s = str(int(cid))
    return s[4:] if s.startswith("-100") else str(abs(int(cid)))


def _marked_id(cid) -> int:
    return int(f"-100{_bare_id(cid)}")


def _fmt_time(ts) -> str:
    if not ts:
        return "ещё не отправлялось"
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%d.%m.%Y %H:%M:%S")
    except (ValueError, TypeError, OSError):
        return "ещё не отправлялось"


def require_sub(func):
    @wraps(func)
    async def wrapper(self, event, *args, **kwargs):
        if not await self._check_sub():
            await self.edit(event, self._strings()["no_sub"], as_html=True)
            return
        return await func(self, event, *args, **kwargs)
    return wrapper


_DEFAULT_TEXTS = [
    f"Первый! {_ce('send')}",
    f"Топ пост {_ce('sparkle')}",
    f"Интересно {_ce('green')}",
]


class FirstComment(ModuleBase):
    name = "FirstComment"
    version = "1.0.1"
    author = "@ReMMods, @KaguraReMM, @remiuc && ported to mcub by @rootslop"
    banner = "https://github.com/KaguraReMM/presidential/raw/refs/heads/main/Picsart_26-12-24_01-52-46-154.png"
    description = {
        "ru": "Автокомментарии под постами в каналах (ускоренная версия)",
        "en": "Auto-comments under channel posts (fast version)",
    }

    # Тексты — по одному в строке, задержка — секунды (можно дробную).
    config = ModuleConfig(
        ConfigValue(
            "texts",
            "\n".join(_DEFAULT_TEXTS),
            description="Общий список текстов, по одному в строке",
            validator=String(),
        ),
        ConfigValue(
            "delay",
            "0",
            description="Задержка перед отправкой комментария, сек (0-60)",
            validator=String(),
        ),
    )

    strings = {
        "ru": {
            "cmd_fchelp": "Инструкция по использованию модуля",
            "cmd_fctoggle": "Вкл/выкл автокомментирование",
            "cmd_fcadd": "<@username/id> — добавить канал",
            "cmd_fcdel": "[<@username/id>] — панель удаления или удалить канал",
            "cmd_fclist": "Полная информация о каналах и текстах",
            "cmd_fctext": "<текст> — заменить общий пул на один текст",
            "cmd_fcaddtext": "<текст> — добавить текст в общий пул",
            "cmd_fccleartexts": "Очистить общие тексты",
            "cmd_fcclearalltexts": "Очистить вообще все тексты (общие и всех каналов)",
            "cmd_fcchaddtext": "<@username/id> <текст> — добавить текст для канала",
            "cmd_fcchcleartexts": "<@username/id> — очистить тексты канала",
            "cmd_fcdelay": "<сек> — задержка перед отправкой (0-60)",
        },
        "en": {
            "cmd_fchelp": "How to use the module",
            "cmd_fctoggle": "Enable/disable auto-comments",
            "cmd_fcadd": "<@username/id> — add a channel",
            "cmd_fcdel": "[<@username/id>] — removal panel or remove a channel",
            "cmd_fclist": "Full info about channels and texts",
            "cmd_fctext": "<text> — replace the shared pool with one text",
            "cmd_fcaddtext": "<text> — add a text to the shared pool",
            "cmd_fccleartexts": "Clear shared texts",
            "cmd_fcclearalltexts": "Clear all texts (shared and per-channel)",
            "cmd_fcchaddtext": "<@username/id> <text> — add a text for a channel",
            "cmd_fcchcleartexts": "<@username/id> — clear a channel's texts",
            "cmd_fcdelay": "<sec> — delay before sending (0-60)",
        },
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.channels: list[int] = []
        self.active = True
        self.channel_texts: dict[str, list] = {}
        self.channel_meta: dict[str, dict] = {}
        self.last_sent: dict[str, float] = {}
        self._seen_groups = deque(maxlen=128)
        self._commented_posts = deque(maxlen=256)
        self._sub_ok = False
        self._sub_check_until = 0.0
        self._sub_lock = asyncio.Lock()
        self._me_id = None
        self._channel_set: set[str] = set()
        self._linked_to_channel: dict[str, str] = {}
        self._channel_to_linked: dict[str, str] = {}
        self._save_task: asyncio.Task | None = None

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

    def _strings(self) -> dict:
        p = self._p()
        return {
            "no_sub": (
                f"{EMOJI['warning']} <b>Для использования модуля нужна обязательная "
                f"подписка на канал разработчика!</b>\n"
                f"{EMOJI['link']} Подпишись: https://t.me/{SUB_CHANNEL}"
            ),
            "enabled": f"{EMOJI['check']} <b>Автокомментарии включены.</b>",
            "disabled": f"{EMOJI['shield']} <b>Автокомментарии выключены.</b>",
            "added": f"{EMOJI['check']} <b>Канал {{}} добавлен.</b>",
            "already": f"{EMOJI['warning']} <b>Канал {{}} уже в списке.</b>",
            "removed": f"{EMOJI['error']} <b>Канал {{}} и его личные тексты удалены.</b>",
            "not_found": f"{EMOJI['warning']} <b>Канал не найден в списке.</b>",
            "not_channel": f"{EMOJI['warning']} <b>Указанный чат не является каналом.</b>",
            "no_args": f"{EMOJI['sparkle']} <b>Укажи @username или ID канала.</b>",
            "text_set": f"{EMOJI['file']} <b>Общий текст обновлён:</b>\n{{}}",
            "text_added": f"{EMOJI['sparkle']} <b>Текст добавлен в общий пул (<code>{{}}</code>):</b>\n{{}}",
            "texts_cleared": f"{EMOJI['error']} <b>Общий список текстов очищен.</b>",
            "all_texts_cleared": f"{EMOJI['error']} <b>Все тексты (общие и по всем каналам) полностью очищены.</b>",
            "ch_text_added": f"{EMOJI['sparkle']} <b>Текст добавлен для {{}} (<code>{{}}</code>):</b>\n{{}}",
            "ch_texts_cleared": f"{EMOJI['error']} <b>Личные тексты для {{}} очищены.</b>",
            "delay_set": f"{EMOJI['clock']} <b>Задержка: <code>{{}}</code> сек.</b>",
            "list_empty": f"{EMOJI['folder']} <b>Список каналов пуст.</b>",
            "bad_delay": f"{EMOJI['warning']} <b>Укажи число от 0 до 60 (например, 0 или 1.5).</b>",
            "del_panel": (
                f"{EMOJI_RICH['error']} <b>Выбери канал для удаления</b><br/>"
                "<i>Вместе с каналом очистятся и его личные тексты.</i>"
            ),
            "help": (
                f"{EMOJI['send']} <b>Инструкция FirstComment</b>\n\n"
                f"{EMOJI['link']} <b>Обязательная подписка:</b> https://t.me/{SUB_CHANNEL}\n\n"
                f"{EMOJI['search']} <b>Каналы:</b>\n"
                f"• <code>{p}fcadd @chan / id</code> — добавить канал\n"
                f"• <code>{p}fcdel</code> — панель удаления каналов\n"
                f"• <code>{p}fcdel @chan / id</code> — сразу удалить канал и его тексты\n"
                f"• <code>{p}fclist</code> — полная информация: каналы, тексты, последняя отправка\n"
                f"• <code>{p}fctoggle</code> — вкл/выкл автокомменты\n\n"
                f"{EMOJI['file']} <b>Тексты:</b>\n"
                f"• <code>{p}fctext текст</code> — заменить общий пул на один текст\n"
                f"• <code>{p}fcaddtext текст</code> — дописать текст в общий пул\n"
                f"• <code>{p}fccleartexts</code> — очистить общие тексты\n"
                f"• <code>{p}fcchaddtext @chan текст</code> — дописать личный текст каналу\n"
                f"• <code>{p}fcchcleartexts @chan</code> — очистить личные тексты канала\n"
                f"• <code>{p}fcclearalltexts</code> — очистить вообще все тексты (общие и всех каналов)\n\n"
                f"{EMOJI['settings']} <b>Настройки:</b>\n"
                f"• <code>{p}fcdelay сек</code> — задержка перед отправкой (0-60)\n\n"
                f"{EMOJI['warning']} <b>Важно для скорости:</b> чтобы комментарии отправлялись "
                "быстрее, нужно состоять в группе обсуждений канала. Если не быть в группе, "
                "отправка может задержаться.\n\n"
                f"{EMOJI['sparkle']} <b>Примеры:</b>\n"
                f"• Обычный текст: <code>{p}fctext Первый пост</code>\n"
                f"• С прем-эмодзи: <code>{p}fctext Первый</code> {EMOJI['send']} — просто вставь эмодзи прямо в сообщение"
            ),
        }

    def _texts(self) -> list[str]:
        try:
            raw = self.config.get("texts")
        except Exception:
            raw = None
        if isinstance(raw, (list, tuple)):
            return [_normalize_markup(str(t)) for t in raw if str(t).strip()]
        return [_normalize_markup(line) for line in str(raw or "").splitlines()
                if line.strip()]

    def _delay(self) -> float:
        try:
            val = float(str(self.config.get("delay") or "0").replace(",", "."))
        except (TypeError, ValueError):
            return 0.0
        return val if math.isfinite(val) and 0.0 <= val <= 60.0 else 0.0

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

    async def _set_texts(self, texts: list[str]) -> None:
        await self._set_config("texts", "\n".join(texts))

    # ---------- state ----------
    async def _load_state(self) -> None:
        try:
            raw = await self.db.db_get(self.name, "state")
            data = json.loads(raw) if isinstance(raw, str) and raw.strip() else {}
        except Exception:
            data = {}
        if not isinstance(data, dict):
            data = {}
        self.channels = [int(x) for x in data.get("channels", [])]
        self.active = bool(data.get("active", True))
        self.channel_texts = dict(data.get("channel_texts", {}))
        self.channel_meta = dict(data.get("channel_meta", {}))
        self.last_sent = dict(data.get("last_sent", {}))
        self._rebuild_channel_set()

    async def _save_state(self) -> None:
        try:
            await self.db.db_set(self.name, "state", json.dumps({
                "channels": self.channels,
                "active": self.active,
                "channel_texts": self.channel_texts,
                "channel_meta": self.channel_meta,
                "last_sent": self.last_sent,
            }, ensure_ascii=False))
        except Exception:
            logger.warning("FirstComment state save failed")

    def _schedule_save(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._save_task and not self._save_task.done():
            return
        self._save_task = loop.create_task(self._save_state())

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
        asyncio.create_task(self._warm_up())

    async def on_unload(self) -> None:
        if self._save_task and not self._save_task.done():
            self._save_task.cancel()
        await super().on_unload()

    def _rebuild_channel_set(self) -> None:
        self._channel_set = {_bare_id(c) for c in self.channels}

    async def _warm_up(self) -> None:
        await self._check_sub()
        for cid in list(self.channels):
            await self._resolve_linked_chat(cid)

    async def _resolve_linked_chat(self, cid: int) -> None:
        bare_ch = _bare_id(cid)
        try:
            ent = await self.client.get_input_entity(cid)
            full = await self.client(GetFullChannelRequest(ent))
            linked_id = getattr(full.full_chat, "linked_chat_id", None)
            if linked_id:
                bare_linked = _bare_id(linked_id)
                self._linked_to_channel[bare_linked] = bare_ch
                self._channel_to_linked[bare_ch] = bare_linked
        except Exception as e:
            logger.debug("FirstComment linked chat resolve for %s: %s", cid, e)

    async def _check_sub(self, force: bool = False) -> bool:
        now = time.monotonic()
        if not force and now < self._sub_check_until:
            return self._sub_ok
        async with self._sub_lock:
            now = time.monotonic()
            if not force and now < self._sub_check_until:
                return self._sub_ok
            try:
                me_id = self._me_id or (await self.client.get_me()).id
                self._me_id = me_id
                await self.client(GetParticipantRequest(SUB_CHANNEL, me_id))
                self._sub_ok = True
                self._sub_check_until = now + SUB_CACHE_TTL
                return True
            except UserNotParticipantError:
                self._sub_ok = False
                self._sub_check_until = now + SUB_FAIL_TTL
                return False
            except FloodWaitError as e:
                self._sub_ok = False
                self._sub_check_until = now + min(float(e.seconds), 60.0)
                return False
            except Exception as e:
                logger.warning("FirstComment sub check failed: %s", e)
                self._sub_ok = False
                self._sub_check_until = now + SUB_FAIL_TTL
                return False

    # ---------- channels ----------
    def _save_meta(self, cid: int, ent) -> dict:
        key = str(_marked_id(cid))
        meta = {
            "title": getattr(ent, "title", None) or "",
            "username": getattr(ent, "username", None) or "",
        }
        self.channel_meta[key] = meta
        self._schedule_save()
        return meta

    async def _get_meta(self, cid: int) -> dict:
        key = str(_marked_id(cid))
        meta = self.channel_meta.get(key)
        if meta and (meta.get("title") or meta.get("username")):
            return meta
        try:
            ent = await self.client.get_entity(cid)
            return self._save_meta(cid, ent)
        except Exception:
            return {"title": "", "username": ""}

    async def _channel_display(self, cid: int) -> str:
        meta = await self._get_meta(cid)
        title, username = meta.get("title") or "", meta.get("username") or ""
        if title and username:
            return f"<b>{html.escape(title)}</b> (@{html.escape(username)})"
        if username:
            return f"<b>@{html.escape(username)}</b>"
        if title:
            return f"<b>{html.escape(title)}</b>"
        return f"<code>{cid}</code>"

    async def _channel_btn_label(self, cid: int) -> str:
        meta = await self._get_meta(cid)
        username, title = meta.get("username") or "", meta.get("title") or ""
        label = f"@{username}" if username else (title or str(cid))
        if len(label) > 28:
            label = label[:27] + "…"
        return f"🗑 {label}"

    async def _parse_channel(self, raw: str, fallback_int: bool = False) -> int:
        raw = raw.strip()
        if (raw.startswith("-100") and raw[4:].isdigit()) or raw.isdigit():
            cid = int(raw) if raw.startswith("-100") else int(f"-100{raw}")
            try:
                ent = await self.client.get_entity(cid)
                if isinstance(ent, Channel):
                    self._save_meta(cid, ent)
            except Exception:
                pass
            return cid
        try:
            ent = await self.client.get_entity(raw)
            if not isinstance(ent, Channel):
                raise TypeError("not_channel")
            cid = get_peer_id(ent)
            self._save_meta(cid, ent)
            return cid
        except TypeError:
            raise
        except Exception:
            if fallback_int and raw.lstrip("-").isdigit():
                return _marked_id(int(raw))
            raise

    def _has_channel(self, chat_id: int) -> bool:
        return _bare_id(chat_id) in self._channel_set

    def _ch_key(self, chat_id: int) -> str:
        target = _bare_id(chat_id)
        for k in self.channel_texts:
            try:
                if _bare_id(k) == target:
                    return k
            except (ValueError, TypeError):
                continue
        return str(_marked_id(chat_id))

    def _remove_channel_data(self, cid: int) -> bool:
        target = _bare_id(cid)
        match = next((c for c in self.channels if _bare_id(c) == target), None)
        if match is None:
            return False
        self.channels.remove(match)
        self._rebuild_channel_set()
        linked = self._channel_to_linked.pop(target, None)
        if linked:
            self._linked_to_channel.pop(linked, None)
        for store in (self.channel_texts, self.channel_meta, self.last_sent):
            for k in list(store):
                if k == "_global":
                    continue
                try:
                    if _bare_id(k) == target:
                        del store[k]
                except (ValueError, TypeError):
                    continue
        self._schedule_save()
        return True

    # ---------- delete panel (rich form) ----------
    def _rich_button(self, label: str, callback, args: tuple = ()) -> str:
        try:
            return self.Button.rich.inline(
                label, callback, args=args, ttl=600,
                allow_user=self._me_id, style="danger", html_tag=True)
        except Exception:
            return f"<tg-badge>{html.escape(label)}</tg-badge>"

    async def _del_panel_text(self, prefix_text: str = "") -> str:
        parts = []
        if prefix_text:
            parts.append(f"<p>{prefix_text}</p>")
        parts.append(f"<p>{self._strings()['del_panel']}</p>")
        for cid in self.channels:
            label = await self._channel_btn_label(cid)
            parts.append(f"<p>{self._rich_button(label, self._cb_del, (cid,))}</p>")
        parts.append(f"<p>{self._rich_button('❌ Закрыть', self._cb_close)}</p>")
        return "".join(parts)

    async def _refresh_panel(self, call, text: str) -> bool:
        try:
            edit_rich = getattr(call, "edit_rich", None)
            if edit_rich is not None:
                await edit_rich(html=text)
                return True
            from core.lib.types.inline_message import InlineMessage
            await InlineMessage.from_event(call, kernel=self.kernel).edit_rich(html=text)
            return True
        except Exception as e:
            if "MessageNotModified" in type(e).__name__:
                return True
            logger.warning("FirstComment panel edit failed: %s", e)
            return False

    @staticmethod
    async def _cb_answer(call, text: str = "", alert: bool = False) -> None:
        try:
            await call.answer(text, alert=alert)
        except Exception:
            pass

    async def _cb_del(self, call, cid: int) -> None:
        if not await self._check_sub():
            await self._cb_answer(call, f"Подпишись на @{SUB_CHANNEL}!", alert=True)
            return
        label = await self._channel_display(cid)
        self._remove_channel_data(cid)
        await self._cb_answer(call, "Канал удалён")
        removed = self._strings()["removed"].format(label)
        # В rich-форме href-эмодзи не рендерится, меняем на tg-emoji форму.
        removed = _HREF_EMOJI_RE.sub(
            lambda m: (f'<a href="tg://emoji?id={m.group(1)}">'
                       f'<tg-emoji emoji-id="{m.group(1)}">{m.group(2)}</tg-emoji></a>'),
            removed)
        if not self.channels:
            await self._refresh_panel(
                call, f"<p>{removed}</p><p>{self._strings()['list_empty']}</p>")
            return
        await self._refresh_panel(call, await self._del_panel_text(removed))

    async def _cb_close(self, call) -> None:
        if not await self._check_sub():
            await self._cb_answer(call, f"Подпишись на @{SUB_CHANNEL}!", alert=True)
            return
        await self._cb_answer(call)
        try:
            await call.delete()
        except Exception:
            pass

    # ---------- commands ----------
    @command("fchelp", doc_ru="Инструкция по использованию модуля",
             doc_en="How to use the module")
    @require_sub
    async def cmd_fchelp(self, event) -> None:
        await self.edit(event, self._strings()["help"], as_html=True)

    @command("fctoggle", doc_ru="Вкл/выкл автокомментирование",
             doc_en="Enable/disable auto-comments")
    @require_sub
    async def cmd_fctoggle(self, event) -> None:
        self.active = not self.active
        await self._save_state()
        await self.edit(
            event, self._strings()["enabled" if self.active else "disabled"],
            as_html=True)

    @command("fcadd", doc_ru="<@username/id> — добавить канал",
             doc_en="<@username/id> — add a channel")
    @require_sub
    async def cmd_fcadd(self, event) -> None:
        args = (self.args_raw(event) or "").strip()
        if not args:
            await self.edit(event, self._strings()["no_args"], as_html=True)
            return
        try:
            cid = await self._parse_channel(args)
        except TypeError:
            await self.edit(event, self._strings()["not_channel"], as_html=True)
            return
        except Exception as e:
            await self.edit(
                event, f"<b>Ошибка:</b> <code>{html.escape(str(e))}</code>",
                as_html=True)
            return
        label = await self._channel_display(cid)
        if self._has_channel(cid):
            await self.edit(event, self._strings()["already"].format(label),
                            as_html=True)
            return
        self.channels.append(cid)
        self._rebuild_channel_set()
        await self._save_state()
        asyncio.create_task(self._resolve_linked_chat(cid))
        await self.edit(event, self._strings()["added"].format(label), as_html=True)

    @command("fcdel", doc_ru="[<@username/id>] — панель удаления или удалить канал",
             doc_en="[<@username/id>] — removal panel or remove a channel")
    @require_sub
    async def cmd_fcdel(self, event) -> None:
        args = (self.args_raw(event) or "").strip()
        if not args:
            if not self.channels:
                await self.edit(event, self._strings()["list_empty"], as_html=True)
                return
            text = await self._del_panel_text()
            try:
                rich_form = getattr(self.subinline, "rich_form", None)
                if rich_form is not None:
                    success, _msg = await rich_form(event.chat_id, text, ttl=600)
                    if success:
                        try:
                            await event.delete()
                        except Exception:
                            pass
                        return
            except Exception:
                logger.warning("FirstComment del panel form failed")
            lines = [f"{EMOJI['error']} <b>Выбери канал для удаления</b>"]
            for cid in self.channels:
                lines.append(
                    f"• {await self._channel_display(cid)} — "
                    f"<code>{self._p()}fcdel {cid}</code>")
            await self.edit(event, "\n".join(lines), as_html=True)
            return
        try:
            cid = await self._parse_channel(args, fallback_int=True)
        except Exception:
            cid = None
        if cid is None:
            await self.edit(event, self._strings()["not_found"], as_html=True)
            return
        label = await self._channel_display(cid)
        if not self._remove_channel_data(cid):
            await self.edit(event, self._strings()["not_found"], as_html=True)
            return
        await self.edit(event, self._strings()["removed"].format(label), as_html=True)

    @command("fclist", doc_ru="Полная информация о каналах и текстах",
             doc_en="Full info about channels and texts")
    @require_sub
    async def cmd_fclist(self, event) -> None:
        status = (f"{EMOJI['check']} Включено" if self.active
                  else f"{EMOJI['shield']} Выключено")
        global_texts = self._texts()
        parts = [
            f"{EMOJI['send']} <b>FirstComment — Сводка</b>",
            f"• <b>Статус:</b> {status}",
            f"• <b>Задержка:</b> <code>{self._delay()}</code> сек.",
            f"• <b>Последняя отправка:</b> "
            f"<code>{_fmt_time(self.last_sent.get('_global'))}</code>",
            "",
            f"{EMOJI['folder']} <b>Общие тексты (<code>{len(global_texts)}</code>):</b>",
        ]
        if global_texts:
            parts += [f"  {i}. {_format_preview(t)}"
                      for i, t in enumerate(global_texts, 1)]
        else:
            parts.append("  <i>Пусто</i>")
        parts += ["", f"{EMOJI['search']} <b>Каналы (<code>{len(self.channels)}</code>):</b>"]
        if not self.channels:
            parts.append("  <i>Список каналов пуст</i>")
        for idx, cid in enumerate(self.channels, 1):
            label = await self._channel_display(cid)
            key = self._ch_key(cid)
            ch_last = _fmt_time(self.last_sent.get(str(_marked_id(cid)))
                                or self.last_sent.get(key))
            custom = self.channel_texts.get(key) or []
            parts.append(f"\n<b>{idx}.</b> {label} [<code>{cid}</code>]")
            parts.append(f"  {EMOJI['clock']} <b>Последнее соо:</b> <code>{ch_last}</code>")
            if custom:
                parts.append(
                    f"  {EMOJI['file']} <b>Свои тексты (<code>{len(custom)}</code>):</b>")
                parts += [f"    {i}. {_format_preview(str(t))}"
                          for i, t in enumerate(custom, 1)]
            else:
                parts.append(
                    f"  {EMOJI['file']} <b>Тексты:</b> <i>общие ({len(global_texts)})</i>")
        await self.edit(event, "\n".join(parts), as_html=True)

    @command("fctext", doc_ru="<текст> — заменить общий пул на один текст",
             doc_en="<text> — replace the shared pool with one text")
    @require_sub
    async def cmd_fctext(self, event) -> None:
        text = _extract_arg_with_emoji(getattr(event, "message", event))
        if not text:
            await self.edit(event, "<b>Укажи текст.</b>", as_html=True)
            return
        await self._set_texts([text])
        await self.edit(event, self._strings()["text_set"].format(_format_preview(text)),
                        as_html=True)

    @command("fcaddtext", doc_ru="<текст> — добавить текст в общий пул",
             doc_en="<text> — add a text to the shared pool")
    @require_sub
    async def cmd_fcaddtext(self, event) -> None:
        text = _extract_arg_with_emoji(getattr(event, "message", event))
        if not text:
            await self.edit(event, "<b>Укажи текст.</b>", as_html=True)
            return
        texts = self._texts() + [text]
        await self._set_texts(texts)
        await self.edit(
            event,
            self._strings()["text_added"].format(len(texts), _format_preview(text)),
            as_html=True)

    @command("fccleartexts", doc_ru="Очистить общие тексты",
             doc_en="Clear shared texts")
    @require_sub
    async def cmd_fccleartexts(self, event) -> None:
        await self._set_texts([])
        await self.edit(event, self._strings()["texts_cleared"], as_html=True)

    @command("fcclearalltexts",
             doc_ru="Очистить вообще все тексты (общие и всех каналов)",
             doc_en="Clear all texts (shared and per-channel)")
    @require_sub
    async def cmd_fcclearalltexts(self, event) -> None:
        await self._set_texts([])
        self.channel_texts = {}
        await self._save_state()
        await self.edit(event, self._strings()["all_texts_cleared"], as_html=True)

    @command("fcchaddtext", doc_ru="<@username/id> <текст> — добавить текст для канала",
             doc_en="<@username/id> <text> — add a text for a channel")
    @require_sub
    async def cmd_fcchaddtext(self, event) -> None:
        parts = (self.args_raw(event) or "").split(maxsplit=1)
        if len(parts) < 2:
            await self.edit(
                event, f"<code>{self._p()}fcchaddtext @channel текст</code>",
                as_html=True)
            return
        text = _extract_arg_with_emoji(getattr(event, "message", event), skip_tokens=1)
        try:
            cid = await self._parse_channel(parts[0])
        except TypeError:
            await self.edit(event, self._strings()["not_channel"], as_html=True)
            return
        except Exception as e:
            await self.edit(
                event, f"<b>Ошибка:</b> <code>{html.escape(str(e))}</code>",
                as_html=True)
            return
        key = self._ch_key(cid)
        pool = list(self.channel_texts.get(key, [])) + [text]
        self.channel_texts[key] = pool
        await self._save_state()
        label = await self._channel_display(cid)
        await self.edit(
            event,
            self._strings()["ch_text_added"].format(label, len(pool),
                                                    _format_preview(text)),
            as_html=True)

    @command("fcchcleartexts", doc_ru="<@username/id> — очистить тексты канала",
             doc_en="<@username/id> — clear a channel's texts")
    @require_sub
    async def cmd_fcchcleartexts(self, event) -> None:
        args = (self.args_raw(event) or "").strip()
        if not args:
            await self.edit(event, self._strings()["no_args"], as_html=True)
            return
        try:
            cid = await self._parse_channel(args, fallback_int=True)
        except Exception:
            await self.edit(event, self._strings()["no_args"], as_html=True)
            return
        key = self._ch_key(cid)
        if key in self.channel_texts:
            del self.channel_texts[key]
            await self._save_state()
        label = await self._channel_display(cid)
        await self.edit(event, self._strings()["ch_texts_cleared"].format(label),
                        as_html=True)

    @command("fcdelay", doc_ru="<сек> — задержка перед отправкой (0-60)",
             doc_en="<sec> — delay before sending (0-60)")
    @require_sub
    async def cmd_fcdelay(self, event) -> None:
        args = (self.args_raw(event) or "").strip()
        try:
            val = float(args.replace(",", "."))
            if not math.isfinite(val) or not (0.0 <= val <= 60.0):
                raise ValueError
        except (ValueError, AttributeError):
            await self.edit(event, self._strings()["bad_delay"], as_html=True)
            return
        await self._set_config("delay", str(val))
        await self.edit(event, self._strings()["delay_set"].format(val), as_html=True)

    # ---------- commenting ----------
    def _get_texts_for_channel(self, bare_ch: str) -> list[str]:
        marked = int(f"-100{bare_ch}")
        ch_texts = self.channel_texts.get(self._ch_key(marked))
        raw_list = list(ch_texts) if ch_texts else self._texts()
        return [_normalize_markup(str(t)) for t in raw_list if str(t).strip()]

    async def _send_comment_raw(self, peer, reply_to_id: int, texts: list,
                                bare_ch: str) -> None:
        plain, ents = _render_comment(random.choice(texts))
        await self.client.send_message(
            peer, plain, formatting_entities=ents or None, reply_to=reply_to_id)
        now = time.time()
        self.last_sent[f"-100{bare_ch}"] = now
        self.last_sent["_global"] = now
        self._schedule_save()

    async def _get_discussion(self, peer, msg_id: int, retry: bool):
        delays = (0.05, 0.1, 0.2, 0.3) if retry else ()
        for attempt in range(len(delays) + 1):
            try:
                disc = await self.client(
                    GetDiscussionMessageRequest(peer=peer, msg_id=msg_id))
                if disc.messages:
                    return disc.messages[0]
            except MsgIdInvalidError:
                pass
            if attempt < len(delays):
                await asyncio.sleep(delays[attempt])
        return None

    async def _input_peer(self, chat_id):
        try:
            return await self.client.get_input_entity(chat_id)
        except Exception:
            return chat_id

    @watcher()
    async def fc_watcher(self, event) -> None:
        if not self.active or not self.channels:
            return
        message = getattr(event, "message", event)
        if getattr(message, "action", None):
            return
        chat_id = getattr(event, "chat_id", None) or getattr(message, "chat_id", None)
        if not chat_id:
            return
        bare_chat = _bare_id(chat_id)

        # 1. FAST PATH: пост переслан напрямую в привязанный чат комментариев.
        if bare_chat in self._linked_to_channel:
            fwd = getattr(message, "fwd_from", None)
            if not fwd or not getattr(fwd, "channel_post", None):
                return
            expected_ch = self._linked_to_channel[bare_chat]
            from_id = getattr(fwd, "from_id", None)
            if from_id is not None:
                fwd_bare = _bare_id(get_peer_id(from_id))
            elif getattr(message, "sender_id", None):
                fwd_bare = _bare_id(message.sender_id)
            else:
                fwd_bare = None
            if fwd_bare != expected_ch:
                return
            post_key = (expected_ch, fwd.channel_post)
            if post_key in self._commented_posts:
                return
            if getattr(message, "grouped_id", None):
                if message.grouped_id in self._seen_groups:
                    return
                self._seen_groups.append(message.grouped_id)
            if not await self._check_sub():
                return
            texts = self._get_texts_for_channel(expected_ch)
            if not texts:
                return
            self._commented_posts.append(post_key)
            delay = self._delay()
            if delay > 0:
                await asyncio.sleep(delay)
            peer = getattr(message, "peer_id", None) or chat_id
            try:
                await self._send_comment_raw(peer, message.id, texts, expected_ch)
            except FloodWaitError as e:
                if e.seconds <= 60:
                    await asyncio.sleep(e.seconds)
                    try:
                        await self._send_comment_raw(peer, message.id, texts, expected_ch)
                    except Exception:
                        pass
            except (ChatWriteForbiddenError, MsgIdInvalidError, ChannelPrivateError,
                    UserBannedInChannelError):
                pass
            except Exception as e:
                logger.exception("FirstComment fast-path error in %s: %s", expected_ch, e)
            return

        # 2. FALLBACK PATH: пост в самом канале.
        if bare_chat not in self._channel_set:
            return
        is_channel = getattr(message, "is_channel", None)
        if is_channel is None:
            is_channel = type(getattr(message, "peer_id", None)).__name__ == "PeerChannel"
        if not is_channel or getattr(message, "is_group", False):
            return
        post_key = (bare_chat, message.id)
        if post_key in self._commented_posts:
            return
        if getattr(message, "grouped_id", None):
            if message.grouped_id in self._seen_groups:
                return
            self._seen_groups.append(message.grouped_id)
        if not await self._check_sub():
            return
        texts = self._get_texts_for_channel(bare_chat)
        if not texts:
            return
        delay = self._delay()
        if delay > 0:
            await asyncio.sleep(delay)
        elif bare_chat in self._channel_to_linked:
            await asyncio.sleep(0.2)
            if post_key in self._commented_posts:
                return
        if post_key in self._commented_posts:
            return
        self._commented_posts.append(post_key)
        peer = await self._input_peer(chat_id)
        try:
            msg_obj = await self._get_discussion(peer, message.id, retry=(delay == 0))
            if not msg_obj:
                return
            try:
                await self._send_comment_raw(msg_obj.peer_id, msg_obj.id, texts, bare_chat)
            except FloodWaitError as e:
                if e.seconds <= 60:
                    await asyncio.sleep(e.seconds)
                    await self._send_comment_raw(
                        msg_obj.peer_id, msg_obj.id, texts, bare_chat)
        except FloodWaitError as e:
            if e.seconds <= 60:
                await asyncio.sleep(e.seconds)
                try:
                    msg_obj = await self._get_discussion(peer, message.id, retry=False)
                    if msg_obj:
                        await self._send_comment_raw(
                            msg_obj.peer_id, msg_obj.id, texts, bare_chat)
                except (ChatWriteForbiddenError, MsgIdInvalidError, ChannelPrivateError,
                        UserBannedInChannelError, FloodWaitError):
                    pass
        except (ChatWriteForbiddenError, MsgIdInvalidError, ChannelPrivateError,
                UserBannedInChannelError):
            pass
        except Exception as e:
            logger.exception("FirstComment error in %s: %s", chat_id, e)
