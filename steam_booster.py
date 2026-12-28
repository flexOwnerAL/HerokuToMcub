# meta developer: @ReMMods && ported to mcub by @rootslop
# meta banner: https://raw.githubusercontent.com/Remiuc0ff/ii-bot-tupa/main/1796996614035.jpg
# requires: steamio
# name: SteamBooster
# author: @ReMMods && ported to mcub by @rootslop
# version: 1.0.1
# description: Накрутка времени в играх Steam (нативный порт под MCUB)
"""
SteamBooster — нативный MCUB-fork порт.

Накрутка часов в Steam через steamio: логин (с сохранением
refresh_token сессии в db модуля), Steam Guard / 2FA код командой,
до 32 AppID одновременно, автозапуск после перезагрузки юзербота,
если накрутка была активна.

Конфиг (все значения строками, как принято в MCUB):
  username / password / shared_secret — креды Steam;
  app_ids — AppID через запятую, например "730, 570, 4150720";
  auto_resume — "true"/"false".

steamio импортируется лениво: без него модуль грузится и честно
пишет ошибку в ответ на команду. Проверка подписки на канал
оригинала в порте убрана.

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический), затем заполнить конфиг модуля.
"""

from __future__ import annotations

import asyncio
import contextlib
import html
import inspect
import json
import logging
import sys
import time
import traceback
from typing import Any

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import ConfigValue, ModuleConfig, String

logger = logging.getLogger(__name__)

# Премиум-эмодзи Material Expressive, реальные ID (href-форма).
_EMOJI_IDS = {
    "check": ("5118861066981344121", "✅"),
    "warning": ("5348171325124943057", "🔺"),
    "error": ("5352826511328061481", "✖️"),
    "settings": ("5348038425951904524", "🎚️"),
    "shield": ("5350363386238512939", "🔘"),
    "clock": ("5418384076090420168", "⏳"),
    "green": ("5280654855843646320", "🟢"),
}
EMOJI = {
    key: f'<a href="tg://emoji?id={emoji_id}">{char}</a>'
    for key, (emoji_id, char) in _EMOJI_IDS.items()
}


def _fmt_err(exc: BaseException) -> str:
    if isinstance(exc, BaseExceptionGroup):
        return "\n".join(
            f"[{i}] {_fmt_err(sub)}" for i, sub in enumerate(exc.exceptions, 1))
    tb = traceback.extract_tb(exc.__traceback__)
    loc = f" ({tb[-1].filename.split('/')[-1]}:{tb[-1].lineno})" if tb else ""
    return f"{type(exc).__name__}: {exc}{loc}"


