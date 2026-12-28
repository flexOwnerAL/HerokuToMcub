# meta developer: @remiuc && ported to mcub by @rootslop
# requires: telethon

# name: YtBotBypass
# author: @remiuc && ported to mcub by @rootslop
# version: 1.8.9
# description: Скачивание с YouTube через бота-посредника (нативный порт под MCUB)
"""
YtBotBypass — нативный MCUB-fork порт скачивания через бота-посредника.

Команды (префикс свой, динамический):
  yt <ссылка>        — скачать видео через бота (720p и ниже по убыванию)
  ytaudio <ссылка>   — скачать аудио (mp3)
  ytpreview <ссылка> — скачать превью видео

Модуль сам нажимает кнопки в меню бота, при необходимости подписывается
на спонсорские каналы из меню бота (с мьютом и в архив), жмёт «Проверить»,
а после скачивания отписывается от спонсоров и чистит диалог с ботом.
Бот настраивается в конфиге модуля (bot_username).

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import logging
import time

from telethon.errors import UserAlreadyParticipantError, YouBlockedUserError
from telethon.tl.functions.account import UpdateNotifySettingsRequest
from telethon.tl.functions.channels import GetParticipantRequest, JoinChannelRequest
from telethon.tl.functions.messages import ImportChatInviteRequest
from telethon.tl.types import InputPeerNotifySettings
from telethon.utils import get_peer_id

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import ConfigValue, ModuleConfig, String

logger = logging.getLogger(__name__)


def _ce(emoji_id: str, char: str) -> str:
    """Премиум-эмодзи в href-форме (ID из оригинала)."""
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


_EMOJI = {
    "error": _ce("5408830797513784663", "🚫"),
    "gear": _ce("5411236022149219263", "⚙️"),
    "cloud": _ce("5411192149058289173", "☁️"),
    "rocket": _ce("5330349014732802482", "🚀"),
    "gem": _ce("5332366494015715581", "💎"),
    "hourglass": _ce("5332688668102525212", "⏳"),
    "preview": _ce("5332688668102525212", "🖼"),
    "music": _ce("5408850846421124323", "🎵"),
}


class YtBotBypassMod(ModuleBase):
    name = "YtBotBypass"
    version = "1.8.8"
    author = "@remiuc && ported to mcub by @rootslop"
    description = {
        "ru": "Мощное скачивание через бота с безопасной авто-отпиской и умной очисткой",
        "en": "Powerful downloading via a bot with safe auto-unsubscribe and smart cleanup",
    }

    config = ModuleConfig(
        ConfigValue(
            "bot_username",
            "@SaveYoutubeBot",
            description="Юзернейм бота для скачивания (@SaveYoutubeBot или @youtubabot)",
            validator=String(),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_yt": "<ссылка> — скачать видео через бота-посредника",
            "cmd_ytaudio": "<ссылка> — скачать аудио через бота-посредника",
            "cmd_ytpreview": "<ссылка> — скачать превью видео через бота-посредника",
        },
        "en": {
            "cmd_yt": "<link> — download a video via the intermediary bot",
            "cmd_ytaudio": "<link> — download audio via the intermediary bot",
            "cmd_ytpreview": "<link> — download a video preview via the intermediary bot",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    async def on_load(self) -> None:
        await super().on_load()
        try:
            self.kernel.store_module_config_schema(self.name, self.config)
        except Exception:
            pass

    # ---------- helpers ----------
    @staticmethod
    def _args(event) -> str:
        raw = getattr(event, "raw_text", None)
        if not raw:
            raw = (getattr(event, "raw_text", "") or getattr(getattr(event, "message", None), "raw_text", "")) or ""
        parts = str(raw).split(maxsplit=1)
        return parts[1].strip() if len(parts) > 1 else ""

    @staticmethod
    def _msg(event):
        inner = getattr(event, "message", None)
        if inner is not None and not isinstance(inner, str) and hasattr(inner, "edit") and hasattr(inner, "id"):
            return inner
        return event

    def _bot_username(self) -> str:
        try:
            value = str(self.config.get("bot_username") or "").strip()
        except Exception:
            value = ""
        return value or "@SaveYoutubeBot"

    async def _status(self, event, text: str) -> None:
        try:
            await self.edit(event, text, as_html=True)
        except Exception:
            pass

    # ---------- download via bot ----------
    async def _process_download(self, event, url, target_format):
        bot_username = self._bot_username()
        sponsors = []
        processed_msgs = set()

        try:
            sent_msg = await self.client.send_message(bot_username, url)
            menu_msg = None

            for _ in range(20):
                msgs = await self.client.get_messages(bot_username, limit=5)
                for m in msgs:
                    if m.id <= sent_msg.id:
                        continue

                    text_lower = (m.message or "").lower()
                    if "ошибк" in text_lower or "не найден" in text_lower:
                        await self._status(
                            event,
                            f"{_EMOJI['error']} <b>Ошибка бота:</b>\n"
                            f"{html.escape(m.message or '')}",
                        )
                        return

                    if not m.buttons:
                        continue

                    is_sponsor = False
                    urls_to_join = []
                    check_btn = None

                    for row in m.buttons:
                        for btn in row:
                            if getattr(btn, "url", None):
                                urls_to_join.append(btn.url)
                            if btn.text and (
                                "проверить" in btn.text.lower()
                                or "check" in btn.text.lower()
                                or "подписался" in btn.text.lower()
                            ):
                                check_btn = btn
                                is_sponsor = True

                    if is_sponsor and m.id not in processed_msgs:
                        await self._status(
                            event,
                            f"{_EMOJI['gear']} <b>Обнаружены спонсоры! Подписываюсь...</b>",
                        )
                        for sp_url in urls_to_join:
                            try:
                                chat_id = None
                                if "+" in sp_url or "joinchat" in sp_url:
                                    hash_str = sp_url.split("/")[-1].replace("+", "")
                                    try:
                                        updates = await self.client(
                                            ImportChatInviteRequest(hash_str))
                                        if updates.chats:
                                            chat_id = get_peer_id(updates.chats[0])
                                            sponsors.append(chat_id)
                                    except UserAlreadyParticipantError:
                                        pass
                                else:
                                    entity = sp_url.split("/")[-1].split("?")[0]
                                    already_in = False
                                    try:
                                        await self.client(GetParticipantRequest(
                                            channel=entity, participant="me"))
                                        already_in = True
                                    except Exception:
                                        pass
                                    if not already_in:
                                        updates = await self.client(
                                            JoinChannelRequest(entity))
                                        if updates.chats:
                                            chat_id = get_peer_id(updates.chats[0])
                                            sponsors.append(chat_id)
                                if chat_id:
                                    await self.client.edit_folder(chat_id, 1)
                                    await self.client(UpdateNotifySettingsRequest(
                                        peer=chat_id,
                                        settings=InputPeerNotifySettings(
                                            mute_until=2147483647),
                                    ))
                            except Exception:
                                pass

                        if check_btn is not None:
                            await check_btn.click()
                        processed_msgs.add(m.id)
                        await asyncio.sleep(2)
                        break

                    if "язык" in text_lower and m.id not in processed_msgs:
                        lang_clicked = False
                        for row in m.buttons:
                            for btn in row:
                                if btn.text and (
                                    "ru" in btn.text.lower() or "рус" in btn.text.lower()
                                ):
                                    await btn.click()
                                    await self._status(
                                        event,
                                        f"{_EMOJI['gear']} <b>Выбираю русскую озвучку...</b>",
                                    )
                                    lang_clicked = True
                                    processed_msgs.add(m.id)
                                    break
                            if lang_clicked:
                                break
                        if lang_clicked:
                            await asyncio.sleep(1.5)
                            break

                    is_main_menu = False
                    for row in m.buttons:
                        for btn in row:
                            btn_text = (btn.text or "").lower()
                            if (
                                "p" in btn_text or "mp3" in btn_text
                                or "мр3" in btn_text or "превью" in btn_text
                                or "обрезка" in btn_text
                            ):
                                is_main_menu = True
                                break
                    if is_main_menu:
                        menu_msg = m
                        break

                if menu_msg:
                    break
                await asyncio.sleep(1)

            clicked = False

            if menu_msg:
                await self._status(
                    event,
                    f"{_EMOJI['gear']} <b>Меню получено. Выбираю формат...</b>",
                )

                if target_format == "video":
                    formats_to_try = ["720", "480", "360", "240", "144"]
                elif target_format == "audio":
                    formats_to_try = ["mp3", "мр3"]
                elif target_format == "preview":
                    formats_to_try = ["превью"]
                else:
                    formats_to_try = []

                for fmt in formats_to_try:
                    format_too_big = False
                    for row in menu_msg.buttons:
                        for button in row:
                            if fmt in (button.text or "").lower():
                                click_res = await button.click()
                                if click_res and click_res.message:
                                    msg_lower = click_res.message.lower()
                                    if "много одинаковых" in msg_lower or "запросов" in msg_lower:
                                        await self._status(
                                            event,
                                            f"{_EMOJI['error']} <b>Ошибка бота:</b>\n"
                                            f"{html.escape(click_res.message)}",
                                        )
                                        return
                                    if "ограничен" in msg_lower or "размер" in msg_lower:
                                        await self._status(
                                            event,
                                            f"{_EMOJI['gear']} <b>Размер для {fmt} превышает "
                                            "лимит. Пробую качество ниже...</b>",
                                        )
                                        format_too_big = True
                                        break
                                clicked = True
                                await self._status(
                                    event,
                                    f"{_EMOJI['cloud']} <b>Нажал {fmt}! Ожидаю файл...</b>",
                                )
                                break
                        if clicked or format_too_big:
                            break
                    if clicked:
                        break

                if not clicked:
                    for row in menu_msg.buttons:
                        for button in row:
                            btn_text = (button.text or "").lower().replace(
                                "м", "m").replace("р", "p")
                            if (
                                (target_format == "video" and "p" in btn_text)
                                or (target_format == "audio" and "mp3" in btn_text)
                                or (target_format == "preview" and "превью" in btn_text)
                            ):
                                await button.click()
                                clicked = True
                                await self._status(
                                    event,
                                    f"{_EMOJI['cloud']} <b>Нажал запасную кнопку. "
                                    "Ожидаю файл...</b>",
                                )
                                break
                        if clicked:
                            break
            else:
                await self._status(
                    event,
                    f"{_EMOJI['cloud']} <b>Меню не найдено, жду файл напрямую...</b>",
                )

            if menu_msg and not clicked and target_format != "none":
                await self._status(
                    event,
                    f"{_EMOJI['error']} <b>В меню нет нужного формата!</b>",
                )
                return

            start_time = time.time()
            while True:
                if time.time() - start_time > 300:
                    await self._status(
                        event,
                        f"{_EMOJI['error']} <b>Таймаут. Бот не отдал файл.</b>",
                    )
                    break

                msgs = await self.client.get_messages(bot_username, limit=10)
                found = False

                for m in msgs:
                    # Разрешаем перехват любого файла, отправленного ПОСЛЕ нашей ссылки
                    if m.id <= sent_msg.id:
                        continue

                    text_lower = (m.message or "").lower()
                    if (
                        "безлимит" in text_lower or "закрепи" in text_lower
                        or "ожидайте" in text_lower or "загрузка" in text_lower
                    ):
                        continue

                    # Кнопки «проверить подписку» / выбора языка после выбора качества
                    if m.buttons and m.id not in processed_msgs:
                        action_taken = False
                        for row in m.buttons:
                            for btn in row:
                                btn_text = (btn.text or "").lower()
                                if "ru" in btn_text or "рус" in btn_text:
                                    await btn.click()
                                    await self._status(
                                        event,
                                        f"{_EMOJI['gear']} <b>Автоматически выбрана "
                                        "русская озвучка...</b>",
                                    )
                                    action_taken = True
                                    break
                                elif (
                                    "проверить" in btn_text or "check" in btn_text
                                    or "подписался" in btn_text
                                ):
                                    await btn.click()
                                    action_taken = True
                                    break
                            if action_taken:
                                break
                        if action_taken:
                            processed_msgs.add(m.id)
                            await asyncio.sleep(1.5)
                            continue

                    if m and getattr(m, "media", None):
                        # Игнорируем превью обычных ссылок
                        if hasattr(m.media, "webpage") and getattr(m.media, "webpage", None):
                            continue

                        is_valid = False
                        if target_format == "video" and (
                            getattr(m, "video", None) or getattr(m, "document", None)
                        ):
                            is_valid = True
                        elif target_format == "audio" and (
                            getattr(m, "audio", None) or getattr(m, "voice", None)
                            or getattr(m, "document", None)
                        ):
                            is_valid = True
                        elif target_format == "preview" and (
                            getattr(m, "photo", None) or getattr(m, "document", None)
                        ):
                            # Чтобы не перехватить рекламный фото-баннер вместо превью
                            if "доступ к боту" not in text_lower:
                                is_valid = True

                        if is_valid:
                            await self._send_media(event, m)
                            found = True
                            break

                if found:
                    try:
                        async for old_m in self.client.iter_messages(
                            bot_username, limit=50
                        ):
                            await old_m.delete()
                    except Exception:
                        pass
                    break

                await asyncio.sleep(2)

        except YouBlockedUserError:
            await self._status(
                event,
                f"{_EMOJI['error']} <b>Разблокируй {html.escape(bot_username)}!</b>",
            )
        except Exception as e:
            logger.exception("YtBotBypass download failed")
            await self._status(
                event,
                f"{_EMOJI['error']} <b>Ошибка модуля:</b> {html.escape(str(e))}",
            )
        finally:
            # Авто-отписка от спонсорских каналов, на которые подписались выше.
            if sponsors:
                await asyncio.sleep(2)
                for sp in sponsors:
                    try:
                        entity = await self.client.get_entity(sp)
                        await self.client.delete_dialog(entity)
                    except Exception:
                        try:
                            await self.client.delete_dialog(sp)
                        except Exception:
                            pass

    async def _send_media(self, event, media_msg):
        await self._status(
            event,
            f"{_EMOJI['rocket']} <b>Файл перехвачен! Загружаю в чат...</b>",
        )
        chat_id = getattr(event, "chat_id", None) or self._msg(event).chat_id
        await self.client.send_file(
            chat_id,
            file=media_msg,
            caption=f"{_EMOJI['gem']} <b>Успешно загружено</b>",
            parse_mode="html",
            reply_to=self._msg(event).id,
        )
        if getattr(self._msg(event), "out", True):
            try:
                await self._msg(event).delete()
            except Exception:
                pass

    # ---------- commands ----------
    @command("yt", doc_ru="<ссылка> — скачать видео через бота-посредника",
             doc_en="<link> — download a video via the intermediary bot")
    async def cmd_yt(self, event) -> None:
        args = self._args(event)
        if not args:
            await self.edit(
                event, f"{_EMOJI['error']} <b>Укажи ссылку!</b>", as_html=True)
            return
        await self.edit(
            event, f"{_EMOJI['hourglass']} <b>Отправляю запрос...</b>", as_html=True)
        await self._process_download(event, args, target_format="video")

    @command("ytaudio", doc_ru="<ссылка> — скачать аудио через бота-посредника",
             doc_en="<link> — download audio via the intermediary bot")
    async def cmd_ytaudio(self, event) -> None:
        args = self._args(event)
        if not args:
            await self.edit(
                event, f"{_EMOJI['error']} <b>Укажи ссылку!</b>", as_html=True)
            return
        await self.edit(
            event, f"{_EMOJI['music']} <b>Отправляю запрос...</b>", as_html=True)
        await self._process_download(event, args, target_format="audio")

    @command("ytpreview", doc_ru="<ссылка> — скачать превью видео через бота-посредника",
             doc_en="<link> — download a video preview via the intermediary bot")
    async def cmd_ytpreview(self, event) -> None:
        args = self._args(event)
        if not args:
            await self.edit(
                event, f"{_EMOJI['error']} <b>Укажи ссылку!</b>", as_html=True)
            return
        await self.edit(
            event, f"{_EMOJI['preview']} <b>Отправляю запрос на превью...</b>",
            as_html=True)
        await self._process_download(event, args, target_format="preview")
