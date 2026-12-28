# meta developer: @Scp079Modules && ported to mcub by @rootslop
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/WebShot_banner.jpeg
# requires: aiohttp
# License: MIT - You can modify this file but must keep author credit

# name: WebShot
# author: @Scp079Modules && ported to mcub by @rootslop
# version: 1.0.2
# description: Скриншоты сайтов по ссылке или реплаю (нативный порт под MCUB)
"""
WebShot — нативный MCUB-fork порт модуля скриншотов сайтов.

Команда (префикс свой, динамический):
  ws [-m] [-f] [-d] <ссылка> — скриншот сайта (или реплай на
  сообщение со ссылкой); алиас: webshot.
  -m — мобильный вьюпорт 390×844, -f — вся страница целиком,
  -d — отправить документом без сжатия.

Провайдеры по очереди: microlink.io, thum.io, wp.com/mshots.
Перед скриншотом (если включено в конфиге) проверяется HTTP-статус
и финальный URL после редиректов; для localhost/приватных IP
проверка пропускается, чтобы юзербот не ходил на локальные адреса.

Конфиг (все значения строками, как принято в MCUB):
  timeout — таймаут запроса, сек (5-90);
  send_doc — документом по умолчанию (true/false);
  check_url — проверять статус/редиректы (true/false);
  width / height — десктопный вьюпорт.

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import io
import ipaddress
import logging
import re
from typing import Any, Optional, Tuple
from urllib.parse import quote, urlencode, urlparse

import aiohttp

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import ConfigValue, ModuleConfig, String

logger = logging.getLogger(__name__)

# Премиум-эмодзи Material Expressive, реальные ID (href-форма).
_EMOJI_IDS = {
    "error": ("5352826511328061481", "✖️"),
    "warning": ("5348171325124943057", "🔺"),
    "clock": ("5418384076090420168", "⏳"),
    "link": ("5352830479877843657", "🌐"),
    "settings": ("5348038425951904524", "🎚️"),
    "send": ("5350454607048913749", "➡️"),
    "check": ("5118861066981344121", "✅"),
}
EMOJI = {
    key: f'<a href="tg://emoji?id={emoji_id}">{char}</a>'
    for key, (emoji_id, char) in _EMOJI_IDS.items()
}

URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+(?::\d+)?(?:/[^\s<>\"']*)?"
)

DESKTOP_DEFAULT = (1920, 1080)
MOBILE_DEFAULT = (390, 844)
_MAX_IMAGE_BYTES = 25 * 1024 * 1024


class WebShot(ModuleBase):
    name = "WebShot"
    version = "1.0.1"
    author = "@Scp079Modules && ported to mcub by @rootslop"
    description = {
        "ru": "Делает скриншоты сайтов по ссылке или реплаю",
        "en": "Screenshot websites by link or reply",
    }

    # MCUB-конфиг: всё строками, парсим и клампим сами.
    config = ModuleConfig(
        ConfigValue("timeout", "25",
                    description="Таймаут запроса в секундах (5-90)",
                    validator=String()),
        ConfigValue("send_doc", "false",
                    description="Отправлять скриншот документом (без сжатия) по умолчанию (true/false)",
                    validator=String()),
        ConfigValue("check_url", "true",
                    description="Проверять HTTP-статус и финальный URL (редиректы) (true/false)",
                    validator=String()),
        ConfigValue("width", str(DESKTOP_DEFAULT[0]),
                    description="Ширина окна для десктопного скриншота (320-3840)",
                    validator=String()),
        ConfigValue("height", str(DESKTOP_DEFAULT[1]),
                    description="Высота окна для десктопного скриншота (320-2160)",
                    validator=String()),
    )

    _ui_texts = {
        "ru": {
            "cmd_ws": "[-m] [-f] [-d] <ссылка | реплай> — скриншот сайта (-m мобильная, -f вся страница, -d документом)",
        },
        "en": {
            "cmd_ws": "[-m] [-f] [-d] <url | reply> — screenshot a website (-m mobile, -f full page, -d as document)",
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

    def _args(self, event) -> str:
        try:
            return (self.args_raw(event) or "").strip()
        except Exception:
            message = event if isinstance(getattr(event, "message", None), (str, type(None))) else event.message
            raw = (getattr(event, "raw_text", None)
                   or getattr(message, "raw_text", "") or "")
            parts = str(raw).split(maxsplit=1)
            return parts[1].strip() if len(parts) > 1 else ""

    async def _answer(self, event, text: str) -> None:
        try:
            await self.edit(event, text, as_html=True)
        except Exception as e:
            if "MessageNotModified" not in type(e).__name__:
                logger.debug("WebShot edit failed: %s", e)

    def _cfg(self, key: str) -> str:
        try:
            return str(self.config.get(key) or "").strip()
        except Exception:
            return ""

    def _cfg_int(self, key: str, default: int, lo: int, hi: int) -> int:
        try:
            value = int(float(self._cfg(key).replace(",", ".")))
        except (TypeError, ValueError):
            return default
        return max(lo, min(hi, value))

    def _cfg_bool(self, key: str, default: bool) -> bool:
        raw = self._cfg(key).lower()
        if raw in ("true", "1", "yes", "on", "да"):
            return True
        if raw in ("false", "0", "no", "off", "нет"):
            return False
        return default

    def _texts(self) -> dict:
        p = self._p()
        return {
            "no_url": (
                f"{EMOJI['error']} <b>Ссылка не найдена.</b>\n"
                f"Использование: <code>{p}ws [-m] [-f] [-d] &lt;ссылка&gt;</code> "
                "или реплай на сообщение со ссылкой.\n\n"
                "Флаги:\n"
                "• <code>-m</code> — мобильная версия (390×844)\n"
                "• <code>-f</code> — вся страница целиком\n"
                "• <code>-d</code> — отправить документом (без сжатия)"
            ),
            "loading": f"{EMOJI['clock']} <b>Делаю скриншот...</b>\n<code>{{url}}</code>",
            "failed": (
                f"{EMOJI['error']} <b>Не удалось сделать скриншот.</b>\n"
                "Все доступные сервисы вернули ошибку или не ответили вовремя."
            ),
            "caption_base": f"{EMOJI['link']} <b>WebShot</b> ({{mode}})\n🔗 <code>{{url}}</code>",
            "caption_redirect": f"\n{EMOJI['send']} <b>Финальный URL:</b> <code>{{final}}</code>",
            "caption_status": "\n📡 <b>HTTP:</b> <code>{status}</code>",
            "caption_provider": f"\n{EMOJI['settings']} <b>API:</b> <code>{{provider}}</code>",
        }

    async def on_load(self) -> None:
        await super().on_load()
        try:
            self.kernel.store_module_config_schema(self.name, self.config)
        except Exception:
            pass

    async def on_unload(self) -> None:
        await super().on_unload()

    # --- URL & inspection helpers ---

    @staticmethod
    def _extract_url(text: str) -> Optional[str]:
        match = URL_RE.search(text or "")
        if not match:
            return None
        raw = match.group(0).rstrip(".,);:!?")
        if not raw.startswith(("http://", "https://")):
            raw = "https://" + raw
        parsed = urlparse(raw)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return None
        return raw

    @staticmethod
    def _is_local_host(url: str) -> bool:
        host = (urlparse(url).hostname or "").lower()
        if host in ("localhost",) or host.endswith((".local", ".lan", ".internal")):
            return True
        try:
            return not ipaddress.ip_address(host).is_global
        except ValueError:
            return False

    async def _probe_url(
        self,
        session: aiohttp.ClientSession,
        url: str,
    ) -> Tuple[Optional[int], Optional[str]]:
        """Check HTTP status and final URL after redirects."""
        if self._is_local_host(url):
            return None, None
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            )
        }
        probe_timeout = aiohttp.ClientTimeout(total=8)
        try:
            async with session.head(
                url,
                allow_redirects=True,
                headers=headers,
                timeout=probe_timeout,
            ) as resp:
                return resp.status, str(resp.url)
        except Exception:
            try:
                async with session.get(
                    url,
                    allow_redirects=True,
                    headers=headers,
                    timeout=probe_timeout,
                ) as resp:
                    return resp.status, str(resp.url)
            except Exception:
                return None, None

    # --- Screenshot providers ---

    @staticmethod
    async def _read_capped(resp) -> Optional[bytes]:
        chunks = []
        total = 0
        async for chunk in resp.content.iter_chunked(1 << 16):
            total += len(chunk)
            if total > _MAX_IMAGE_BYTES:
                return None
            chunks.append(chunk)
        return b"".join(chunks)

    async def _fetch_microlink(
        self,
        session: aiohttp.ClientSession,
        url: str,
        width: int,
        height: int,
        mobile: bool,
        full_page: bool,
    ) -> Optional[bytes]:
        params = {
            "url": url,
            "screenshot": "true",
            "meta": "false",
            "embed": "screenshot.url",
            "viewport.width": str(width),
            "viewport.height": str(height),
            "viewport.isMobile": "true" if mobile else "false",
            "screenshot.fullPage": "true" if full_page else "false",
        }
        api_url = f"https://api.microlink.io/?{urlencode(params)}"
        async with session.get(api_url) as resp:
            if resp.status != 200:
                return None
            ctype = resp.headers.get("Content-Type", "")
            if not ctype.startswith("image/"):
                return None
            data = await self._read_capped(resp)
            return data if data and len(data) > 2048 else None

    async def _fetch_thumio(
        self,
        session: aiohttp.ClientSession,
        url: str,
        width: int,
        height: int,
        mobile: bool,
        full_page: bool,
    ) -> Optional[bytes]:
        if full_page:
            api_url = f"https://image.thum.io/get/width/{width}/fullpage/noanimate/{url}"
        else:
            api_url = f"https://image.thum.io/get/width/{width}/crop/{height}/noanimate/{url}"
        async with session.get(api_url) as resp:
            if resp.status != 200:
                return None
            ctype = resp.headers.get("Content-Type", "")
            if not ctype.startswith("image/"):
                return None
            data = await self._read_capped(resp)
            return data if data and len(data) > 2048 else None

    async def _fetch_mshots(
        self,
        session: aiohttp.ClientSession,
        url: str,
        width: int,
        height: int,
        mobile: bool,
        full_page: bool,
    ) -> Optional[bytes]:
        encoded = quote(url, safe="")
        api_url = f"https://s0.wp.com/mshots/v1/{encoded}?w={width}&h={height}"
        for attempt in range(2):
            async with session.get(api_url, allow_redirects=True) as resp:
                if resp.status != 200:
                    return None
                ctype = resp.headers.get("Content-Type", "")
                if ctype.startswith("image/jpeg") or ctype.startswith("image/png"):
                    data = await self._read_capped(resp)
                    if data and len(data) > 4096:
                        return data
            if attempt == 0:
                await asyncio.sleep(2.5)
        return None

    async def _capture(
        self,
        session: aiohttp.ClientSession,
        url: str,
        width: int,
        height: int,
        mobile: bool,
        full_page: bool,
    ) -> Tuple[Optional[bytes], Optional[str]]:
        providers = (
            ("microlink.io", self._fetch_microlink),
            ("thum.io", self._fetch_thumio),
            ("wp.com/mshots", self._fetch_mshots),
        )
        for name, fetcher in providers:
            try:
                data = await fetcher(session, url, width, height, mobile, full_page)
                if data:
                    return data, name
            except Exception:
                continue
        return None, None

    # --- Command ---

    @command(
        "ws",
        alias=["webshot"],
        doc_ru="[-m] [-f] [-d] <ссылка | реплай> — скриншот сайта (-m мобильная, -f вся страница, -d документом)",
        doc_en="[-m] [-f] [-d] <url | reply> — screenshot a website (-m mobile, -f full page, -d as document)",
    )
    async def cmd_ws(self, event) -> None:
        texts = self._texts()
        message = event if isinstance(getattr(event, "message", None), (str, type(None))) else event.message
        tokens = self._args(event).split()
        try:
            reply = await message.get_reply_message()
        except Exception:
            reply = None

        mobile = False
        full_page = False
        as_doc = self._cfg_bool("send_doc", False)
        url_parts = []

        for tok in tokens:
            low = tok.lower()
            if low in ("-m", "--mobile"):
                mobile = True
            elif low in ("-f", "--full"):
                full_page = True
            elif low in ("-d", "--doc"):
                as_doc = True
            else:
                url_parts.append(tok)

        source_text = " ".join(url_parts).strip()
        if not source_text and reply:
            source_text = getattr(reply, "raw_text", None) or ""

        url = self._extract_url(source_text)
        if not url:
            await self._answer(event, texts["no_url"])
            return

        await self._answer(
            event, texts["loading"].format(url=html.escape(url, quote=False)))

        width, height = (
            MOBILE_DEFAULT
            if mobile
            else (
                self._cfg_int("width", DESKTOP_DEFAULT[0], 320, 3840),
                self._cfg_int("height", DESKTOP_DEFAULT[1], 320, 2160),
            )
        )
        timeout = aiohttp.ClientTimeout(
            total=self._cfg_int("timeout", 25, 5, 90))

        http_status: Optional[int] = None
        final_url: Optional[str] = None
        image_bytes: Optional[bytes] = None
        provider_name: Optional[str] = None

        async with aiohttp.ClientSession(timeout=timeout) as session:
            if self._cfg_bool("check_url", True):
                http_status, final_url = await self._probe_url(session, url)

            target_url = final_url or url
            image_bytes, provider_name = await self._capture(
                session,
                target_url,
                width,
                height,
                mobile,
                full_page,
            )

        if not image_bytes:
            await self._answer(event, texts["failed"])
            return

        mode_parts = ["mobile" if mobile else f"{width}×{height}"]
        if full_page:
            mode_parts.append("full")
        mode_str = ", ".join(mode_parts)

        caption = texts["caption_base"].format(
            mode=mode_str,
            url=html.escape(url, quote=False),
        )
        if final_url and final_url.rstrip("/") != url.rstrip("/"):
            caption += texts["caption_redirect"].format(
                final=html.escape(final_url, quote=False))
        if http_status is not None:
            caption += texts["caption_status"].format(status=http_status)
        if provider_name:
            caption += texts["caption_provider"].format(provider=provider_name)

        domain = urlparse(url).netloc.replace(":", "_") or "webshot"
        buf = io.BytesIO(image_bytes)
        buf.name = f"{domain}.png"

        chat_id = getattr(event, "chat_id", None) or getattr(message, "chat_id", None)
        try:
            await self.client.send_file(
                chat_id,
                buf,
                caption=caption,
                parse_mode="html",
                force_document=as_doc,
                reply_to=reply.id if reply else None,
            )
        except Exception as e:
            logger.exception("WebShot send_file failed")
            await self._answer(
                event,
                f"{EMOJI['error']} <b>Не удалось отправить скриншот:</b> "
                f"<code>{html.escape(str(e), quote=False)}</code>",
            )
            return
        try:
            await event.delete()
        except Exception:
            pass
