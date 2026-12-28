# meta developer: @ReMMods && ported to mcub by @rootslop

# name: MassBlock
# author: @ReMMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Массовое добавление/удаление участников чата в личный ЧС по ID (нативный порт под MCUB)
"""
MassBlock — нативный MCUB-fork порт модуля массового ЧС.

Что делает: по ID чата собирает его участников и добавляет всех
(кроме себя, ботов и удалённых аккаунтов) в личный ЧС, либо убирает
всех участников указанного чата из личного ЧС. Между действиями
пауза 5 секунд, прогресс редактируется в том же сообщении команды.

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import logging
from typing import Any

from telethon.errors import FloodWaitError
from telethon.tl.functions.contacts import BlockRequest, UnblockRequest

from core.lib.loader.module_base import ModuleBase, command

logger = logging.getLogger(__name__)

# Премиум-эмодзи из оригинала, href-форма.
E_ERR = '<a href="tg://emoji?id=5408830797513784663">🚫</a>'
E_WAIT = '<a href="tg://emoji?id=5332688668102525212">⌛</a>'
E_PROGRESS = '<a href="tg://emoji?id=5404857686477015710">🔄</a>'
E_OK = '<a href="tg://emoji?id=5409234309691244951">✅</a>'


class MassBlock(ModuleBase):
    name = "MassBlock"
    version = "1.0.1"
    author = "@ReMMods && ported to mcub by @rootslop"
    description = {
        "ru": "Модуль для массового добавления/удаления из личного ЧС участников чата по ID",
        "en": "Mass block/unblock chat participants by chat ID",
    }

    _ui_texts = {
        "ru": {
            "cmd_blockall": "<ID> - Добавить всех участников указанного чата в личный ЧС",
            "cmd_unblockall": "<ID> - Убрать всех участников указанного чата из личного ЧС",
        },
        "en": {
            "cmd_blockall": "<ID> - Add all participants of the specified chat to your personal block list",
            "cmd_unblockall": "<ID> - Remove all participants of the specified chat from your personal block list",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)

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
    def _args(event) -> str:
        """Аргументы команды из event.raw_text (всё после команды)."""
        message = event if isinstance(getattr(event, "message", None), (str, type(None))) else event.message
        raw = (
            getattr(event, "raw_text", None)
            or getattr(message, "raw_text", None)
            or getattr(message, "text", "")
            or ""
        )
        parts = str(raw).split(maxsplit=1)
        return parts[1].strip() if len(parts) > 1 else ""

    async def _edit(self, event, text: str) -> None:
        try:
            await self.edit(event, text, as_html=True)
        except Exception as e:
            if "MessageNotModified" not in type(e).__name__:
                logger.debug("MassBlock edit failed: %s", e)

    def _texts(self) -> dict:
        p = self._p()
        return {
            "no_id": (
                f"{E_ERR} <b>Ошибка:</b> Укажите ID группы!\n"
                f"Пример: <code>{p}blockall -100123456789</code>"
            ),
            "invalid_id": (
                f"{E_ERR} <b>Ошибка:</b> Неверный формат ID или у вас нет "
                "доступа к этому чату."
            ),
            "starting": (
                f"{E_WAIT} <b>Начинаю сбор участников...</b>\n"
                "Это может занять время. Не перезагружайте юзербот."
            ),
            "progress": (
                f"{E_PROGRESS} <b>Блокировка в процессе...</b>\n"
                "Заблокировано: <code>{}</code>\n"
                "Ошибок/Пропущено: <code>{}</code>"
            ),
            "finished": (
                f"{E_OK} <b>Готово!</b>\n\n"
                "Успешно добавлено в ЧС: <code>{}</code> пользователей.\n"
                "Пропущено: <code>{}</code>"
            ),
            "starting_unblock": (
                f"{E_WAIT} <b>Начинаю сбор участников для разблокировки...</b>\n"
                "Это может занять время."
            ),
            "progress_unblock": (
                f"{E_PROGRESS} <b>Разблокировка в процессе...</b>\n"
                "Разблокировано: <code>{}</code>\n"
                "Ошибок/Пропущено: <code>{}</code>"
            ),
            "finished_unblock": (
                f"{E_OK} <b>Готово!</b>\n\n"
                "Успешно убрано из ЧС: <code>{}</code> пользователей.\n"
                "Пропущено: <code>{}</code>"
            ),
        }

    # ---------- lifecycle ----------
    async def on_load(self) -> None:
        await super().on_load()

    async def on_unload(self) -> None:
        await super().on_unload()

    # ---------- core ----------
    async def _mass(self, event, *, block: bool) -> None:
        texts = self._texts()
        args = self._args(event)
        if not args:
            await self._edit(event, texts["no_id"])
            return
        try:
            target_chat_id = int(args.strip())
        except ValueError:
            await self._edit(event, texts["invalid_id"])
            return

        await self._edit(
            event, texts["starting" if block else "starting_unblock"])

        done_count = 0
        skipped_count = 0
        request_cls = BlockRequest if block else UnblockRequest
        progress_key = "progress" if block else "progress_unblock"
        finished_key = "finished" if block else "finished_unblock"

        try:
            chat = await self.client.get_entity(target_chat_id)
            async for user in self.client.iter_participants(chat):
                if user.is_self or user.bot or user.deleted:
                    skipped_count += 1
                    continue
                try:
                    await self.client(request_cls(id=user.id))
                    done_count += 1
                    if done_count % 5 == 0:
                        await self._edit(
                            event,
                            texts[progress_key].format(
                                done_count, skipped_count),
                        )
                    await asyncio.sleep(5)
                except FloodWaitError as e:
                    await asyncio.sleep(e.seconds + 2)
                except Exception:
                    skipped_count += 1
        except Exception as e:
            await self._edit(
                event,
                f"{E_ERR} <b>Критическая ошибка:</b> "
                f"{html.escape(str(e))}\n"
                "Убедитесь, что ID верный и вы состоите в этом чате.",
            )
            return

        await self._edit(
            event, texts[finished_key].format(done_count, skipped_count))

    # ---------- commands ----------
    @command(
        "blockall",
        doc_ru="<ID> - Добавить всех участников указанного чата в личный ЧС",
        doc_en="<ID> - Add all participants of the specified chat to your personal block list",
    )
    async def cmd_blockall(self, event) -> None:
        await self._mass(event, block=True)

    @command(
        "unblockall",
        doc_ru="<ID> - Убрать всех участников указанного чата из личного ЧС",
        doc_en="<ID> - Remove all participants of the specified chat from your personal block list",
    )
    async def cmd_unblockall(self, event) -> None:
        await self._mass(event, block=False)
