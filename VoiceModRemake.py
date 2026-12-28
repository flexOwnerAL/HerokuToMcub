# meta developer: @space_modules, @ReMMods && ported to mcub by @rootslop
# Name: VoiceModRemake
# meta pic: https://github.com/Remiuc0ff/png-modules/raw/refs/heads/main/Remmods.jpeg
# meta banner: https://github.com/Remiuc0ff/png-modules/raw/refs/heads/main/Remmods.jpeg
# meta fhsdesc: голосовой чат, музыка, видео
# meta tags: voice, music, audio, video
# meta license: AGPL-3.0
# packages: ffmpeg
# requires: yt-dlp py-tgcalls==1.1.6
# name: VoiceModRemake
# author: @space_modules, @ReMMods && ported to mcub by @rootslop
# version: 1.1.2
# description: Музыка и видео в голосовых чатах (нативный порт под MCUB)
"""
VoiceModRemake — нативный MCUB-fork порт.

Воспроизведение музыки/видео в голосовых чатах через py-tgcalls:
поиск и ссылки через yt-dlp, очередь, повтор, скорость 0.5x-2.5x
(ffmpeg), пауза/мут/скип/стоп. Пульт — rich-форма MCUB с кнопками
(subinline.rich_form + Button.rich.inline, как в FirstComment);
если rich-форма недоступна, остаётся текстовый пульт и команды
vpause/vmute/vloop/vskip/vstop/vleave.

py-tgcalls и yt-dlp импортируются лениво: без них модуль грузится
и честно пишет ошибку в ответ на команду.

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический). Нужен ffmpeg в системе.
"""

from __future__ import annotations

import asyncio
import contextlib
import html
import inspect
import logging
import os
import shutil
import tempfile
import uuid
from typing import Any

from core.lib.loader.module_base import ModuleBase, command

logger = logging.getLogger(__name__)

# Премиум-эмодзи Material Expressive, реальные ID (href-форма).
_EMOJI_IDS = {
    "check": ("5118861066981344121", "✅"),
    "warning": ("5348171325124943057", "🔺"),
    "error": ("5352826511328061481", "✖️"),
    "search": ("5348549041728826116", "🎯"),
    "sparkle": ("5352775628850505976", "💫"),
    "clock": ("5418384076090420168", "⏳"),
    "green": ("5280654855843646320", "🟢"),
}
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


