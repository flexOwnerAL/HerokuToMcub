# meta developer: @ReMMods && ported to mcub by @rootslop
# requires: aiohttp

# name: TikTok
# author: @ReMMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Скачивание видео и аудио с TikTok по ссылке (нативный порт под MCUB)
"""
TikTok — нативный MCUB-fork порт модуля скачивания с TikTok.

Команды (префикс свой, динамический):
  tt <ссылка>      — скачать видео (или реплай на сообщение со ссылкой)
  ttsound <ссылка> — скачать звук (или реплай на сообщение со ссылкой)

Скачивание через tikwm.com API, без yt-dlp.
Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import html
import logging
import os
import re
import tempfile

import aiohttp

from core.lib.loader.module_base import ModuleBase, command

logger = logging.getLogger(__name__)


def _ce(emoji_id: str, char: str) -> str:
    """Премиум-эмодзи в href-форме (ID из оригинала)."""
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


_EMOJI = {
    "downloading": _ce("5404857686477015710", "🔄"),
    "music": _ce("5408850846421124323", "🎵"),
    "uploading": _ce("5408942187490610930", "🚀"),
    "uploading_audio": _ce("5330541850174457854", "🎶"),
    "error": _ce("5408830797513784663", "🚫"),
}

_TIKTOK_URL_RE = re.compile(r"https?://(?:vt\.|vm\.|www\.)?tiktok\.com/\S+")


class TikTokMod(ModuleBase):
    name = "TikTok"
    version = "1.0.1"
    author = "@ReMMods && ported to mcub by @rootslop"
    description = {
        "ru": "Модуль для скачивания видео и аудио с ТТ по ссылке (без yt-dlp)",
        "en": "Download TikTok video and audio by link (without yt-dlp)",
    }

    _ui_texts = {
        "ru": {
            "cmd_tt": "<ссылка/reply> — скачать видео с TikTok",
            "cmd_ttsound": "<ссылка/reply> — скачать звук с TikTok",
        },
        "en": {
            "cmd_tt": "<link/reply> — download a TikTok video",
            "cmd_ttsound": "<link/reply> — download TikTok audio",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    async def on_load(self) -> None:
        await super().on_load()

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

    async def _reply(self, event):
        try:
            return await self._msg(event).get_reply_message()
        except Exception:
            return None

    def _sanitize_filename(self, name: str) -> str:
        name = re.sub(r'[<>:"/\\|?*]', "", name).strip()
        if len(name) > 100:
            name = name[:100]
        return name if name else "tiktok_media"

    async def _get_url(self, event) -> str | None:
        args = self._args(event)
        if args:
            return args
        reply = await self._reply(event)
        text = getattr(reply, "raw_text", None) or getattr(reply, "text", None)
        if text:
            urls = _TIKTOK_URL_RE.findall(text)
            if urls:
                return urls[0]
        return None

    async def _download(self, url: str, extract_audio: bool = False):
        api_url = "https://www.tikwm.com/api/"
        timeout = aiohttp.ClientTimeout(total=120)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(api_url, data={"url": url}) as response:
                json_data = await response.json(content_type=None)
            if not isinstance(json_data, dict) or json_data.get("code") != 0:
                return None, None
            item = json_data.get("data", {}) or {}
            title = item.get("title", "TikTok Video")
            if extract_audio:
                media_url, ext = item.get("music"), "mp3"
            else:
                media_url, ext = item.get("play"), "mp4"
            if not media_url:
                return None, None
            fd, temp_file = tempfile.mkstemp(prefix="tiktok_", suffix=f".{ext}")
            os.close(fd)
            try:
                async with session.get(media_url) as media_response:
                    media_response.raise_for_status()
                    with open(temp_file, "wb") as f:
                        async for chunk in media_response.content.iter_chunked(1 << 16):
                            f.write(chunk)
            except Exception:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
                raise
            return temp_file, title

    async def _run(self, event, extract_audio: bool) -> None:
        p = self._p()
        cmd = "ttsound" if extract_audio else "tt"
        url = await self._get_url(event)
        if not url:
            await self.edit(
                event,
                f"{_EMOJI['error']} Укажите ссылку на TikTok\n"
                f"Использование: <code>{p}{cmd} &lt;ссылка&gt;</code> или реплай",
                as_html=True,
            )
            return

        reply = await self._reply(event)
        reply_to_id = reply.id if reply else self._msg(event).id
        chat_id = getattr(event, "chat_id", None) or self._msg(event).chat_id

        await self.edit(
            event,
            f"{_EMOJI['music']} Скачиваю аудио..." if extract_audio
            else f"{_EMOJI['downloading']} Скачиваю видео...",
            as_html=True,
        )

        file_path = None
        try:
            file_path, _title = await self._download(url, extract_audio=extract_audio)
            if not file_path:
                raise Exception(
                    "Не удалось получить аудио (Возможно, неверная ссылка)"
                    if extract_audio else
                    "Не удалось получить видео (Возможно, неверная ссылка или закрытый аккаунт)"
                )
            await self.edit(
                event,
                f"{_EMOJI['uploading_audio']} Загружаю аудио..." if extract_audio
                else f"{_EMOJI['uploading']} Загружаю...",
                as_html=True,
            )
            await self.client.send_file(chat_id, file_path, reply_to=reply_to_id)
            try:
                await self._msg(event).delete()
            except Exception:
                pass
        except Exception as e:
            logger.exception("TikTok download failed")
            await self.edit(
                event,
                f"{_EMOJI['error']} Ошибка: {html.escape(str(e))}",
                as_html=True,
            )
        finally:
            if file_path and os.path.exists(file_path):
                try:
                    os.remove(file_path)
                except OSError:
                    pass

    # ---------- commands ----------
    @command("tt", doc_ru="<ссылка/reply> — скачать видео с TikTok",
             doc_en="<link/reply> — download a TikTok video")
    async def cmd_tt(self, event) -> None:
        await self._run(event, extract_audio=False)

    @command("ttsound", doc_ru="<ссылка/reply> — скачать звук с TikTok",
             doc_en="<link/reply> — download TikTok audio")
    async def cmd_ttsound(self, event) -> None:
        await self._run(event, extract_audio=True)