class SteamBooster(ModuleBase):
    name = "SteamBooster"
    version = "1.0.0"
    author = "@ReMMods && ported to mcub by @rootslop"
    description = {
        "ru": "Накрутка времени в играх Steam",
        "en": "Idle Steam games to farm playtime",
    }

    # MCUB-конфиг: всё строками, парсим сами.
    config = ModuleConfig(
        ConfigValue("username", "", description="Логин Steam",
                    validator=String()),
        ConfigValue("password", "", description="Пароль Steam",
                    validator=String()),
        ConfigValue("shared_secret", "",
                    description="Shared Secret (опционально)",
                    validator=String()),
        ConfigValue("app_ids", "4150720",
                    description="AppID игр через запятую, напр. 730, 570",
                    validator=String()),
        ConfigValue("auto_resume", "true",
                    description="Автозапуск накрутки после перезагрузки (true/false)",
                    validator=String()),
    )

    _ui_texts = {
        "ru": {
            "cmd_steamstart": "[app_id ...] — запустить накрутку часов в Steam",
            "cmd_steamcode": "<код> — ввести код Steam Guard / 2FA",
            "cmd_steamstop": "Остановить накрутку часов",
            "cmd_steamstatus": "Статус накрутки и время текущей сессии",
        },
        "en": {
            "cmd_steamstart": "[app_id ...] — start idling Steam games",
            "cmd_steamcode": "<code> — submit Steam Guard / 2FA code",
            "cmd_steamstop": "Stop idling Steam games",
            "cmd_steamstatus": "Idling status and current session time",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._steam = None          # модуль steam (steamio), лениво
        self._steam_http = None
        self._client = None         # steam.Client
        self._task: asyncio.Task | None = None
        self._running = False
        self._start_time: float | None = None
        self._active_apps: list[int] = []
        self._code_future: asyncio.Future | None = None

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
        if event is None:
            return
        with contextlib.suppress(Exception):
            await self.edit(event, text, as_html=True)

    def _cfg(self, key: str) -> str:
        try:
            return str(self.config.get(key) or "")
        except Exception:
            return ""

    def _cfg_app_ids(self) -> list[int]:
        raw = self._cfg("app_ids").replace(";", ",").replace(" ", ",")
        ids = []
        for part in raw.split(","):
            part = part.strip()
            if part.isdigit():
                ids.append(int(part))
        return ids

    def _cfg_auto_resume(self) -> bool:
        return self._cfg("auto_resume").strip().lower() in (
            "true", "1", "yes", "on", "да")

    def _texts(self) -> dict:
        p = self._p()
        return {
            "no_creds": (f"{EMOJI['error']} <b>Укажите логин и пароль Steam "
                         "в конфиге модуля SteamBooster.</b>"),
            "no_games": (f"{EMOJI['error']} <b>Не указаны AppID игр.</b>\n"
                         "Укажите в конфиге (через запятую) или командой "
                         f"<code>{p}steamstart 4150720</code>"),
            "already": (f"{EMOJI['warning']} <b>Накрутка уже запущена.</b>\n"
                        f"Остановите её через <code>{p}steamstop</code>"),
            "starting": f"{EMOJI['clock']} <b>Подключаюсь к Steam...</b>",
            "need_code": (f"{EMOJI['shield']} <b>Нужен код Steam Guard / 2FA.</b>\n"
                          f"Введите: <code>{p}steamcode КОД</code>"),
            "code_sent": f"{EMOJI['clock']} <b>Код отправлен, завершаю вход...</b>",
            "no_wait_code": "<b>ℹ️ Сейчас код не требуется.</b>",
            "stopped": "<b>🛑 Накрутка остановлена.</b>",
            "not_running": "<b>ℹ️ Накрутка не активна.</b>",
        }

    # ---------- state (db, json) ----------
    async def _db_get_json(self, key: str) -> dict:
        try:
            raw = await self.db.db_get(self.name, key)
            data = json.loads(raw) if isinstance(raw, str) and raw.strip() else {}
        except Exception:
            data = {}
        return data if isinstance(data, dict) else {}

    async def _db_set_json(self, key: str, data: dict) -> None:
        with contextlib.suppress(Exception):
            await self.db.db_set(self.name, key, json.dumps(data))

    async def _get_state(self) -> dict:
        return await self._db_get_json("state")

    async def _set_state(self, active: bool,
                         app_ids: list[int] | None = None) -> None:
        await self._db_set_json("state", {
            "active": active,
            "app_ids": list(app_ids) if app_ids is not None
                       else list(self._active_apps),
        })

    async def _load_session(self, username: str) -> dict:
        sessions = await self._db_get_json("sessions")
        data = sessions.get(username.lower(), {})
        return data if isinstance(data, dict) else {}

    async def _save_session(self, username: str, client) -> None:
        if not username:
            return
        sessions = await self._db_get_json("sessions")
        entry = dict(sessions.get(username.lower(), {}))
        for obj in (client, getattr(client, "http", None)):
            if not obj:
                continue
            for key in ("refresh_token", "access_token", "steam_id",
                        "account_name"):
                val = getattr(obj, key, None)
                if val is not None:
                    entry[key] = val
        if entry:
            sessions[username.lower()] = entry
            await self._db_set_json("sessions", sessions)

    async def _clear_session(self, username: str) -> None:
        sessions = await self._db_get_json("sessions")
        if sessions.pop(username.lower(), None) is not None:
            await self._db_set_json("sessions", sessions)

    # ---------- lazy steamio ----------
    def _import_steam(self):
        """Импорт steamio с патчами совместимости из оригинала. Бросает при отсутствии."""
        if self._steam is not None:
            return self._steam
        # Патчи оригинала: compression.zstandard и aiohttp mixin.
        with contextlib.suppress(Exception):
            import compression.zstd as _zstd
            sys.modules.setdefault("compression.zstandard", _zstd)
        with contextlib.suppress(Exception):
            import aiohttp.streams as _streams
            if not hasattr(_streams, "AsyncStreamReaderMixin"):
                _streams.AsyncStreamReaderMixin = type(
                    "AsyncStreamReaderMixin", (), {})
        import steam  # steamio
        self._steam = steam
        with contextlib.suppress(Exception):
            import steam.http as steam_http
            self._steam_http = steam_http
        return steam

    # ---------- lifecycle ----------
    async def on_load(self) -> None:
        await super().on_load()
        with contextlib.suppress(Exception):
            self.kernel.store_module_config_schema(self.name, self.config)
        state = await self._get_state()
        if (self._cfg_auto_resume() and state.get("active")
                and self._cfg("username").strip() and self._cfg("password")):
            app_ids = state.get("app_ids") or self._cfg_app_ids()
            if app_ids:
                asyncio.create_task(
                    self._start_booster([int(x) for x in app_ids][:32],
                                        event=None))

    async def on_unload(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
        await self._cleanup()
        await super().on_unload()

    # ---------- booster core ----------
    async def _cleanup(self) -> None:
        self._running = False
        self._start_time = None
        if self._code_future and not self._code_future.done():
            self._code_future.cancel()
        self._code_future = None
        if self._client:
            with contextlib.suppress(Exception):
                await self._client.close()
            self._client = None

    async def _set_apps(self, client, app_ids: list[int]) -> None:
        steam = self._steam
        cls = getattr(steam, "App", None) or getattr(steam, "Game", None)
        objs = [cls(id=i) for i in app_ids]
        params = inspect.signature(client.change_presence).parameters
        if "apps" in params:
            await client.change_presence(apps=objs)
        elif "games" in params:
            await client.change_presence(games=objs)
        elif "app" in params:
            await client.change_presence(app=objs[0])
        else:
            await client.change_presence(game=objs[0])

    async def _login(self, client, username: str, password: str,
                     secret: str | None) -> None:
        saved = await self._load_session(username)
        params = inspect.signature(client.login).parameters
        if saved.get("refresh_token") and "refresh_token" in params:
            kw: dict[str, Any] = {"refresh_token": saved["refresh_token"]}
            if "username" in params:
                kw["username"] = username
            elif "account_name" in params:
                kw["account_name"] = username
            try:
                await client.login(**kw)
                await self._save_session(username, client)
                return
            except Exception:
                await self._clear_session(username)
        kw = {"username": username, "password": password}
        if secret:
            kw["shared_secret"] = secret
        await client.login(**kw)
        await self._save_session(username, client)

    async def _notify(self, event, text: str) -> None:
        if event is not None:
            await self._answer(event, text)
        else:
            with contextlib.suppress(Exception):
                await self.client.send_message("me", text, parse_mode="html")

    async def _start_booster(self, app_ids: list[int], event=None) -> None:
        texts = self._texts()
        username = self._cfg("username").strip()
        password = self._cfg("password")
        secret = self._cfg("shared_secret").strip() or None
        if not username or not password:
            await self._notify(event, texts["no_creds"])
            return
        try:
            steam = self._import_steam()
        except Exception as e:
            await self._notify(event, (
                f"{EMOJI['error']} <b>steamio недоступен:</b> "
                f"<code>{html.escape(_fmt_err(e))}</code>\n"
                "Установи зависимость модуля: <code>steamio</code>."))
            return

        await self._cleanup()
        await self._notify(event, texts["starting"])

        client = steam.Client()
        self._client = client
        self._active_apps = app_ids[:32]
        await self._set_state(True, self._active_apps)

        async def _ainput(prompt: str = "") -> str:
            self._code_future = asyncio.get_running_loop().create_future()
            chat = getattr(event, "chat_id", None) if event is not None else "me"
            with contextlib.suppress(Exception):
                await self.client.send_message(
                    chat, texts["need_code"], parse_mode="html",
                    reply_to=getattr(event, "id", None))
            return await asyncio.wait_for(self._code_future, timeout=180)

        if hasattr(steam, "utils") and hasattr(steam.utils, "ainput"):
            steam.utils.ainput = _ainput
        if self._steam_http and hasattr(self._steam_http, "ainput"):
            self._steam_http.ainput = _ainput

        @client.event
        async def on_ready():
            try:
                await self._save_session(username, client)
                await self._set_apps(client, self._active_apps)
                self._running = True
                self._start_time = time.time()
                await self._set_state(True, self._active_apps)
                await self._notify(event, (
                    f"{EMOJI['check']} <b>Вход выполнен! Накрутка запущена.</b>\n"
                    f"<b>AppID:</b> <code>"
                    f"{', '.join(map(str, self._active_apps))}</code>"))
            except Exception as e:
                await self._notify(event, (
                    f"{EMOJI['error']} <b>Ошибка Steam:</b>\n"
                    f"<code>{html.escape(_fmt_err(e))}</code>"))

        async def _run():
            try:
                await self._login(client, username, password, secret)
            except asyncio.TimeoutError:
                await self._notify(event, (
                    f"{EMOJI['error']} <b>Ошибка Steam:</b>\n"
                    "<code>Время ожидания кода истекло (3 мин).</code>"))
                await self._cleanup()
            except asyncio.CancelledError:
                await self._cleanup()
            except Exception as e:
                await self._notify(event, (
                    f"{EMOJI['error']} <b>Ошибка Steam:</b>\n"
                    f"<code>{html.escape(_fmt_err(e))}</code>"))
                await self._cleanup()

        self._task = asyncio.create_task(_run())

    # ---------- commands ----------
    @command("steamstart", doc_ru="[app_id ...] — запустить накрутку часов в Steam",
             doc_en="[app_id ...] — start idling Steam games")
    async def cmd_steamstart(self, event) -> None:
        texts = self._texts()
        if self._running:
            await self._answer(event, texts["already"])
            return
        args = self._args(event).replace(",", " ").split()
        if args:
            try:
                app_ids = [int(x) for x in args]
            except ValueError:
                await self._answer(event, texts["no_games"])
                return
        else:
            app_ids = self._cfg_app_ids()
        if not app_ids:
            await self._answer(event, texts["no_games"])
            return
        await self._start_booster(app_ids, event=event)

    @command("steamcode", doc_ru="<код> — ввести код Steam Guard / 2FA",
             doc_en="<code> — submit Steam Guard / 2FA code")
    async def cmd_steamcode(self, event) -> None:
        texts = self._texts()
        code = self._args(event).strip()
        if not code:
            await self._answer(event, texts["need_code"])
            return
        if self._code_future and not self._code_future.done():
            self._code_future.set_result(code)
            await self._answer(event, texts["code_sent"])
        else:
            await self._answer(event, texts["no_wait_code"])

    @command("steamstop", doc_ru="Остановить накрутку часов",
             doc_en="Stop idling Steam games")
    async def cmd_steamstop(self, event) -> None:
        texts = self._texts()
        await self._set_state(False)
        if not self._running and not self._client:
            await self._answer(event, texts["not_running"])
            return
        if self._task and not self._task.done():
            self._task.cancel()
        await self._cleanup()
        await self._answer(event, texts["stopped"])

    @command("steamstatus", doc_ru="Статус накрутки и время текущей сессии",
             doc_en="Idling status and current session time")
    async def cmd_steamstatus(self, event) -> None:
        texts = self._texts()
        if not self._running or not self._start_time:
            await self._answer(event, texts["not_running"])
            return
        elapsed = int(time.time() - self._start_time)
        hours, rem = divmod(elapsed, 3600)
        minutes = rem // 60
        await self._answer(event, (
            f"{EMOJI['green']} <b>Накрутка активна</b>\n"
            f"<b>AppID:</b> <code>{', '.join(map(str, self._active_apps))}</code>\n"
            f"<b>Сессия:</b> <code>{hours} ч. {minutes} мин.</code>"))