class VoiceModRemake(ModuleBase):
    name = "VoiceModRemake"
    version = "1.1.1"
    author = "@space_modules, @ReMMods && ported to mcub by @rootslop"
    description = {
        "ru": "Музыка и видео в голосовых чатах: очередь, повтор, скорость, пульт",
        "en": "Music and video in voice chats: queue, repeat, speed, control panel",
    }

    _ui_texts = {
        "ru": {
            "cmd_vplay": "[чат] <ссылка/поиск/реплай> — включить или добавить трек в очередь",
            "cmd_vnow": "[чат] — текущий трек и пульт управления",
            "cmd_vpause": "[чат] — пауза/продолжить",
            "cmd_vmute": "[чат] — заглушить/включить бота",
            "cmd_vloop": "[чат] — повтор трека вкл/выкл",
            "cmd_vskip": "[чат] — пропустить трек",
            "cmd_vstop": "[чат] — стоп, очистить очередь и выйти",
            "cmd_vjoin": "[чат] — подключиться к голосовому чату без звука",
            "cmd_vleave": "[чат] — покинуть голосовой чат",
            "cmd_vclear": "Очистить временную папку загрузок модуля",
        },
        "en": {
            "cmd_vplay": "[chat] <link/search/reply> — play or queue a track",
            "cmd_vnow": "[chat] — current track and control panel",
            "cmd_vpause": "[chat] — pause/resume",
            "cmd_vmute": "[chat] — mute/unmute the bot",
            "cmd_vloop": "[chat] — toggle track repeat",
            "cmd_vskip": "[chat] — skip the track",
            "cmd_vstop": "[chat] — stop, clear queue and leave",
            "cmd_vjoin": "[chat] — join the voice chat silently",
            "cmd_vleave": "[chat] — leave the voice chat",
            "cmd_vclear": "Clear the module's temp download folder",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._temp_dir = tempfile.mkdtemp(prefix="mcub_voicemod_")
        self._queue: dict[int, list[dict]] = {}
        self._current: dict[int, dict] = {}
        self._muted: dict[int, bool] = {}
        self._paused: dict[int, bool] = {}
        self._repeat: dict[int, bool] = {}
        self._speed: dict[int, float] = {}
        self._panel_chat: dict[int, int] = {}   # voice chat -> chat with panel
        self._panel_call: dict[int, Any] = {}   # last callback, for auto-refresh
        self._timers: dict[int, asyncio.Task] = {}
        self._tgcalls: Any = None
        self._tgcalls_err: str = ""
        self._stream_cls: dict[str, Any] = {}
        self._expected_leave: set[int] = set()
        self._me_id = None

    # ---------- helpers ----------
    def _p(self) -> str:
        try:
            return self.get_prefix() or "?"
        except Exception:
            kernel = getattr(self, "kernel", None)
            config = getattr(kernel, "config", {}) or {}
            if isinstance(config, dict) and config.get("command_prefix"):
                return str(config["command_prefix"])
            return getattr(kernel, "custom_prefix", "?") or "?"

    def _args(self, event) -> str:
        try:
            return (self.args_raw(event) or "").strip()
        except Exception:
            raw = getattr(event, "raw_text", "") or ""
            parts = raw.split(maxsplit=1)
            return parts[1].strip() if len(parts) > 1 else ""

    async def _answer(self, event, text: str) -> None:
        with contextlib.suppress(Exception):
            await self.edit(event, text, as_html=True)

    def _err(self, err) -> str:
        return (f"<b>[VoiceModRemake]</b> {EMOJI['error']} <b>Ошибка:</b> "
                f"<code>{html.escape(str(err))}</code>")

    @staticmethod
    def _format_duration(seconds) -> str:
        if not seconds:
            return "Стрим"
        m, s = divmod(int(seconds), 60)
        h, m = divmod(m, 60)
        return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"

    # ---------- lifecycle / lazy pytgcalls ----------
    async def on_load(self) -> None:
        await super().on_load()
        with contextlib.suppress(Exception):
            me = await self.client.get_me()
            self._me_id = getattr(me, "id", None)
        # Не блокируем загрузку: py-tgcalls поднимется при первой команде,
        # если его нет — модуль всё равно загружен и скажет об этом честно.
        asyncio.create_task(self._ensure_tgcalls())

    async def on_unload(self) -> None:
        for task in self._timers.values():
            task.cancel()
        for chat_id in list(self._current.keys()):
            await self._leave_call(chat_id)
        shutil.rmtree(self._temp_dir, ignore_errors=True)
        await super().on_unload()

    async def _ensure_tgcalls(self) -> bool:
        if self._tgcalls is not None:
            return True
        try:
            from pytgcalls import PyTgCalls
            try:
                from pytgcalls import types as _t
            except Exception:
                _t = None
            self._stream_cls = {
                "MediaStream": getattr(_t, "MediaStream", None),
                "AudioPiped": getattr(_t, "AudioPiped", None),
                "AudioVideoPiped": getattr(_t, "AudioVideoPiped", None),
            }
            calls = PyTgCalls(self.client)
            res = calls.start()
            if inspect.isawaitable(res):
                await res
            self._tgcalls = calls
            self._tgcalls_err = ""
            return True
        except Exception as e:
            self._tgcalls_err = (
                f"py-tgcalls недоступен ({type(e).__name__}: {e}). "
                "Установи зависимости модуля: yt-dlp и py-tgcalls==1.1.6, "
                "плюс ffmpeg в системе.")
            logger.warning("VoiceModRemake py-tgcalls: %s", e)
            return False

    async def _require_calls(self, event) -> bool:
        if await self._ensure_tgcalls():
            return True
        await self._answer(event, self._err(self._tgcalls_err))
        return False

    # ---------- target chat ----------
    @staticmethod
    def _marked_chat_id(obj: Any) -> int:
        if isinstance(obj, int):
            if 0 < obj <= 1000000000:
                return -obj
            if obj > 1000000000:
                return -1000000000000 - obj
            return obj
        try:
            from telethon.utils import get_peer_id
            return get_peer_id(obj)
        except Exception:
            return getattr(obj, "chat_id", 0) or 0

    async def _resolve_target(self, event, args: str) -> tuple[int, str]:
        """[чат] в начале аргументов -> (chat_id, остаток запроса)."""
        if args:
            parts = args.split(maxsplit=1)
            first = parts[0]
            if first.startswith("-") or first.isdigit() or first.startswith("@"):
                try:
                    target = int(first) if first.lstrip("-").isdigit() else first
                    entity = await self.client.get_entity(target)
                    return self._marked_chat_id(entity), (
                        parts[1] if len(parts) > 1 else "")
                except Exception:
                    pass
        chat_id = getattr(event, "chat_id", None)
        return self._marked_chat_id(chat_id), args

    # ---------- track extraction / speed ----------
    async def _extract_track_info(self, query: str) -> dict:
        def _yt_extract():
            import yt_dlp  # лениво: без yt-dlp модуль грузится
            with yt_dlp.YoutubeDL({
                "format": "bestaudio/best", "quiet": True,
                "default_search": "ytsearch",
            }) as ydl:
                info = ydl.extract_info(
                    query if "http" in query else f"ytsearch1:{query}",
                    download=False)
                if "entries" in info:
                    info = info["entries"][0]
                return {
                    "title": info.get("title", "Неизвестно"),
                    "duration": info.get("duration", 0),
                    "url": info.get("url"),
                    "webpage_url": info.get("webpage_url", query),
                    "is_video": False,
                }
        return await asyncio.get_running_loop().run_in_executor(None, _yt_extract)

    async def _apply_speed_effect(self, source: str, speed: float,
                                  is_video: bool) -> str:
        if speed == 1.0:
            return source
        ext = "mp4" if is_video else "mp3"
        out_file = os.path.join(
            self._temp_dir, f"fx_{speed}_{uuid.uuid4().hex[:8]}.{ext}")
        # atempo одного фильтра хватает на 0.5-2.0, выше — цепочка.
        tempos, rest = [], speed
        while rest > 2.0:
            tempos.append("atempo=2.0")
            rest /= 2.0
        tempos.append(f"atempo={rest:.4f}")
        a_filter = ",".join(tempos)
        cmd = ["ffmpeg", "-y", "-i", source]
        if is_video:
            cmd += ["-filter:v", f"setpts={1.0 / speed:.5f}*PTS",
                    "-filter:a", a_filter, "-r", "30",
                    "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                    "-async", "1", "-vsync", "cfr"]
        else:
            cmd += ["-filter:a", a_filter, "-c:a", "libmp3lame"]
        cmd.append(out_file)
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL)
            await proc.wait()
            if proc.returncode == 0 and os.path.exists(out_file):
                return out_file
        except Exception as e:
            logger.warning("VoiceModRemake ffmpeg effect: %s", e)
        return source

    # ---------- playback ----------
    def _make_stream(self, source: str, is_video: bool):
        cls = None
        if is_video:
            cls = self._stream_cls.get("AudioVideoPiped")
        if cls is None:
            cls = (self._stream_cls.get("MediaStream")
                   or self._stream_cls.get("AudioPiped"))
        if cls is not None:
            with contextlib.suppress(Exception):
                return cls(source)
        return source

    async def _play_stream(self, chat_id: int, track: dict) -> None:
        self._current[chat_id] = track
        self._paused[chat_id] = False
        self._muted[chat_id] = False
        source = track.get("url") or track.get("file_path")
        speed = self._speed.get(chat_id, 1.0)
        if speed != 1.0:
            fx_key = f"speed_{speed}_path"
            if not track.get(fx_key) or not os.path.exists(track[fx_key]):
                track[fx_key] = await self._apply_speed_effect(
                    source, speed, track.get("is_video", False))
            source = track[fx_key]
        stream = self._make_stream(source, track.get("is_video", False))
        if hasattr(self._tgcalls, "play"):
            await self._tgcalls.play(chat_id, stream)
        elif hasattr(self._tgcalls, "join_group_call"):
            try:
                await self._tgcalls.join_group_call(chat_id, stream)
            except Exception:
                await self._tgcalls.change_stream(chat_id, stream)
        self._expected_leave.discard(chat_id)
        old = self._timers.pop(chat_id, None)
        if old:
            old.cancel()
        self._timers[chat_id] = asyncio.create_task(
            self._track_timer(chat_id, track))

    async def _track_timer(self, chat_id: int, track: dict) -> None:
        dur = track.get("duration", 0) or 0
        if dur <= 0:
            return
        speed = self._speed.get(chat_id, 1.0)
        effective = int(dur / speed) if speed > 0 else dur
        slept = 0
        while slept < effective + 1:
            await asyncio.sleep(1)
            current = self._current.get(chat_id)
            if not current or current.get("title") != track.get("title"):
                return
            if not self._paused.get(chat_id, False):
                slept += 1
        current = self._current.get(chat_id)
        if not current or current.get("title") != track.get("title"):
            return
        if self._repeat.get(chat_id, False):
            try:
                if track.get("webpage_url") and not track.get("file_path"):
                    with contextlib.suppress(Exception):
                        info = await self._extract_track_info(track["webpage_url"])
                        track["url"] = info.get("url", track.get("url"))
                await self._play_stream(chat_id, track)
                await self._refresh_panel(chat_id)
            except Exception as e:
                logger.warning("VoiceModRemake repeat: %s", e)
        else:
            await self._handle_track_end(chat_id)

    async def _handle_track_end(self, chat_id: int) -> None:
        if chat_id in self._expected_leave:
            return
        self._current.pop(chat_id, None)
        queue = self._queue.get(chat_id, [])
        if queue:
            next_track = queue.pop(0)
            try:
                await self._play_stream(chat_id, next_track)
                await self._refresh_panel(chat_id)
            except Exception as e:
                logger.warning("VoiceModRemake next track: %s", e)
        else:
            await self._leave_call(chat_id)

    async def _leave_call(self, chat_id: int) -> None:
        self._expected_leave.add(chat_id)
        timer = self._timers.pop(chat_id, None)
        if timer:
            timer.cancel()
        if self._tgcalls:
            with contextlib.suppress(Exception):
                if hasattr(self._tgcalls, "leave_call"):
                    await self._tgcalls.leave_call(chat_id)
                elif hasattr(self._tgcalls, "leave_group_call"):
                    await self._tgcalls.leave_group_call(chat_id)
        self._queue.pop(chat_id, None)
        self._current.pop(chat_id, None)
        self._paused.pop(chat_id, None)
        self._muted.pop(chat_id, None)
        self._speed.pop(chat_id, None)
        self._panel_chat.pop(chat_id, None)
        call = self._panel_call.pop(chat_id, None)
        if call is not None:
            await self._edit_call(call, self._stopped_text())

    # ---------- panel (rich form, как FirstComment) ----------
    def _stopped_text(self) -> str:
        return (f"<p>{EMOJI_RICH['error']} <b>[VoiceModRemake]</b> "
                "⏹ Остановлено, очередь очищена.</p>")

    def _format_now(self, chat_id: int, rich: bool = True) -> str:
        curr = self._current.get(chat_id)
        if not curr:
            return "📭 Очередь пуста."
        speed = self._speed.get(chat_id, 1.0)
        title = html.escape(str(curr.get("title", "Неизвестно")))
        state = "⏸ Пауза" if self._paused.get(chat_id) else "▶️ Играет"
        if self._muted.get(chat_id):
            state += " · 🔇 мут"
        lines = [
            f"<b>[VoiceModRemake] 🎧 Сейчас играет:</b>",
            f"🎵 <b>Трек:</b> <code>{title}</code>",
            f"⏱ <b>Длительность:</b> "
            f"<code>{self._format_duration(curr.get('duration'))}</code>",
            f"⚡️ <b>Скорость:</b> <code>{speed}x</code> · {state}",
            f"📊 <b>В очереди:</b> <code>{len(self._queue.get(chat_id, []))}</code>",
        ]
        return "<br/>".join(lines) if rich else "\n".join(lines)

    def _rich_button(self, label: str, callback, args: tuple = (),
                     style: str | None = None) -> str:
        kwargs: dict[str, Any] = {"args": args, "ttl": 3600, "html_tag": True}
        if self._me_id:
            kwargs["allow_user"] = self._me_id
        if style:
            kwargs["style"] = style
        try:
            return self.Button.rich.inline(label, callback, **kwargs)
        except Exception:
            kwargs.pop("style", None)
            try:
                return self.Button.rich.inline(label, callback, **kwargs)
            except Exception:
                return f"<tg-badge>{html.escape(label)}</tg-badge>"

    def _panel_text(self, chat_id: int) -> str:
        speed = self._speed.get(chat_id, 1.0)
        repeat = self._repeat.get(chat_id, False)
        rows = [
            [self._rich_button("⏸ Пауза/Плей", self._cb_toggle_play, (chat_id,)),
             self._rich_button("🔇 Звук", self._cb_toggle_mute, (chat_id,))],
            [self._rich_button("➖ 0.1x", self._cb_change_speed, (chat_id, -0.1)),
             self._rich_button(f"⚡️ {speed:.1f}x", self._cb_reset_speed, (chat_id,)),
             self._rich_button("➕ 0.1x", self._cb_change_speed, (chat_id, 0.1))],
            [self._rich_button("⏭ Пропуск", self._cb_skip, (chat_id,)),
             self._rich_button("⏹ Стоп", self._cb_stop, (chat_id,), style="danger")],
            [self._rich_button("🔂 Повтор: ВКЛ" if repeat else "🔁 Повтор: ВЫКЛ",
                               self._cb_toggle_repeat, (chat_id,))],
        ]
        body = "".join(f"<p>{' '.join(row)}</p>" for row in rows)
        return f"<p>{self._format_now(chat_id)}</p>{body}"

    async def _send_panel(self, event, chat_id: int) -> bool:
        """Rich-пульт в чат команды. False -> вызывающий покажет текст."""
        panel_chat = getattr(event, "chat_id", None) or chat_id
        try:
            rich_form = getattr(self.subinline, "rich_form", None)
            if rich_form is None:
                return False
            success, _msg = await rich_form(
                panel_chat, self._panel_text(chat_id), ttl=3600)
            if success:
                self._panel_chat[chat_id] = panel_chat
                with contextlib.suppress(Exception):
                    await event.delete()
                return True
        except Exception as e:
            logger.warning("VoiceModRemake panel form: %s", e)
        return False

    async def _edit_call(self, call, text: str) -> bool:
        try:
            edit_rich = getattr(call, "edit_rich", None)
            if edit_rich is not None:
                await edit_rich(html=text)
                return True
            from core.lib.types.inline_message import InlineMessage
            await InlineMessage.from_event(
                call, kernel=self.kernel).edit_rich(html=text)
            return True
        except Exception as e:
            if "MessageNotModified" in type(e).__name__:
                return True
            logger.warning("VoiceModRemake panel edit: %s", e)
            return False

    async def _refresh_panel(self, chat_id: int) -> None:
        # Автообновление (следующий трек/повтор) возможно только через
        # последний callback пульта; без него текст пульта просто устареет,
        # актуальное состояние всегда даёт vnow.
        call = self._panel_call.get(chat_id)
        if call is not None:
            await self._edit_call(call, self._panel_text(chat_id))

    @staticmethod
    async def _cb_answer(call, text: str = "") -> None:
        with contextlib.suppress(Exception):
            await call.answer(text)

    async def _cb_refresh(self, call, chat_id: int) -> None:
        self._panel_call[chat_id] = call
        await self._cb_answer(call)
        await self._edit_call(call, self._panel_text(chat_id))

    # ---------- panel callbacks ----------
    async def _cb_toggle_play(self, call, chat_id: int) -> None:
        is_paused = self._paused.get(chat_id, False)
        if self._tgcalls:
            func = getattr(self._tgcalls, "resume" if is_paused else "pause")
            await func(chat_id)
        self._paused[chat_id] = not is_paused
        await self._cb_refresh(call, chat_id)

    async def _cb_toggle_mute(self, call, chat_id: int) -> None:
        is_muted = self._muted.get(chat_id, False)
        if self._tgcalls:
            func = getattr(self._tgcalls, "unmute" if is_muted else "mute")
            await func(chat_id)
        self._muted[chat_id] = not is_muted
        await self._cb_refresh(call, chat_id)

    async def _cb_change_speed(self, call, chat_id: int, delta: float) -> None:
        curr_speed = self._speed.get(chat_id, 1.0)
        new_speed = round(max(0.5, min(2.5, curr_speed + delta)), 2)
        if new_speed == curr_speed:
            await self._cb_answer(call, f"Скорость уже {curr_speed}x")
            return
        self._speed[chat_id] = new_speed
        self._panel_call[chat_id] = call
        curr = self._current.get(chat_id)
        if curr:
            await self._edit_call(
                call, f"<p><b>[VoiceModRemake]</b> ⚙️ <i>Устанавливаю "
                      f"скорость {new_speed}x...</i></p>")
            await self._play_stream(chat_id, curr)
        await self._cb_refresh(call, chat_id)

    async def _cb_reset_speed(self, call, chat_id: int) -> None:
        self._speed[chat_id] = 1.0
        self._panel_call[chat_id] = call
        curr = self._current.get(chat_id)
        if curr:
            await self._edit_call(
                call, "<p><b>[VoiceModRemake]</b> ⚙️ <i>Сбрасываю скорость "
                      "до нормальной...</i></p>")
            await self._play_stream(chat_id, curr)
        await self._cb_refresh(call, chat_id)

    async def _cb_skip(self, call, chat_id: int) -> None:
        self._panel_call[chat_id] = call
        await self._cb_answer(call, "Пропуск")
        self._expected_leave.discard(chat_id)
        await self._handle_track_end(chat_id)
        if chat_id in self._current:
            await self._edit_call(call, self._panel_text(chat_id))

    async def _cb_stop(self, call, chat_id: int) -> None:
        self._panel_call[chat_id] = call
        await self._cb_answer(call, "Стоп")
        await self._leave_call(chat_id)  # сам отредактирует пульт в «остановлено»

    async def _cb_toggle_repeat(self, call, chat_id: int) -> None:
        self._repeat[chat_id] = not self._repeat.get(chat_id, False)
        await self._cb_refresh(call, chat_id)

    # ---------- commands ----------
    @command("vplay", doc_ru="[чат] <ссылка/поиск/реплай> — включить или добавить трек в очередь",
             doc_en="[chat] <link/search/reply> — play or queue a track")
    async def cmd_vplay(self, event) -> None:
        if not await self._require_calls(event):
            return
        args = self._args(event)
        chat_id, query = await self._resolve_target(event, args)
        message = event if isinstance(getattr(event, "message", None), (str, type(None))) else event.message
        reply = None
        with contextlib.suppress(Exception):
            reply = await message.get_reply_message()
        target_media = None
        if reply is not None and getattr(reply, "media", None):
            target_media = reply
        elif getattr(message, "media", None):
            target_media = message
        if not query and target_media is None:
            await self._answer(
                event, f"<b>[VoiceModRemake]</b> {EMOJI['warning']} Укажите "
                       "ссылку, поисковый запрос или ответьте на аудио/видео!")
            return
        await self._answer(
            event, f"<b>[VoiceModRemake]</b> {EMOJI['search']} "
                   "Поиск и обработка трека...")
        track = None
        if target_media is not None:
            is_video = bool(getattr(target_media, "video", False)
                            or getattr(target_media, "video_note", False))
            ext = ".mp4" if is_video else ".mp3"
            temp_file = os.path.join(
                self._temp_dir, f"dl_{uuid.uuid4().hex[:8]}{ext}")
            try:
                await target_media.download_media(file=temp_file)
            except OSError as e:
                if e.errno != 28:
                    await self._answer(event, self._err(e))
                    return
                shutil.rmtree(self._temp_dir, ignore_errors=True)
                os.makedirs(self._temp_dir, exist_ok=True)
                try:
                    await target_media.download_media(file=temp_file)
                except Exception as inner:
                    await self._answer(event, self._err(
                        f"Недостаточно места на диске: {inner}"))
                    return
            file_obj = getattr(target_media, "file", None)
            track = {
                "title": getattr(file_obj, "name", None) or "Медиафайл",
                "duration": getattr(file_obj, "duration", 0) or 0,
                "file_path": temp_file,
                "is_video": is_video,
            }
        else:
            try:
                track = await self._extract_track_info(query)
            except Exception as e:
                await self._answer(event, self._err(
                    f"yt-dlp: {e} (установлен ли yt-dlp?)"))
                return
        if chat_id in self._current:
            self._queue.setdefault(chat_id, []).append(track)
            await self._answer(
                event,
                f"<b>[VoiceModRemake] 📥 Добавлено в очередь "
                f"(#{len(self._queue[chat_id])}):</b>\n"
                f"🎵 <code>{html.escape(str(track['title']))}</code>")
            return
        try:
            await self._play_stream(chat_id, track)
        except Exception as e:
            await self._answer(event, self._err(e))
            return
        if not await self._send_panel(event, chat_id):
            p = self._p()
            await self._answer(
                event, self._format_now(chat_id, rich=False)
                + f"\n\n<i>Пульт: <code>{p}vpause</code> · <code>{p}vmute</code> · "
                  f"<code>{p}vskip</code> · <code>{p}vloop</code> · "
                  f"<code>{p}vstop</code></i>")

    @command("vnow", doc_ru="[чат] — текущий трек и пульт управления",
             doc_en="[chat] — current track and control panel")
    async def cmd_vnow(self, event) -> None:
        chat_id, _ = await self._resolve_target(event, self._args(event))
        if chat_id not in self._current:
            await self._answer(event, "<b>[VoiceModRemake]</b> 📭 Очередь пуста.")
            return
        if not await self._send_panel(event, chat_id):
            await self._answer(event, self._format_now(chat_id, rich=False))

    @command("vpause", doc_ru="[чат] — пауза/продолжить",
             doc_en="[chat] — pause/resume")
    async def cmd_vpause(self, event) -> None:
        chat_id, _ = await self._resolve_target(event, self._args(event))
        if chat_id not in self._current:
            await self._answer(event, "<b>[VoiceModRemake]</b> ❌ Бот не в голосовом чате.")
            return
        is_paused = self._paused.get(chat_id, False)
        if self._tgcalls:
            func = getattr(self._tgcalls, "resume" if is_paused else "pause")
            await func(chat_id)
        self._paused[chat_id] = not is_paused
        await self._refresh_panel(chat_id)
        await self._answer(
            event, "<b>[VoiceModRemake]</b> "
                   + ("▶️ Воспроизведение возобновлено." if is_paused
                      else "⏸ Воспроизведение приостановлено."))

    @command("vmute", doc_ru="[чат] — заглушить/включить бота",
             doc_en="[chat] — mute/unmute the bot")
    async def cmd_vmute(self, event) -> None:
        chat_id, _ = await self._resolve_target(event, self._args(event))
        if chat_id not in self._current:
            await self._answer(event, "<b>[VoiceModRemake]</b> ❌ Бот не в голосовом чате.")
            return
        is_muted = self._muted.get(chat_id, False)
        if self._tgcalls:
            func = getattr(self._tgcalls, "unmute" if is_muted else "mute")
            await func(chat_id)
        self._muted[chat_id] = not is_muted
        await self._refresh_panel(chat_id)
        await self._answer(
            event, "<b>[VoiceModRemake]</b> "
                   + ("🔈 Микрофон включен." if is_muted
                      else "🔇 Микрофон заглушен."))

    @command("vloop", doc_ru="[чат] — повтор трека вкл/выкл",
             doc_en="[chat] — toggle track repeat")
    async def cmd_vloop(self, event) -> None:
        chat_id, _ = await self._resolve_target(event, self._args(event))
        state = not self._repeat.get(chat_id, False)
        self._repeat[chat_id] = state
        await self._refresh_panel(chat_id)
        await self._answer(
            event, "<b>[VoiceModRemake]</b> "
                   + ("🔂 Повтор трека включён." if state
                      else "🔁 Повтор трека выключен."))

    @command("vskip", doc_ru="[чат] — пропустить трек",
             doc_en="[chat] — skip the track")
    async def cmd_vskip(self, event) -> None:
        chat_id, _ = await self._resolve_target(event, self._args(event))
        if chat_id not in self._current:
            await self._answer(event, "<b>[VoiceModRemake]</b> 📭 Очередь пуста.")
            return
        self._expected_leave.discard(chat_id)
        await self._handle_track_end(chat_id)
        if chat_id in self._current:
            await self._answer(event, self._format_now(chat_id, rich=False))
        else:
            await self._answer(event, "<b>[VoiceModRemake]</b> ⏭ Пропущено, очередь пуста.")

    @command("vstop", doc_ru="[чат] — стоп, очистить очередь и выйти",
             doc_en="[chat] — stop, clear queue and leave")
    async def cmd_vstop(self, event) -> None:
        chat_id, _ = await self._resolve_target(event, self._args(event))
        await self._leave_call(chat_id)
        await self._answer(event, "<b>[VoiceModRemake]</b> ⏹ Остановлено, очередь очищена.")

    @command("vjoin", doc_ru="[чат] — подключиться к голосовому чату без звука",
             doc_en="[chat] — join the voice chat silently")
    async def cmd_vjoin(self, event) -> None:
        if not await self._require_calls(event):
            return
        chat_id, _ = await self._resolve_target(event, self._args(event))
        silence_path = os.path.join(self._temp_dir, "silence.wav")
        if not os.path.exists(silence_path):
            with open(silence_path, "wb") as f:
                f.write(b"\x00" * 192000)
        try:
            stream = self._make_stream(silence_path, False)
            if hasattr(self._tgcalls, "play"):
                await self._tgcalls.play(chat_id, stream)
            else:
                await self._tgcalls.join_group_call(chat_id, stream)
            await self._answer(
                event, f"<b>[VoiceModRemake]</b> {EMOJI['green']} "
                       "🎙 Подключился к голосовому чату.")
        except Exception as e:
            await self._answer(event, self._err(e))

    @command("vleave", doc_ru="[чат] — покинуть голосовой чат",
             doc_en="[chat] — leave the voice chat")
    async def cmd_vleave(self, event) -> None:
        chat_id, _ = await self._resolve_target(event, self._args(event))
        await self._leave_call(chat_id)
        await self._answer(event, "<b>[VoiceModRemake]</b> 🚪 Покинул голосовой чат.")

    @command("vclear", doc_ru="Очистить временную папку загрузок модуля",
             doc_en="Clear the module's temp download folder")
    async def cmd_vclear(self, event) -> None:
        try:
            shutil.rmtree(self._temp_dir, ignore_errors=True)
            os.makedirs(self._temp_dir, exist_ok=True)
            await self._answer(
                event, f"<b>[VoiceModRemake]</b> {EMOJI['check']} "
                       "🧹 Временная папка успешно очищена от файлов!")
        except Exception as e:
            await self._answer(event, self._err(e))
