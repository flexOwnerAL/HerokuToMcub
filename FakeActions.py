# meta developer: @Scp079Modules && ported to mcub by @rootslop

# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/FakeActions.jpeg

# name: FakeActions
# author: @Scp079Modules && ported to mcub by @rootslop
# version: 1.0.2
# description: Имитация действий в Telegram: typing, запись, загрузка, хаос, зеркало, скриншот (нативный порт под MCUB)
# License: MIT - You can modify this file but must keep author credit
"""
FakeActions — нативный MCUB-fork порт модуля Scp079Modules.

Имитирует статусы в чате (печатает, записывает голосовое/кружочек,
загружает файл с прогрессом и т.д.), режим хаоса со сменой статусов,
зеркалирование статусов собеседника и уведомление о скриншоте в ЛС.
Список зеркальных чатов хранится в БД MCUB, настройки — в конфиге модуля
(значения строковые, парсятся с клампом как в оригинальных валидаторах).
Премиум-эмодзи — в href-форме <a href="tg://emoji?id=...">, ID реальные
(из готовых MCUB-портов), в оригинале премиум-эмодзи не было.

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import random
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Set, Tuple

from telethon import events
from telethon.errors import FloodWaitError, RPCError
from telethon.tl import functions, types

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import ConfigValue, ModuleConfig, String

logger = logging.getLogger(__name__)


def _ce(emoji_id: str, char: str) -> str:
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


# Реальные ID премиум-эмодзи (Material Expressive / готовые MCUB-порты).
EMOJI = {
    "error": _ce("5352826511328061481", "✖️"),
    "warning": _ce("5409235172979672859", "⚠️"),
    "check": _ce("5118861066981344121", "✅"),
    "clock": _ce("5418384076090420168", "⏳"),
    "sparkle": _ce("5352775628850505976", "💫"),
}


def _esc(value: Any) -> str:
    return html.escape(str(value))


ACTION_REFRESH_INTERVAL = 4.5


def _build_action_factory() -> Dict[str, Tuple[str, Callable[[int], types.TypeSendMessageAction]]]:
    """Map action keys to (human label, factory(progress) -> SendMessageAction)."""
    return {
        "typing": ("⌨️ typing", lambda _: types.SendMessageTypingAction()),
        "voice": ("🎙️ record-voice", lambda _: types.SendMessageRecordAudioAction()),
        "audio": ("🎵 upload-audio", lambda p: types.SendMessageUploadAudioAction(progress=p)),
        "video": ("🎬 upload-video", lambda p: types.SendMessageUploadVideoAction(progress=p)),
        "rvideo": ("📹 record-video", lambda _: types.SendMessageRecordVideoAction()),
        "round": ("⚪ upload-round", lambda p: types.SendMessageUploadRoundAction(progress=p)),
        "rround": ("🔴 record-round", lambda _: types.SendMessageRecordRoundAction()),
        "photo": ("🖼️ upload-photo", lambda p: types.SendMessageUploadPhotoAction(progress=p)),
        "doc": ("📄 upload-doc", lambda p: types.SendMessageUploadDocumentAction(progress=p)),
        "sticker": ("🎭 choose-sticker", lambda _: types.SendMessageChooseStickerAction()),
        "game": ("🎮 playing-game", lambda _: types.SendMessageGamePlayAction()),
        "geo": ("📍 choose-geo", lambda _: types.SendMessageGeoLocationAction()),
        "contact": ("👤 choose-contact", lambda _: types.SendMessageChooseContactAction()),
    }


ACTIONS = _build_action_factory()
UPLOAD_ACTIONS = ("doc", "video", "photo", "audio", "round")
CHAOS_POOL = ("typing", "voice", "sticker", "rround", "game", "photo", "doc")


@dataclass
class ActiveTask:
    task: asyncio.Task
    label: str
    chat_title: str
    end_time: Optional[float]
    top_msg_id: Optional[int]


_UI = {
    "unknown_action": (
        "❌ Неизвестное действие <code>{action}</code>.\n"
        "Доступные: <code>{available}</code>"
    ),
    "invalid_time": "❌ Некорректное время. Укажи целое число >= 0 (в секундах), например <code>30</code> или <code>0</code> для бесконечного режима.",
    "fa_usage": (
        "🎭 <b>FakeActions</b>\n\n"
        "• <code>{prefix}fa &lt;действие&gt; [сек]</code> — запустить статус (0 = бесконечно)\n"
        "• <code>{prefix}fachaos [сек]</code> — режим хаоса (смена статусов)\n"
        "• <code>{prefix}faupload [тип] [сек]</code> — фейк-загрузка 0%→100%\n"
        "• <code>{prefix}famirror</code> — зеркалить статусы собеседника в этом чате\n"
        "• <code>{prefix}fastop [all]</code> — остановить статус(ы)\n"
        "• <code>{prefix}falist</code> — список активных статусов\n"
        "• <code>{prefix}scrn [кол-во]</code> — уведомление о скриншоте (только ЛС)\n\n"
        "<b>Действия:</b> <code>{available}</code>"
    ),
    "stopped_chat": "🛑 Фейк-статус в этом чате остановлен.",
    "stopped_all": "🛑 Остановлено активных статусов: {count}.",
    "nothing_to_stop": "ℹ️ Активных фейк-статусов сейчас нет.",
    "list_empty": "ℹ️ Сейчас нет запущенных фейк-статусов.",
    "list_header": "🎭 <b>Активные FakeActions ({count}):</b>\n\n",
    "list_row": "• <b>{chat}</b> — {label} ({left})",
    "left_inf": "∞",
    "left_sec": "осталось {sec}с",
    "mirror_on": "🪞 Режим зеркала <b>включён</b> для этого чата.",
    "mirror_off": "🪞 Режим зеркала <b>выключен</b> для этого чата.",
    "scrn_pm_only": "❌ <code>scrn</code> работает только в личных сообщениях (ЛС).",
    "scrn_bad_count": "❌ Некорректное количество. Укажи число от 1 до {max_scrn}.",
}

# Ведущие обычные эмодзи в ключевых сообщениях заменяем премиум-версиями.
for _key in ("unknown_action", "invalid_time", "scrn_pm_only", "scrn_bad_count"):
    _UI[_key] = _UI[_key].replace("❌", EMOJI["error"], 1)
_UI["fa_usage"] = _UI["fa_usage"].replace("🎭", EMOJI["sparkle"], 1)
_UI["list_header"] = _UI["list_header"].replace("🎭", EMOJI["sparkle"], 1)
del _key


class FakeActions(ModuleBase):
    name = "FakeActions"
    version = "1.0.1"
    author = "@Scp079Modules && ported to mcub by @rootslop"
    description = {
        "ru": "Имитация действий в Telegram (typing, запись, загрузка, хаос, зеркало, скриншот)",
        "en": "Fake Telegram actions (typing, recording, uploading, chaos, mirror, screenshot)",
    }

    # Значения строковые (как принято в MCUB-портах), диапазоны оригинала
    # соблюдаются клампом при чтении.
    config = ModuleConfig(
        ConfigValue(
            "default_time", "30",
            description="Длительность по умолчанию в секундах, если время не указано (5-3600)",
            validator=String(),
        ),
        ConfigValue(
            "max_time", "3600",
            description="Максимальная длительность в секундах (0 = без лимита, до 86400)",
            validator=String(),
        ),
        ConfigValue(
            "max_scrn", "5",
            description="Максимум уведомлений о скриншоте за один вызов scrn (1-20)",
            validator=String(),
        ),
        ConfigValue(
            "scrn_delay", "1.0",
            description="Задержка между уведомлениями о скриншоте в секундах (0.3-10)",
            validator=String(),
        ),
        ConfigValue(
            "chaos_step", "3.5",
            description="Интервал смены статуса в fachaos в секундах (1.5-10)",
            validator=String(),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_fa": "<действие> [секунды] — запустить имитацию действия (0 = бесконечно)",
            "cmd_fachaos": "[секунды] — режим хаоса (случайная смена статусов)",
            "cmd_faupload": "[doc|video|photo|audio|round] [секунды] — имитация загрузки 0%→100%",
            "cmd_fastop": "[all] — остановить фейк-статус в текущем чате или во всех",
            "cmd_falist": "Показать список всех активных фейк-статусов",
            "cmd_famirror": "Включить/выключить зеркалирование статусов в текущем чате",
            "cmd_scrn": "[кол-во] — отправить уведомление о скриншоте (только ЛС)",
        },
        "en": {
            "cmd_fa": "<action> [seconds] — start fake action (0 = infinite)",
            "cmd_fachaos": "[seconds] — chaos mode (cycles random actions)",
            "cmd_faupload": "[doc|video|photo|audio|round] [seconds] — fake upload progress 0%→100%",
            "cmd_fastop": "[all] — stop fake action in current chat or everywhere",
            "cmd_falist": "List all currently running fake actions",
            "cmd_famirror": "Toggle mirroring peer's typing/recording actions in this chat",
            "cmd_scrn": "[count] — send screenshot notification (PM only)",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._tasks: Dict[int, ActiveTask] = {}
        self._mirror_chats: Set[int] = set()
        self._mirror_cooldown: Dict[int, float] = {}
        self._owner_id: Optional[int] = None
        self._raw_handler_added = False

    # ---------- MCUB helpers ----------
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
        try:
            raw = self.args_raw(event)
            if raw:
                return str(raw)
        except Exception:
            pass
        raw = getattr(event, "raw_text", None)
        if not raw:
            raw = getattr(self._msg(event), "raw_text", "") or ""
        parts = str(raw).split(maxsplit=1)
        return parts[1] if len(parts) > 1 else ""

    def _args(self, event) -> list:
        return self._args_raw(event).split()

    async def _answer(self, target, text: str):
        """Редактируем сообщение команды (как utils.answer в оригинале)."""
        try:
            await self.edit(target, text, as_html=True)
            return target
        except Exception:
            pass
        try:
            await target.edit(text, parse_mode="html")
        except Exception as e:
            if "MessageNotModified" not in type(e).__name__:
                logger.debug("FakeActions answer failed: %s", e)
        return target

    @staticmethod
    async def _delete(message) -> None:
        try:
            await message.delete()
            return
        except Exception:
            pass
        inner = getattr(message, "message", None)
        if inner is not None and not isinstance(inner, str) and inner is not message:
            try:
                await inner.delete()
            except Exception:
                pass

    def _cfg(self, key: str, default: str = "") -> str:
        try:
            value = self.config.get(key)
        except Exception:
            value = None
        return default if value is None else str(value)

    def _cfg_int(self, key: str, default: int, lo: int, hi: int) -> int:
        try:
            value = int(float(self._cfg(key, str(default)).strip()))
        except (TypeError, ValueError):
            value = default
        return max(lo, min(hi, value))

    def _cfg_float(self, key: str, default: float, lo: float, hi: float) -> float:
        try:
            value = float(self._cfg(key, str(default)).strip().replace(",", "."))
        except (TypeError, ValueError):
            value = default
        return max(lo, min(hi, value))

    # ---------- state (зеркальные чаты) ----------
    async def _load_state(self) -> None:
        try:
            raw = await self.db.db_get(self.name, "state")
            data = json.loads(raw) if isinstance(raw, str) and raw.strip() else {}
        except Exception:
            data = {}
        if isinstance(data, dict):
            mirrors = data.get("mirror_chats") or []
            self._mirror_chats = {int(c) for c in mirrors if str(c).lstrip("-").isdigit()}

    async def _save_state(self) -> None:
        try:
            await self.db.db_set(self.name, "state", json.dumps(
                {"mirror_chats": sorted(self._mirror_chats)}))
        except Exception:
            logger.warning("FakeActions state save failed")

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
            self._owner_id = getattr(me, "id", None)
        except Exception:
            pass
        # Зеркалу нужны сырые typing-апдейты: watcher MCUB получает только
        # сообщения, поэтому вешаем Raw-хендлер прямо на Telethon-клиент
        # и снимаем его в on_unload.
        try:
            self.client.add_event_handler(self._on_raw_typing, events.Raw())
            self._raw_handler_added = True
        except Exception as e:
            logger.warning("FakeActions raw handler failed: %s", e)

    async def on_unload(self) -> None:
        if self._raw_handler_added:
            try:
                self.client.remove_event_handler(self._on_raw_typing, events.Raw())
            except Exception:
                pass
            self._raw_handler_added = False
        for chat_id in list(self._tasks.keys()):
            await self._stop_chat(chat_id)
        await super().on_unload()

    @staticmethod
    def _extract_top_msg_id(message) -> Optional[int]:
        reply_to = getattr(message, "reply_to", None)
        if reply_to and getattr(reply_to, "forum_topic", False):
            return getattr(reply_to, "reply_to_top_id", None) or getattr(
                reply_to, "reply_to_msg_id", None
            )
        return None

    async def _get_chat_title(self, message) -> str:
        try:
            chat = await message.get_chat()
            title = (
                getattr(chat, "title", None)
                or getattr(chat, "first_name", None)
                or str(message.chat_id)
            )
            return _esc(title)
        except Exception:
            return str(message.chat_id)

    def _parse_duration(self, raw: Optional[str]) -> Optional[int]:
        if raw is None:
            return self._cfg_int("default_time", 30, 5, 3600)
        if not raw.isdigit():
            return None
        val = int(raw)
        max_time = self._cfg_int("max_time", 3600, 0, 86400)
        if val > 0 and max_time > 0:
            val = min(val, max_time)
        return val

    async def _send_action(
        self,
        chat_id: int,
        action: types.TypeSendMessageAction,
        top_msg_id: Optional[int] = None,
    ) -> bool:
        try:
            await self.client(
                functions.messages.SetTypingRequest(
                    peer=chat_id,
                    action=action,
                    top_msg_id=top_msg_id,
                )
            )
            return True
        except FloodWaitError as e:
            await asyncio.sleep(e.seconds + 1)
            return True
        except RPCError:
            return False

    async def _stop_chat(self, chat_id: int) -> bool:
        entry = self._tasks.pop(chat_id, None)
        if not entry:
            return False
        entry.task.cancel()
        try:
            await entry.task
        except asyncio.CancelledError:
            pass
        await self._send_action(chat_id, types.SendMessageCancelAction(), entry.top_msg_id)
        return True

    async def _launch_task(
        self,
        message,
        label: str,
        duration: int,
        coro,
    ):
        chat_id = message.chat_id
        top_msg_id = self._extract_top_msg_id(message)
        chat_title = await self._get_chat_title(message)

        await self._stop_chat(chat_id)

        end_time = (time.monotonic() + duration) if duration > 0 else None
        task = asyncio.create_task(coro)
        self._tasks[chat_id] = ActiveTask(
            task=task,
            label=label,
            chat_title=chat_title,
            end_time=end_time,
            top_msg_id=top_msg_id,
        )

        def _cleanup(t: asyncio.Task):
            current = self._tasks.get(chat_id)
            if current and current.task is t:
                self._tasks.pop(chat_id, None)

        task.add_done_callback(_cleanup)

    # --- Worker coroutines ---

    async def _action_loop(
        self,
        chat_id: int,
        action_key: str,
        duration: int,
        top_msg_id: Optional[int],
    ):
        _, factory = ACTIONS[action_key]
        end_time = (time.monotonic() + duration) if duration > 0 else None
        try:
            while True:
                if end_time is not None and time.monotonic() >= end_time:
                    break
                ok = await self._send_action(chat_id, factory(0), top_msg_id)
                if not ok:
                    break
                sleep_for = ACTION_REFRESH_INTERVAL
                if end_time is not None:
                    sleep_for = min(sleep_for, max(0.1, end_time - time.monotonic()))
                await asyncio.sleep(sleep_for)
        finally:
            await self._send_action(chat_id, types.SendMessageCancelAction(), top_msg_id)

    async def _chaos_loop(
        self,
        chat_id: int,
        duration: int,
        top_msg_id: Optional[int],
    ):
        end_time = (time.monotonic() + duration) if duration > 0 else None
        step = self._cfg_float("chaos_step", 3.5, 1.5, 10.0)
        last_key = ""
        try:
            while True:
                if end_time is not None and time.monotonic() >= end_time:
                    break
                choices = [k for k in CHAOS_POOL if k != last_key]
                last_key = random.choice(choices)
                _, factory = ACTIONS[last_key]
                ok = await self._send_action(chat_id, factory(random.randint(10, 90)), top_msg_id)
                if not ok:
                    break
                sleep_for = step
                if end_time is not None:
                    sleep_for = min(sleep_for, max(0.1, end_time - time.monotonic()))
                await asyncio.sleep(sleep_for)
        finally:
            await self._send_action(chat_id, types.SendMessageCancelAction(), top_msg_id)

    async def _upload_loop(
        self,
        chat_id: int,
        action_key: str,
        duration: int,
        top_msg_id: Optional[int],
    ):
        _, factory = ACTIONS[action_key]
        total = max(duration, 5)
        start = time.monotonic()
        try:
            while True:
                elapsed = time.monotonic() - start
                if elapsed >= total:
                    break
                progress = min(99, int((elapsed / total) * 100))
                ok = await self._send_action(chat_id, factory(progress), top_msg_id)
                if not ok:
                    break
                await asyncio.sleep(min(2.0, max(0.2, total - elapsed)))
        finally:
            await self._send_action(chat_id, types.SendMessageCancelAction(), top_msg_id)

    # --- Mirror listener ---

    async def _on_raw_typing(self, update):
        if not self._mirror_chats:
            return

        chat_id: Optional[int] = None
        user_id: Optional[int] = None
        action: Optional[types.TypeSendMessageAction] = None
        top_msg_id: Optional[int] = None

        if isinstance(update, types.UpdateUserTyping):
            chat_id = update.user_id
            user_id = update.user_id
            action = update.action
        elif isinstance(update, types.UpdateChatUserTyping):
            chat_id = -update.chat_id
            user_id = getattr(update.from_id, "user_id", None)
            action = update.action
        elif isinstance(update, types.UpdateChannelUserTyping):
            chat_id = int(f"-100{update.channel_id}")
            user_id = getattr(update.from_id, "user_id", None)
            action = update.action
            top_msg_id = getattr(update, "top_msg_id", None)
        else:
            return

        if chat_id not in self._mirror_chats:
            return
        if user_id == self._owner_id or action is None:
            return
        if isinstance(action, types.SendMessageCancelAction):
            return

        now = time.monotonic()
        if now - self._mirror_cooldown.get(chat_id, 0.0) < 3.0:
            return
        self._mirror_cooldown[chat_id] = now

        await self._send_action(chat_id, action, top_msg_id)

    @command("fa", doc_ru='<действие> [секунды] — запустить имитацию действия (0 = бесконечно)',
             doc_en='<action> [seconds] — start fake action (0 = infinite)')
    async def cmd_fa(self, event):
        message = self._msg(event)
        """<action> [seconds] — start fake action (0 = infinite)"""
        args = self._args(event)
        available = ", ".join(ACTIONS.keys())

        if not args:
            await self._answer(event,
                _UI["fa_usage"].format(
                    prefix=self._p(),
                    available=available,
                ),
            )
            return

        action_key = args[0].lower()
        if action_key not in ACTIONS:
            await self._answer(event,
                _UI["unknown_action"].format(
                    action=_esc(action_key),
                    available=available,
                ),
            )
            return

        duration = self._parse_duration(args[1] if len(args) > 1 else None)
        if duration is None:
            await self._answer(event, _UI["invalid_time"])
            return

        label = ACTIONS[action_key][0]
        top_msg_id = self._extract_top_msg_id(message)
        await self._delete(message)
        await self._launch_task(
            message,
            label=label,
            duration=duration,
            coro=self._action_loop(message.chat_id, action_key, duration, top_msg_id),
        )

    @command("fachaos", doc_ru='[секунды] — режим хаоса (случайная смена статусов)',
             doc_en='[seconds] — chaos mode (cycles random actions)')
    async def cmd_fachaos(self, event):
        message = self._msg(event)
        """[seconds] — chaos mode (cycles random actions)"""
        args = self._args(event)
        duration = self._parse_duration(args[0] if args else None)
        if duration is None:
            await self._answer(event, _UI["invalid_time"])
            return

        top_msg_id = self._extract_top_msg_id(message)
        await self._delete(message)
        await self._launch_task(
            message,
            label="🌀 chaos",
            duration=duration,
            coro=self._chaos_loop(message.chat_id, duration, top_msg_id),
        )

    @command("faupload", doc_ru='[doc|video|photo|audio|round] [секунды] — имитация загрузки 0%→100%',
             doc_en='[doc|video|photo|audio|round] [seconds] — fake upload progress 0%→100%')
    async def cmd_faupload(self, event):
        message = self._msg(event)
        """[doc|video|photo|audio|round] [seconds] — fake upload progress 0%→100%"""
        args = self._args(event)
        action_key = "doc"
        time_arg: Optional[str] = None

        if args:
            if args[0].lower() in UPLOAD_ACTIONS:
                action_key = args[0].lower()
                time_arg = args[1] if len(args) > 1 else None
            else:
                time_arg = args[0]

        duration = self._parse_duration(time_arg)
        if duration is None or duration == 0:
            duration = self._cfg_int("default_time", 30, 5, 3600)

        label = f"{ACTIONS[action_key][0]} (0%→100%)"
        top_msg_id = self._extract_top_msg_id(message)
        await self._delete(message)
        await self._launch_task(
            message,
            label=label,
            duration=duration,
            coro=self._upload_loop(message.chat_id, action_key, duration, top_msg_id),
        )

    @command("fastop", doc_ru='[all] — остановить фейк-статус в текущем чате или во всех',
             doc_en='[all] — stop fake action in current chat or everywhere')
    async def cmd_fastop(self, event):
        message = self._msg(event)
        """[all] — stop fake action in current chat or everywhere"""
        args = self._args_raw(event).strip().lower()
        if args == "all":
            count = len(self._tasks)
            if not count:
                await self._answer(event, _UI["nothing_to_stop"])
                return
            for chat_id in list(self._tasks.keys()):
                await self._stop_chat(chat_id)
            await self._answer(event, _UI["stopped_all"].format(count=count))
            return

        stopped = await self._stop_chat(message.chat_id)
        if stopped:
            await self._answer(event, _UI["stopped_chat"])
        else:
            await self._answer(event, _UI["nothing_to_stop"])

    @command("falist", doc_ru='Показать список всех активных фейк-статусов',
             doc_en='List all currently running fake actions')
    async def cmd_falist(self, event):
        message = self._msg(event)
        """List all currently running fake actions"""
        if not self._tasks:
            await self._answer(event, _UI["list_empty"])
            return

        now = time.monotonic()
        rows = []
        for entry in self._tasks.values():
            if entry.end_time is None:
                left = _UI["left_inf"]
            else:
                sec = max(0, int(entry.end_time - now))
                left = _UI["left_sec"].format(sec=sec)
            rows.append(
                _UI["list_row"].format(
                    chat=entry.chat_title,
                    label=entry.label,
                    left=left,
                )
            )

        text = _UI["list_header"].format(count=len(rows)) + "\n".join(rows)
        await self._answer(event, text)

    @command("famirror", doc_ru='Включить/выключить зеркалирование статусов в текущем чате',
             doc_en="Toggle mirroring peer's typing/recording actions in this chat")
    async def cmd_famirror(self, event):
        message = self._msg(event)
        """Toggle mirroring peer's typing/recording actions in this chat"""
        chat_id = message.chat_id
        if chat_id in self._mirror_chats:
            self._mirror_chats.remove(chat_id)
            await self._save_state()
            await self._answer(event, _UI["mirror_off"])
        else:
            self._mirror_chats.add(chat_id)
            await self._save_state()
            await self._answer(event, _UI["mirror_on"])

    @command("scrn", doc_ru='[кол-во] — отправить уведомление о скриншоте (только ЛС)',
             doc_en='[count] — send screenshot notification (PM only)')
    async def cmd_scrn(self, event):
        message = self._msg(event)
        """[count] — send screenshot notification (PM only)"""
        if not message.is_private:
            await self._answer(event, _UI["scrn_pm_only"])
            return

        args = self._args(event)
        max_scrn = self._cfg_int("max_scrn", 5, 1, 20)
        count = 1
        if args:
            if not args[0].isdigit():
                await self._answer(event,
                    _UI["scrn_bad_count"].format(max_scrn=max_scrn),
                )
                return
            count = int(args[0])
            if not (1 <= count <= max_scrn):
                await self._answer(event,
                    _UI["scrn_bad_count"].format(max_scrn=max_scrn),
                )
                return

        reply = await message.get_reply_message()
        reply_msg_id = reply.id if reply else message.id
        peer = await self.client.get_input_entity(message.chat_id)
        delay = self._cfg_float("scrn_delay", 1.0, 0.3, 10.0)

        await self._delete(message)

        for i in range(count):
            try:
                await self.client(
                    functions.messages.SendScreenshotNotificationRequest(
                        peer=peer,
                        reply_to=types.InputReplyToMessage(reply_to_msg_id=reply_msg_id),
                    )
                )
            except FloodWaitError as e:
                await asyncio.sleep(e.seconds + 1)
            except RPCError:
                break

            if i + 1 < count:
                await asyncio.sleep(delay)
