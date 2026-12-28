# meta developer: @Scp079Modules && ported to mcub by @rootslop

# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/linktools_banner.jpg

# name: LinkTools
# author: @Scp079Modules && ported to mcub by @rootslop
# version: 3.0.3
# description: Сокращение URL, трассировка редиректов, чистка трекеров, QR-коды (нативный порт под MCUB)
# License: MIT - You can modify this file but must keep author credit
"""
LinkTools — нативный MCUB-fork порт модуля Scp079Modules.

Сокращает ссылки (is.gd, v.gd, spoo.me, da.gd, TinyURL, cleanuri,
пакетно до 8, с алиасом/паролем/лимитом кликов для spoo.me),
трассирует цепочки редиректов с SSRF-защитой и проверкой безопасности,
удаляет трекеры из URL, генерирует и декодирует QR-коды (URL, Wi-Fi,
vCard, OTP, geo, mailto, tel), показывает статистику кликов и ведёт
журнал сокращённых ссылок (хранится в БД MCUB).

Карточки с кнопками — rich-формы MCUB (subinline.rich_form +
Button.rich.inline); если rich-форма недоступна, карточка уходит
обычным текстом без кнопок. Кнопка «Открыть» в rich-форме — ссылка
в тексте карточки (URL-кнопок у rich-форм в образцах портов нет).
Премиум-эмодзи — в href-форме <a href="tg://emoji?id=..."> с реальными
ID из готовых MCUB-портов (в оригинале премиум-эмодзи не было), в
rich-форме автоматически переводятся в tg-emoji форму. Настройки —
в конфиге модуля (значения строковые, парсятся с клампом как в
оригинальных валидаторах). Опциональные библиотеки qrcode / cv2 /
pyzbar / Pillow подхватываются, если установлены; без них QR работает
через удалённый API (если разрешён в конфиге).

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import io
import ipaddress
import json
import logging
import math
import os
import re
import shutil
import socket
import tempfile
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional, Tuple
from urllib.parse import parse_qsl, quote, unquote, urlencode, urljoin, urlsplit, urlunsplit

import aiohttp

try:
    import qrcode
except ImportError:
    qrcode = None

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None
    np = None

try:
    from PIL import Image, ImageOps
except ImportError:
    Image = None
    ImageOps = None

try:
    from pyzbar.pyzbar import decode as pyzbar_decode
except ImportError:
    pyzbar_decode = None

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
    "wait": _ce("5332688668102525212", "⌛"),
    "link": _ce("5352830479877843657", "🌐"),
    "search": _ce("5348549041728826116", "🎯"),
    "settings": _ce("5348038425951904524", "🎚️"),
}

_HREF_EMOJI_RE = re.compile(
    r'<a\s+href=["\']tg://emoji\?id=(\d+)["\']\s*>(.*?)</a>', re.S)


def _esc(value: Any) -> str:
    return html.escape(str(value))


def _chat_id(target: Any) -> Optional[int]:
    chat_id = getattr(target, "chat_id", None)
    if chat_id is None:
        chat_id = getattr(getattr(target, "message", None), "chat_id", None)
    return chat_id


API_USER_AGENT = "LinkToolsMCUB/3.0 (https://t.me/Scp079Modules; aiohttp)"
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

CACHE_MAX_SIZE = 300
CACHE_TTL = 1800
HISTORY_MAX_SIZE = 100
STATE_MAX_SIZE = 120
MAX_BATCH_URLS = 8
BATCH_CONCURRENCY = 4
MAX_QR_IMAGE_BYTES = 10 * 1024 * 1024
MAX_HTML_SNIPPET_BYTES = 48 * 1024
MAX_BUTTON_URL_LEN = 2048

PROVIDERS: Dict[str, Dict[str, Any]] = {
    "isgd": {"name": "is.gd", "alias": True, "password": False, "max_clicks": False, "stats": True},
    "vgd": {"name": "v.gd", "alias": True, "password": False, "max_clicks": False, "stats": True},
    "spoome": {"name": "spoo.me", "alias": True, "password": True, "max_clicks": True, "stats": True},
    "dagd": {"name": "da.gd", "alias": True, "password": False, "max_clicks": False, "stats": False},
    "tinyurl": {"name": "TinyURL", "alias": False, "password": False, "max_clicks": False, "stats": False},
    "cleanuri": {"name": "CleanURI", "alias": False, "password": False, "max_clicks": False, "stats": False},
}

FALLBACK_ORDER = ("isgd", "spoome", "tinyurl", "dagd", "vgd", "cleanuri")

# Strictly ad/analytics tracking parameters safe to strip globally
TRACKING_EXACT: FrozenSet[str] = frozenset({
    "fbclid", "gclid", "dclid", "gbraid", "wbraid", "msclkid", "yclid", "ysclid",
    "twclid", "ttclid", "li_fat_id", "mc_cid", "mc_eid", "igshid", "igsh",
    "spm", "scm", "pvid", "algo_pvid", "algo_exp_id", "btsid", "ws_ab_test",
    "ref_src", "ref_url", "mkt_tok", "trk", "trkcampaign", "scid", "s_cid",
    "vero_id", "oly_enc_id", "oly_anon_id", "_hsenc", "_hsmi", "__hstc",
    "__hssc", "__hsfp", "hsctatracking", "wickedid", "rb_clickid", "sclid",
    "epik", "share_id", "share_from", "etext", "erid", "admitad_uid",
    "aff_platform", "aff_fcid", "aff_fsk", "aff_trace_key", "terminal_id",
    "afsmartredirect",
})

TRACKING_PREFIXES: Tuple[str, ...] = (
    "utm_", "ga_", "_ga", "pk_", "piwik_", "mtm_", "hsa_", "icid", "yclid_",
    "fb_", "mc_", "oly_", "vero_", "wicked", "pf_rd_", "pd_rd_",
)

# Domain-scoped tracking parameters (avoids breaking functional params like ?ref=main)
DOMAIN_TRACKING_EXACT: Dict[Tuple[str, ...], FrozenSet[str]] = {
    ("twitter.com", "x.com", "mobile.twitter.com", "fxtwitter.com", "vxtwitter.com"): frozenset({"s", "t"}),
    ("youtu.be", "youtube.com", "m.youtube.com", "music.youtube.com"): frozenset({"si", "feature", "pp"}),
    ("open.spotify.com", "spotify.com"): frozenset({"si", "nd", "context"}),
    ("ozon.ru", "wildberries.ru"): frozenset({
        "asb", "asb2", "avtc", "avte", "avts", "keywords", "sh", "from_sku", "from_url",
    }),
    ("instagram.com", "threads.net"): frozenset({"igshid", "igsh", "img_index"}),
    ("tiktok.com", "vm.tiktok.com", "vt.tiktok.com"): frozenset({"is_from_webapp", "sender_device", "sender_web_id", "_r", "_t"}),
    ("vk.com", "m.vk.com"): frozenset({"from", "ref"}),
}

AMAZON_TRACKING_EXACT: FrozenSet[str] = frozenset({
    "tag", "linkcode", "linkid", "psc", "keywords", "qid", "sr", "ref", "ref_", "crid", "sprefix",
})

URL_RE = re.compile(
    r"(?:https?://[^\s<>\"']+|(?:www\.)[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+(?:/[^\s<>\"']*)?)",
    re.IGNORECASE,
)

META_TAG_RE = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
HTTP_EQUIV_REFRESH_RE = re.compile(
    r"""http-equiv\s*=\s*(?:["']refresh["']|refresh(?=[\s>/]))""",
    re.IGNORECASE,
)
META_CONTENT_RE = re.compile(
    r"""content\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""",
    re.IGNORECASE,
)
META_URL_RE = re.compile(
    r"""url\s*=\s*(?:"([^"]+)"|'([^']+)'|([^;\s"']+))""",
    re.IGNORECASE,
)
META_CHARSET_RE = re.compile(
    r"""<meta[^>]+charset\s*=\s*["']?([a-zA-Z0-9._-]+)""",
    re.IGNORECASE,
)
CT_CHARSET_RE = re.compile(r"""charset\s*=\s*["']?([a-zA-Z0-9._-]+)""", re.IGNORECASE)
JS_REDIRECT_RE = re.compile(
    r"""(?:window\.)?location(?:\.href\s*=\s*|\.(?:replace|assign)\s*\(\s*)["']((?:https?://|/)[^"'<>\s]+)["']""",
    re.IGNORECASE,
)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


# ─── Data Models ────────────────────────────────────────────


@dataclass
class ShortFlags:
    provider: Optional[str] = None
    invalid_provider: Optional[str] = None
    alias: Optional[str] = None
    password: Optional[str] = None
    max_clicks: Optional[int] = None
    clean: Optional[bool] = None


@dataclass
class RedirectHop:
    url: str
    status: Any
    ip: Optional[str] = None
    hop_type: str = "HTTP"


@dataclass
class TraceResult:
    start_url: str
    final_url: str
    cleaned_final: str
    removed_trackers: List[str] = field(default_factory=list)
    chain: List[RedirectHop] = field(default_factory=list)
    final_ip: Optional[str] = None
    final_status: Optional[int] = None
    content_type: str = ""
    title: Optional[str] = None
    warnings: List[str] = field(default_factory=list)
    error: Optional[str] = None


# ─── Pure Utilities ─────────────────────────────────────────


def _safe_button_url(url: str) -> Optional[str]:
    """Validates a URL for Telegram inline URL buttons (must NOT be HTML-escaped)."""
    if not url:
        return None
    u = str(url).strip()
    if len(u) > MAX_BUTTON_URL_LEN:
        return None
    if any(ord(c) <= 0x20 or ord(c) == 0x7F for c in u):
        return None
    if not re.match(r"^https?://", u, re.IGNORECASE):
        return None
    try:
        parsed = urlsplit(u)
    except Exception:
        return None
    if not parsed.hostname:
        return None
    return u


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def _normalize_input_url(raw: str) -> Optional[str]:
    u = (raw or "").strip()
    if not u:
        return None

    # Strip matching wrapping delimiters
    while len(u) >= 2 and (
        (u[0], u[-1]) in (("<", ">"), ("(", ")"), ("[", "]"), ('"', '"'), ("'", "'"))
    ):
        u = u[1:-1].strip()

    u = u.lstrip("<([\"'")

    # Strip trailing punctuation and unbalanced closing brackets (preserves Wikipedia URLs)
    while u:
        last = u[-1]
        if last in ".,;:!?'\"":
            u = u[:-1]
        elif last == ")" and u.count(")") > u.count("("):
            u = u[:-1]
        elif last == "]" and u.count("]") > u.count("["):
            u = u[:-1]
        elif last == ">" and u.count(">") > u.count("<"):
            u = u[:-1]
        else:
            break

    if not u:
        return None
    if re.match(r"^www\.", u, re.IGNORECASE):
        u = "https://" + u
    if not re.match(r"^https?://", u, re.IGNORECASE):
        return None
    try:
        parsed = urlsplit(u)
    except Exception:
        return None
    host = (parsed.hostname or "").strip()
    if not host:
        return None
    if "." not in host and not _is_ip_literal(host):
        return None
    return u


def _slice_utf16(text: str, offset: int, length: int) -> str:
    """Slices a Python string using Telegram UTF-16 code unit offset and length."""
    if not text or offset < 0 or length <= 0:
        return ""
    try:
        raw = text.encode("utf-16-le")
        start = offset * 2
        end = (offset + length) * 2
        if start >= len(raw):
            return ""
        return raw[start:end].decode("utf-16-le", errors="ignore")
    except Exception:
        return ""


def _is_domain_tracker(host: str, key_lower: str) -> bool:
    if host.startswith("amazon.") or ".amazon." in host:
        if key_lower in AMAZON_TRACKING_EXACT:
            return True
    for domains, keys in DOMAIN_TRACKING_EXACT.items():
        if host in domains and key_lower in keys:
            return True
    return False


def _clean_tracking_url(url: str) -> Tuple[str, List[str]]:
    """Strips known tracking parameters from a URL. Returns (cleaned_url, removed_keys)."""
    try:
        parsed = urlsplit(url)
    except Exception:
        return url, []

    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]

    removed: List[str] = []
    kept_params: List[Tuple[str, str]] = []

    if parsed.query:
        for k, v in parse_qsl(parsed.query, keep_blank_values=True):
            kl = k.lower()
            is_tracker = (
                kl in TRACKING_EXACT
                or any(kl.startswith(p) for p in TRACKING_PREFIXES)
                or _is_domain_tracker(host, kl)
            )
            if is_tracker:
                removed.append(k)
            else:
                kept_params.append((k, v))

    new_query = urlencode(kept_params, doseq=True)
    new_frag = parsed.fragment
    if new_frag and any(new_frag.lower().startswith(p) for p in ("utm_", "fbclid", "yclid")):
        removed.append(f"#{new_frag.split('=', 1)[0]}")
        new_frag = ""

    cleaned = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, new_query, new_frag))
    return cleaned, removed


def _extract_meta_refresh_url(html_snippet: str) -> Optional[str]:
    """Extracts meta-refresh target URL regardless of attribute order."""
    for match in META_TAG_RE.finditer(html_snippet):
        tag = match.group(0)
        if not HTTP_EQUIV_REFRESH_RE.search(tag):
            continue
        cm = META_CONTENT_RE.search(tag)
        if not cm:
            continue
        content = next((g for g in cm.groups() if g is not None), "")
        um = META_URL_RE.search(content)
        if not um:
            continue
        target = next((g for g in um.groups() if g is not None), "")
        target = html.unescape(target).strip()
        if target:
            return target
    return None


def _decode_html_bytes(raw: bytes, content_type: str) -> str:
    """Decodes an HTML snippet respecting Content-Type or <meta charset>."""
    charset = None
    m_ct = CT_CHARSET_RE.search(content_type or "")
    if m_ct:
        charset = m_ct.group(1)
    else:
        head_ascii = raw[:2048].decode("ascii", errors="ignore")
        m_meta = META_CHARSET_RE.search(head_ascii)
        if m_meta:
            charset = m_meta.group(1)

    if charset:
        try:
            return raw.decode(charset, errors="replace")
        except LookupError:
            pass
    return raw.decode("utf-8", errors="replace")


# ─── QR Payload Parsers ─────────────────────────────────────


def _parse_wifi_qr(payload: str) -> Optional[Dict[str, str]]:
    """Parses Wi-Fi QR payload: WIFI:T:WPA;S:SSID;P:PASS;H:false;;"""
    if not payload or not payload.upper().startswith("WIFI:"):
        return None
    body = payload[5:]
    fields: Dict[str, str] = {}
    for tok in re.split(r"(?<!\\);", body):
        if ":" not in tok:
            continue
        k, v = tok.split(":", 1)
        k = k.strip().upper()
        v = v.replace(r"\;", ";").replace(r"\:", ":").replace(r"\\", "\\")
        if k in ("S", "T", "P", "H") and v:
            fields[k] = v
    return fields if "S" in fields else None


def _parse_vcard_qr(payload: str) -> Optional[Dict[str, Any]]:
    """Parses vCard QR payload (BEGIN:VCARD ... END:VCARD)."""
    if not payload or "BEGIN:VCARD" not in payload.upper():
        return None
    info: Dict[str, Any] = {"phones": [], "emails": []}
    for raw_line in payload.splitlines():
        line = raw_line.strip()
        if ":" not in line:
            continue
        key_part, val = line.split(":", 1)
        val = val.strip()
        if not val:
            continue
        key = key_part.split(";", 1)[0].strip().upper()
        if key == "FN":
            info["name"] = val
        elif key == "N" and "name" not in info:
            parts = [p for p in val.split(";") if p]
            if parts:
                info["name"] = " ".join(parts[:2])
        elif key == "TEL" and val not in info["phones"]:
            info["phones"].append(val)
        elif key == "EMAIL" and val not in info["emails"]:
            info["emails"].append(val)
        elif key == "ORG":
            info["org"] = val.replace(";", ", ")
        elif key == "URL" and "url" not in info:
            info["url"] = val
    if info.get("name") or info["phones"] or info["emails"]:
        return info
    return None


def _parse_geo_qr(payload: str) -> Optional[Tuple[str, str]]:
    """Parses geo:lat,lon QR payload."""
    m = re.match(r"^geo:(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)", (payload or "").strip(), re.IGNORECASE)
    if not m:
        return None
    return m.group(1), m.group(2)


def _parse_otpauth_qr(payload: str) -> Optional[Dict[str, str]]:
    """Parses otpauth://totp/... or otpauth://hotp/... 2FA QR payload."""
    if not payload or not payload.lower().startswith("otpauth://"):
        return None
    try:
        parsed = urlsplit(payload)
        otp_type = (parsed.netloc or "totp").upper()
        label = unquote(parsed.path.lstrip("/"))
        params = dict(parse_qsl(parsed.query))
        issuer = params.get("issuer", "")
        account = label
        if ":" in label:
            lbl_issuer, account = label.split(":", 1)
            if not issuer:
                issuer = lbl_issuer.strip()
            account = account.strip()
        secret = params.get("secret", "")
        if not secret:
            return None
        return {
            "type": otp_type,
            "issuer": issuer or "—",
            "account": account or "—",
            "secret": secret,
        }
    except Exception:
        return None


def _parse_mailto_qr(payload: str) -> Optional[Dict[str, str]]:
    if not payload or not payload.lower().startswith("mailto:"):
        return None
    try:
        parsed = urlsplit(payload)
        addr = unquote(parsed.path).strip()
        if not addr or "@" not in addr:
            return None
        params = {k.lower(): v for k, v in parse_qsl(parsed.query)}
        return {"email": addr, "subject": params.get("subject", "").strip()}
    except Exception:
        return None


def _parse_tel_qr(payload: str) -> Optional[str]:
    if not payload or not payload.lower().startswith("tel:"):
        return None
    num = unquote(payload[4:]).strip()
    return num if num else None

_UI = {
    "no_url": (
        "⚠️ <b>Ошибка ввода:</b> URL-адрес не указан.\n"
        "Передайте ссылку в аргументе команды или ответьте на сообщение со ссылкой.\n"
        "Справочное руководство: <code>{prefix}linkhelp</code>"
    ),
    "processing": "⏳ <b>Статус:</b> выполняется обработка запроса...",
    "scanning_qr": "📷 <b>Статус:</b> выполняется декодирование QR-кода...",
    "generating_qr": "📱 <b>Статус:</b> выполняется генерация изображения QR-кода...",
    "unshorting": "🔍 <b>Статус:</b> выполняется трассировка цепочки перенаправлений...",
    "loading_stats": "📊 <b>Статус:</b> загрузка статистики переходов...",
    "session_expired": "⌛ <b>Сессия завершена:</b> срок действия интерактивного состояния истёк. Выполните команду повторно.",
    "no_image": "⚠️ <b>Ошибка ввода:</b> ответьте на фотографию, изображение-файл или статичный стикер с QR-кодом.",
    "qr_animated_sticker": "⚠️ <b>Неподдерживаемый формат:</b> анимированные и видео-стикеры не поддерживаются. Используйте фото или статичный стикер.",
    "qr_not_found": "❌ <b>Ошибка декодирования:</b> на изображении не обнаружен читаемый QR-код.",
    "qr_offline_only": (
        "❌ <b>Модуль декодирования недоступен:</b> локальные библиотеки (OpenCV / pyzbar) не установлены, "
        "а использование удалённого API отключено в конфигурации."
    ),
    "qr_gen_offline_only": (
        "Локальная библиотека <code>qrcode</code> не установлена, "
        "а использование удалённого API отключено в конфигурации."
    ),
    "img_too_big": "❌ <b>Превышен лимит:</b> размер изображения превышает допустимый предел 10 МБ.",
    "download_failed": "❌ <b>Ошибка загрузки:</b> не удалось получить медиафайл с серверов Telegram.",
    "shorten_failed": "❌ <b>Ошибка сокращения ссылки</b>\n<code>{error}</code>",
    "provider_no_feature": "Провайдер {provider} не поддерживает пароль или лимит переходов (используйте spoo.me).",
    "history_empty": "🕘 <b>Журнал операций:</b> записи о сокращённых ссылках отсутствуют.",
    "history_not_found": "<i>Записи, соответствующие условиям поиска, не найдены.</i>",
    "record_not_found": "Запись не найдена в журнале.",
    "record_deleted": "Запись удалена из журнала.",
    "history_cleared": "Журнал очищен.",
    "url_not_found": "Целевой URL отсутствует в состоянии сессии.",
    "no_qr_data": "Отсутствуют данные для генерации QR-кода.",
    "qr_gen_err": "Ошибка генерации QR-кода (HTTP {status}).",
    "qr_gen_exc": "Ошибка генерации QR-кода: {error}",
    "qr_api_err": "Удалённый декодер QR вернул HTTP {status}.",
    "qr_scan_exc": "Ошибка декодирования QR-кода: {error}",
    "qr_payload_missing": "⚠️ <b>Ошибка ввода:</b> укажите текст или URL, либо ответьте на целевое сообщение.",
    "qr_payload_too_long": "❌ <b>Превышен лимит:</b> длина данных для QR-кода не должна превышать 1 500 символов.",
    "qr_send_failed": "❌ <b>Ошибка отправки:</b> не удалось передать изображение QR-кода: <code>{error}</code>",
    "qr_sent": "QR-код отправлен.",
    "stats_unavailable": "Статистика недоступна.",
    "stats_invalid_url": "Некорректный формат URL.",
    "stats_no_slug": "Не удалось извлечь идентификатор короткой ссылки.",
    "stats_unsupported": (
        "Статистика переходов поддерживается для ссылок <code>spoo.me</code>, <code>is.gd</code> и <code>v.gd</code>.\n"
        "Для анализа назначения ссылок других сервисов используйте <code>{prefix}unshort</code>."
    ),
    "stats_http_err": "Сервис {host} не вернул статистику (HTTP {status}).",
    "stats_bad_resp": "Некорректная структура ответа от {host}.",
    "stats_req_err": "Сбой запроса к {host}: {error}",
    "stats_not_logged": "Для данной ссылки на {host} сбор статистики не был активирован при создании.",
    "stats_parse_err": "Не удалось извлечь статистику с {host} (возможно, ссылка не существует).",
    "err_unknown_provider": "Неподдерживаемый провайдер: {provider}",
    "err_timeout": "{provider}: превышено время ожидания ответа",
    "err_all_failed": "Все доступные сервисы сокращения не ответили.",
    "ssrf_invalid_url": "Некорректный синтаксис URL.",
    "ssrf_bad_scheme": "Недопустимая схема URI: {scheme}",
    "ssrf_no_host": "Отсутствует имя хоста.",
    "ssrf_bad_port": "Некорректный номер порта.",
    "ssrf_dns_fail": "Сбой DNS-разрешения для {host}.",
    "ssrf_dns_empty": "DNS-записи для {host} не найдены.",
    "ssrf_bad_ip": "Некорректный IP-адрес: {ip}",
    "ssrf_blocked": "Доступ к непубличному адресу {ip} ({host}) заблокирован политикой защиты от SSRF.",
    "trace_loop": "Обнаружено циклическое перенаправление.",
    "trace_timeout": "Превышено время ожидания ответа удалённого узла.",
    "trace_conn_err": "Ошибка соединения: {error}",
    "trace_max_hops": "Достигнут максимальный лимит перенаправлений ({max_hops}).",
    "warn_http": "🔓 Незашифрованный протокол передачи (HTTP вместо HTTPS).",
    "warn_userinfo": "⚠️ URL содержит встроенные учётные данные (@) — возможна маскировка домена.",
    "warn_punycode_dec": "⚠️ Интернационализированный домен (Punycode): <code>{decoded}</code> — проверьте на подмену символов.",
    "warn_punycode": "⚠️ Интернационализированный домен (Punycode) — проверьте на гомографы.",
    "warn_non_ascii": "⚠️ Не-ASCII символы в имени хоста — проверьте на гомографы.",
    "warn_raw_ip": "⚠️ Используется прямой IP-адрес вместо доменного имени.",
    "card_short_title": "✂️ <b>ССЫЛКА СОКРАЩЕНА</b> · {provider}",
    "lbl_short_url": "Короткий URL",
    "lbl_orig_url": "Исходный URL",
    "lbl_saved_chars": "Сокращение длины",
    "unit_chars": "симв.",
    "lbl_trackers_removed": "Удалено трекеров ({count})",
    "lbl_protection": "Контроль доступа",
    "val_password_set": "Защищено паролем (spoo.me)",
    "lbl_max_clicks": "Лимит переходов",
    "batch_short_title": "✂️ <b>ПАКЕТНОЕ СОКРАЩЕНИЕ ССЫЛОК</b> ({count})",
    "card_unshort_title": "🔍 <b>ОТЧЁТ АНАЛИЗА ССЫЛКИ</b> · Перенаправлений: <code>{hops}</code>",
    "lbl_final_url": "Конечный URL",
    "lbl_domain": "Конечный узел",
    "lbl_http_status": "HTTP-статус",
    "lbl_page_title": "Заголовок документа",
    "hdr_spoof_alert": "🚨 <b>ОБНАРУЖЕНА ПОДМЕНА ГИПЕРССЫЛКИ:</b>",
    "lbl_visible": "Отображается",
    "lbl_actual": "Фактически",
    "hdr_sec_warnings": "⚠️ <b>Предупреждения безопасности:</b>",
    "lbl_trackers_found": "Обнаружено параметров отслеживания",
    "lbl_note": "Примечание",
    "hdr_redirect_chain": "↪️ Цепочка перенаправлений:",
    "batch_clean_title": "🧹 <b>ПАКЕТНАЯ ОЧИСТКА ССЫЛОК</b> ({count})",
    "batch_clean_removed": "удалено: {count}",
    "batch_clean_none": "без трекеров",
    "clean_done_title": "🧹 <b>ССЫЛКА ОЧИЩЕНА</b>",
    "lbl_clean_url": "Очищенный URL",
    "lbl_removed_params": "Удалённые параметры ({count})",
    "clean_none_title": "✅ <b>ПАРАМЕТРЫ ОТСЛЕЖИВАНИЯ НЕ ОБНАРУЖЕНЫ</b>",
    "clean_view_title": "🧹 <b>ОЧИЩЕННЫЙ URL</b>",
    "qr_caption": "📱 <b>QR-КОД</b>",
    "qr_decoded_title": "📷 <b>QR-КОД ДЕКОДИРОВАН</b> (<i>{engine}</i>)",
    "qr_engine_local": "локально",
    "qr_engine_cloud": "удалённый API",
    "lbl_url": "URL",
    "hdr_sec_check": "⚠️ <b>Анализ безопасности:</b>",
    "qr_trackers_note": "🧹 <i>Обнаружено параметров отслеживания: {count}</i>",
    "qr_more_codes": "<i>Дополнительных QR-кодов на изображении: {count}</i>",
    "qr_wifi_title": "📶 <b>КОНФИГУРАЦИЯ WI-FI (QR)</b> (<i>{engine}</i>)",
    "lbl_ssid": "Сеть (SSID)",
    "lbl_auth": "Шифрование",
    "lbl_password": "Пароль",
    "lbl_hidden_net": "Скрытая сеть",
    "val_yes": "Да",
    "qr_vcard_title": "👤 <b>КОНТАКТ (vCard)</b> (<i>{engine}</i>)",
    "lbl_contact_name": "Имя",
    "lbl_phone": "Телефон",
    "lbl_email": "Email",
    "lbl_org": "Организация",
    "qr_geo_title": "📍 <b>ГЕОКООРДИНАТЫ</b> (<i>{engine}</i>)",
    "lbl_coords": "Координаты",
    "btn_open_map": "🗺 Открыть карту",
    "qr_otp_title": "🔐 <b>ТОКЕН 2FA / OTP</b> (<i>{engine}</i>)",
    "lbl_otp_type": "Тип",
    "lbl_otp_issuer": "Сервис",
    "lbl_otp_account": "Аккаунт",
    "lbl_otp_secret": "Секрет",
    "qr_mailto_title": "✉️ <b>АДРЕС EMAIL (QR)</b> (<i>{engine}</i>)",
    "lbl_subject": "Тема",
    "qr_tel_title": "📞 <b>НОМЕР ТЕЛЕФОНА (QR)</b> (<i>{engine}</i>)",
    "stats_title": "📊 <b>АНАЛИТИКА ПЕРЕХОДОВ</b> ({host})",
    "lbl_destination": "Назначение",
    "lbl_total_clicks": "Всего переходов",
    "lbl_unique_clicks": "уникальных: <code>{count}</code>",
    "lbl_created": "Дата создания",
    "lbl_last_click": "Последний переход",
    "lbl_countries": "География",
    "lbl_open_charts": "Открыть полную статистику на {host}",
    "hist_title": "🕘 <b>ЖУРНАЛ ОПЕРАЦИЙ LINKTOOLS</b>",
    "hist_page": "стр. {page}/{total}",
    "hist_entry_title": "🔗 <b>ЗАПИСЬ ЖУРНАЛА</b> ({provider})",
    "hist_clear_confirm": "⚠️ <b>Подтверждение операции</b>\nБезвозвратно очистить все записи журнала LinkTools?",
    "btn_open": "🌐 Открыть",
    "btn_qr": "📱 QR-код",
    "btn_unshort": "🔍 Анализ",
    "btn_shorten": "✂️ Сократить",
    "btn_stats": "📊 Статистика",
    "btn_clean": "🧹 Очищенный URL",
    "btn_clean_short": "🧹 Без трекеров",
    "btn_close": "✖️ Закрыть",
    "btn_back": "⬅️ Назад",
    "btn_delete": "🗑 Удалить",
    "btn_clear_all": "🧹 Очистить журнал",
    "btn_confirm_yes": "✅ Подтвердить",
    "btn_confirm_no": "❌ Отмена",
    "cb_reshortening": "⏳ <b>Статус:</b> выполняется сокращение через {provider}...",
    "cb_shortening": "⏳ <b>Статус:</b> выполняется сокращение URL...",
    "cb_error": "Ошибка: {error}",
    "help_engine_local": "✅ локально",
    "help_engine_cloud": "🌐 удалённый API",
    "help_text": (
        "🔗 <b>LINKTOOLS v3 · СПРАВОЧНОЕ РУКОВОДСТВО</b>\n\n"
        "Программный модуль для сокращения URL, трассировки перенаправлений, удаления параметров "
        "отслеживания, а также генерации и декодирования QR-кодов.\n\n"
        "<blockquote expandable>"
        "▪ <b>{prefix}short</b> [флаги] &lt;url&gt; — сокращение одной или до 8 ссылок (поддержка ответа и скрытых гиперссылок)\n"
        "   Параметры: <code>-s isgd|vgd|spoome|dagd|tinyurl|cleanuri</code>, "
        "<code>-a алиас</code>, <code>-p пароль</code>, <code>-m лимит</code>, <code>-c</code>/<code>--raw</code>\n"
        "▪ <b>{prefix}unshort</b> &lt;url&gt; — трассировка HTTP/Meta/JS редиректов, определение узла/IP и проверка рисков\n"
        "▪ <b>{prefix}cleanlink</b> &lt;url&gt; — удаление параметров отслеживания (UTM, fbclid, yclid, доменные трекеры)\n"
        "▪ <b>{prefix}qr</b> [-inv] &lt;текст|url&gt; — генерация PNG QR-кода (движок: {gen_engine}; <code>-inv</code> — тёмная тема)\n"
        "▪ <b>{prefix}qrscan</b> (ответ на фото/статичный стикер) — декодирование QR (URL, Wi-Fi, vCard, 2FA, Geo; движок: {scan_engine})\n"
        "▪ <b>{prefix}shortstats</b> &lt;url&gt; — получение статистики переходов (spoo.me, is.gd, v.gd)\n"
        "▪ <b>{prefix}linkhistory</b> [поиск] — просмотр, фильтрация и управление журналом операций\n"
        "▪ <b>{prefix}config LinkTools</b> — настройка провайдера, политики SSRF и очистки трекеров"
        "</blockquote>"
    ),
}

# Ведущие обычные эмодзи в ключевых сообщениях заменяем премиум-версиями.
for _key, _old, _new in (
    ("processing", "⏳", EMOJI["clock"]),
    ("unshorting", "🔍", EMOJI["search"]),
    ("loading_stats", "📊", EMOJI["search"]),
    ("session_expired", "⌛", EMOJI["wait"]),
    ("no_url", "⚠️", EMOJI["warning"]),
    ("no_image", "⚠️", EMOJI["warning"]),
    ("qr_not_found", "❌", EMOJI["error"]),
    ("clean_none_title", "✅", EMOJI["check"]),
    ("cb_reshortening", "⏳", EMOJI["clock"]),
    ("cb_shortening", "⏳", EMOJI["clock"]),
):
    if _key in _UI:
        _UI[_key] = _UI[_key].replace(_old, _new, 1)
# В MCUB нет команды config из оригинала — настройки живут в конфиге модуля.
_UI["help_text"] = _UI["help_text"].replace(
    "<b>{prefix}config LinkTools</b> — настройка провайдера, политики SSRF и очистки трекеров",
    "<b>Настройки модуля</b> — провайдер по умолчанию, политика SSRF и очистка трекеров задаются в конфиге LinkTools",
)
del _key, _old, _new


class _RichCall:
    """Адаптер callback rich-формы под интерфейс оригинала.

    Оригинальные колбэки зовут call.edit(text=..., reply_markup=rows)
    и call.answer(text, show_alert=...); здесь это превращается в
    edit_rich с кнопками Button.rich.inline.
    """

    def __init__(self, module: "LinkTools", call: Any) -> None:
        self._module = module
        self._call = call._call if isinstance(call, _RichCall) else call

    async def edit(self, text: str = "", reply_markup: Any = None, **_kw: Any) -> None:
        await self._module._call_edit(self._call, text, reply_markup)

    async def answer(self, text: str = "", show_alert: bool = False,
                     alert: Optional[bool] = None) -> None:
        flag = show_alert if alert is None else alert
        try:
            await self._call.answer(text, alert=flag)
        except TypeError:
            await self._call.answer(text, show_alert=flag)

    async def delete(self) -> None:
        await self._call.delete()


class LinkTools(ModuleBase):
    name = "LinkTools"
    version = "3.0.2"
    author = "@Scp079Modules && ported to mcub by @rootslop"
    description = {
        "ru": "Сокращение URL, трассировка редиректов, чистка трекеров, QR-коды",
        "en": "URL shortening, redirect tracing, tracker stripping, QR codes",
    }

    # Значения строковые (как принято в MCUB-портах), диапазоны оригинала
    # соблюдаются клампом при чтении.
    config = ModuleConfig(
        ConfigValue(
            "default_provider", "isgd",
            description="Сервис сокращения ссылок по умолчанию (isgd, vgd, spoome, dagd, tinyurl, cleanuri)",
            validator=String(),
        ),
        ConfigValue(
            "auto_clean_trackers", "true",
            description="Автоматически удалять параметры отслеживания (UTM и др.) перед сокращением ссылки (true/false)",
            validator=String(),
        ),
        ConfigValue(
            "max_redirects", "10",
            description="Максимальное количество перенаправлений (HTTP/meta/JS) при анализе ссылки (1-15)",
            validator=String(),
        ),
        ConfigValue(
            "allow_private_targets", "false",
            description="Разрешить проверку перенаправлений на приватные, локальные и CGNAT IP-адреса (отключено для защиты от SSRF) (true/false)",
            validator=String(),
        ),
        ConfigValue(
            "allow_online_qr_fallback", "true",
            description="Использовать удалённый API (qrserver.com) при отсутствии локальных библиотек QR (qrcode/cv2/pyzbar) (true/false)",
            validator=String(),
        ),
        ConfigValue(
            "timeout", "12",
            description="Таймаут сетевых запросов в секундах (5-30)",
            validator=String(),
        ),
        ConfigValue(
            "save_history", "true",
            description="Сохранять сокращённые ссылки в локальном журнале модуля (true/false)",
            validator=String(),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_short": "[флаги] <url> — сократить одну или несколько ссылок (-s, -a, -p, -m, -c/--raw)",
            "cmd_shorten": "[флаги] <url> — сократить ссылки (алиас short)",
            "cmd_unshort": "<url> — трассировка цепочки перенаправлений и проверка безопасности ссылки",
            "cmd_expand": "<url> — трассировка редиректов (алиас unshort)",
            "cmd_cleanlink": "<url> — удалить параметры отслеживания (UTM, fbclid, yclid и др.)",
            "cmd_linkclean": "<url> — удалить трекеры (алиас cleanlink)",
            "cmd_qr": "[-inv] <текст|url> — сгенерировать PNG QR-код (-inv для тёмной темы)",
            "cmd_makeqr": "[-inv] <текст|url> — сгенерировать QR-код (алиас qr)",
            "cmd_qrscan": "(ответ на фото/статичный стикер/файл) — декодировать QR-код и проанализировать содержимое",
            "cmd_readqr": "(ответ на фото/стикер) — декодировать QR-код (алиас qrscan)",
            "cmd_shortstats": "<короткий url> — получить статистику переходов (spoo.me, is.gd, v.gd)",
            "cmd_linkstats": "<короткий url> — статистика переходов (алиас shortstats)",
            "cmd_linkhistory": "[поиск] — открыть журнал сокращённых ссылок",
            "cmd_shorthistory": "[поиск] — журнал ссылок (алиас linkhistory)",
            "cmd_linkhelp": "Вывести справочное руководство по командам и параметрам LinkTools",
        },
        "en": {
            "cmd_short": "[flags] <url(s)> — shorten one or multiple URLs (-s, -a, -p, -m, -c/--raw)",
            "cmd_shorten": "[flags] <url(s)> — shorten URLs (alias of short)",
            "cmd_unshort": "<url> — trace redirect chain and inspect destination security indicators",
            "cmd_expand": "<url> — trace redirects (alias of unshort)",
            "cmd_cleanlink": "<url(s)> — strip tracking parameters (UTM, fbclid, yclid, etc.)",
            "cmd_linkclean": "<url(s)> — strip trackers (alias of cleanlink)",
            "cmd_qr": "[-inv] <text|url> — generate a PNG QR code image",
            "cmd_makeqr": "[-inv] <text|url> — generate a QR code (alias of qr)",
            "cmd_qrscan": "(reply to image/static sticker) — decode QR code and inspect extracted content",
            "cmd_readqr": "(reply to image/sticker) — decode QR code (alias of qrscan)",
            "cmd_shortstats": "<short url> — retrieve click statistics (spoo.me, is.gd, v.gd)",
            "cmd_linkstats": "<short url> — click statistics (alias of shortstats)",
            "cmd_linkhistory": "[query] — inspect, search, and manage shortened URL journal",
            "cmd_shorthistory": "[query] — URL journal (alias of linkhistory)",
            "cmd_linkhelp": "Display LinkTools reference documentation",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._session: Optional[aiohttp.ClientSession] = None
        self._session_lock = asyncio.Lock()
        self._cache: "OrderedDict[str, Tuple[float, Any]]" = OrderedDict()
        self._states: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._history: List[Dict[str, Any]] = []
        self._me_id: Optional[int] = None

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
        raw = getattr(event, "raw_text", None)
        if not raw:
            raw = getattr(self._msg(event), "raw_text", "") or ""
        parts = str(raw).split(maxsplit=1)
        return parts[1] if len(parts) > 1 else ""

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
                logger.debug("LinkTools answer failed: %s", e)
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

    def _cfg_bool(self, key: str, default: bool = False) -> bool:
        value = self._cfg(key, "true" if default else "false")
        return value.strip().lower() in ("true", "1", "yes", "on", "да")

    def _cfg_provider(self) -> str:
        value = self._cfg("default_provider", "isgd").strip().lower().replace(".", "")
        return value if value in PROVIDERS else "isgd"

    # ---------- history state ----------
    async def _load_state(self) -> None:
        try:
            raw = await self.db.db_get(self.name, "state")
            data = json.loads(raw) if isinstance(raw, str) and raw.strip() else {}
        except Exception:
            data = {}
        if isinstance(data, dict):
            saved = data.get("history") or []
            if isinstance(saved, list):
                self._history = [h for h in saved[:HISTORY_MAX_SIZE] if isinstance(h, dict)]

    async def _save_state(self) -> None:
        try:
            await self.db.db_set(self.name, "state", json.dumps(
                {"history": self._history}, ensure_ascii=False))
        except Exception:
            logger.warning("LinkTools state save failed")

    def _save_history(self) -> None:
        """Синхронная обёртка: оригинал звал self.set из sync-кода."""
        try:
            asyncio.get_running_loop().create_task(self._save_state())
        except RuntimeError:
            pass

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
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None
        self._cache.clear()
        self._states.clear()
        await super().on_unload()

    # ---------- rich forms (карточки с кнопками) ----------
    @staticmethod
    def _button_style(label, callback, style=None) -> str:
        """Style rich-кнопки MCUB: primary/success/danger/link."""
        if style in ("primary", "success", "danger", "link"):
            return style
        text = str(label or "").lower()
        cb = getattr(callback, "__name__", "").lower()
        if "noop" in cb:
            return "link"
        if any(w in text or w in cb for w in (
                "удалить", "закрыть", "сброс", "заново", "остановить",
                "очистить", "блокир", "отмена", "delete", "close",
                "reset", "restart", "stop", "clear", "block", "ban",
                "cancel", "remove")) or any(
                m in text for m in ("🗑", "✖", "🚫")):
            return "danger"
        if "✅" in text or any(w in text or w in cb for w in (
                "играть", "продолжить", "подтверд", "сохранить",
                "применить", "включить", "play", "continue", "confirm",
                "save", "apply", "enable")):
            return "success"
        if "❌" in text and any(w in cb for w in ("toggle", "set_name")):
            return "link"
        if "move" not in cb and (
                any(w in text or w in cb for w in (
                    "назад", "вернуться", "back", "return", "prev",
                    "next", "page")) or any(
                    m in text for m in ("◀", "🔙", "«", "↩"))
                or re.fullmatch(r"[\d\s/]+", text.strip())):
            return "link"
        return "primary"

    def _rich_button(self, label: str, callback, args: tuple = (),
                     style: str | None = None) -> str:
        kwargs = {"args": tuple(args or ()), "ttl": 3600,
                  "html_tag": True,
                  "style": self._button_style(label, callback, style)}
        if getattr(self, "_me_id", None):
            kwargs["allow_user"] = self._me_id
        try:
            return self.Button.rich.inline(label, callback, **kwargs)
        except Exception:
            kwargs.pop("style", None)
            try:
                return self.Button.rich.inline(label, callback, **kwargs)
            except Exception:
                return f"<tg-badge>{html.escape(str(label))}</tg-badge>"

    def _markup_html(self, rows: Any) -> str:
        """Строки кнопок оригинала (dict) -> rich-HTML."""
        if not rows:
            return ""
        parts = []
        for row in rows:
            cells = []
            for btn in row or []:
                if not isinstance(btn, dict):
                    continue
                label = str(btn.get("text") or "")
                if btn.get("url"):
                    cells.append(
                        f'<tg-button type="url" style="primary" '
                        f'url="{html.escape(str(btn["url"]), quote=True)}">'
                        f"{html.escape(label)}</tg-button>")
                elif btn.get("action") == "close":
                    cells.append(self._rich_button(label, self._cb_close))
                elif btn.get("callback") is not None:
                    cells.append(self._rich_button(
                        label, btn["callback"], tuple(btn.get("args") or ()),
                        style=btn.get("style")))
            if cells:
                parts.append(f"<p>{' '.join(cells)}</p>")
        return "".join(parts)

    def _rich_html(self, text: str, rows: Any = None) -> str:
        body = str(text or "")
        # В rich-форме href-эмодзи не рендерится, нужна tg-emoji форма.
        body = _HREF_EMOJI_RE.sub(
            lambda m: (f'<a href="tg://emoji?id={m.group(1)}">'
                       f'<tg-emoji emoji-id="{m.group(1)}">{m.group(2)}</tg-emoji></a>'),
            body)
        body = body.replace("\n", "<br/>")
        return f"<p>{body}</p>{self._markup_html(rows)}"

    async def _call_edit(self, call, text: str, rows: Any = None) -> None:
        rich = self._rich_html(text, rows)
        try:
            edit_rich = getattr(call, "edit_rich", None)
            if edit_rich is not None:
                await edit_rich(html=rich)
                return
            from core.lib.types.inline_message import InlineMessage
            await InlineMessage.from_event(call, kernel=self.kernel).edit_rich(html=rich)
        except Exception as e:
            if "MessageNotModified" not in type(e).__name__:
                logger.warning("LinkTools rich edit failed: %s", e)

    async def _cb_close(self, call) -> None:
        try:
            await call.answer("")
        except Exception:
            pass
        await self._delete(call)

    async def _send_form(self, target_msg: Any, text: str,
                         reply_markup: List[List[dict]]):
        msg = target_msg[0] if isinstance(target_msg, list) else target_msg
        chat_id = _chat_id(msg)
        try:
            rich_form = getattr(self.subinline, "rich_form", None)
            if rich_form is not None and chat_id is not None:
                success, _sent = await rich_form(
                    chat_id, self._rich_html(text, reply_markup), ttl=3600)
                if success:
                    await self._delete(msg)
                    inner = self._msg(msg)
                    if inner is not msg:
                        await self._delete(inner)
                    return
        except Exception as exc:
            logger.debug("LinkTools rich form failed, text fallback: %s", exc)
        # Fallback: карточка обычным текстом, без кнопок.
        await self._answer(msg, text)

    @staticmethod
    async def _safe_cb_answer(call: Any, text: str = "", *, show_alert: bool = False):
        try:
            await call.answer(text, show_alert=show_alert)
        except Exception as exc:
            logger.debug("Callback answer skipped: %s", exc)

    async def _get_session(self) -> aiohttp.ClientSession:
        async with self._session_lock:
            if self._session is None or self._session.closed:
                connector = aiohttp.TCPConnector(limit=24, ttl_dns_cache=300)
                self._session = aiohttp.ClientSession(
                    connector=connector,
                    headers={"User-Agent": API_USER_AGENT},
                )
        return self._session

    @staticmethod
    async def _read_json_safe(resp: aiohttp.ClientResponse) -> Optional[Any]:
        try:
            return await resp.json(content_type=None)
        except Exception:
            return None


    def _cache_get(self, key: str) -> Any:
        item = self._cache.get(key)
        if not item:
            return None
        ts, val = item
        if time.time() - ts > CACHE_TTL:
            self._cache.pop(key, None)
            return None
        self._cache.move_to_end(key)
        return val

    def _cache_set(self, key: str, val: Any):
        self._cache[key] = (time.time(), val)
        self._cache.move_to_end(key)
        while len(self._cache) > CACHE_MAX_SIZE:
            self._cache.popitem(last=False)

    def _state_put(self, data: Dict[str, Any]) -> str:
        skey = hashlib.md5(f"{time.time_ns()}:{len(self._states)}".encode()).hexdigest()[:14]
        self._states[skey] = data
        self._states.move_to_end(skey)
        while len(self._states) > STATE_MAX_SIZE:
            self._states.popitem(last=False)
        return skey

    def _state_get(self, skey: str) -> Optional[Dict[str, Any]]:
        st = self._states.get(skey)
        if st is not None:
            self._states.move_to_end(skey)
        return st

    def _history_add(self, short_url: str, orig_url: str, provider: str):
        if not self._cfg_bool("save_history", True):
            return
        entry = {
            "id": hashlib.md5(f"{short_url}:{orig_url}".encode()).hexdigest()[:10],
            "short": short_url,
            "orig": orig_url,
            "provider": provider,
            "ts": time.strftime("%Y-%m-%d %H:%M", time.localtime()),
        }
        self._history = [h for h in self._history if h.get("short") != short_url]
        self._history.insert(0, entry)
        del self._history[HISTORY_MAX_SIZE:]
        self._save_history()

    @staticmethod
    def _supports_stats(url: str) -> bool:
        try:
            host = (urlsplit(url).hostname or "").lower()
            if host.startswith("www."):
                host = host[4:]
            return host in ("spoo.me", "is.gd", "v.gd")
        except Exception:
            return False

    # ─── URL Extraction, Spoof Detection & Security Analysis ─

    def _analyze_url_security(self, url: str) -> List[str]:
        warnings: List[str] = []
        try:
            parsed = urlsplit(url)
        except Exception:
            return warnings

        host = (parsed.hostname or "").lower()
        if parsed.scheme.lower() == "http":
            warnings.append(_UI["warn_http"])
        if parsed.username or parsed.password:
            warnings.append(_UI["warn_userinfo"])
        if "xn--" in host:
            try:
                decoded = host.encode("ascii").decode("idna")
                warnings.append(
                    _UI["warn_punycode_dec"].format(decoded=_esc(decoded))
                )
            except Exception:
                warnings.append(_UI["warn_punycode"])
        elif any(ord(ch) > 127 for ch in host):
            warnings.append(_UI["warn_non_ascii"])
        if _is_ip_literal(host):
            warnings.append(_UI["warn_raw_ip"])
        return warnings

    def _extract_urls_from_text(
        self,
        plain_text: str,
        *,
        entity_source_text: Optional[str] = None,
        entities=None,
    ) -> Tuple[List[str], List[Tuple[str, str]]]:
        """Extracts URLs from hidden hyperlink entities (UTF-16 accurate) and plain text."""
        urls: List[str] = []
        spoofs: List[Tuple[str, str]] = []
        seen = set()

        def _add(u: str):
            norm = _normalize_input_url(u)
            if norm and norm not in seen and len(urls) < MAX_BATCH_URLS:
                seen.add(norm)
                urls.append(norm)

        src_for_entities = entity_source_text if entity_source_text is not None else (plain_text or "")
        if entities:
            for ent in entities:
                ent_url = getattr(ent, "url", None)
                if not ent_url:
                    continue
                _add(ent_url)
                off = getattr(ent, "offset", None)
                length = getattr(ent, "length", None)
                if isinstance(off, int) and isinstance(length, int) and src_for_entities:
                    visible = _slice_utf16(src_for_entities, off, length).strip()
                    vis_url = _normalize_input_url(visible)
                    real_url = _normalize_input_url(ent_url)
                    if vis_url and real_url:
                        h_vis = (urlsplit(vis_url).hostname or "").lower()
                        h_real = (urlsplit(real_url).hostname or "").lower()
                        if h_vis and h_real and h_vis != h_real:
                            spoofs.append((vis_url, real_url))

        for match in URL_RE.finditer(plain_text or ""):
            _add(match.group(0))

        return urls, spoofs

    async def _collect_input_urls(
        self, m: Any, clean_args: str
    ) -> Tuple[List[str], List[Tuple[str, str]]]:
        urls, spoofs = self._extract_urls_from_text(
            clean_args,
            entity_source_text=m.raw_text or "",
            entities=getattr(m, "entities", None),
        )
        if urls:
            return urls, spoofs

        reply = await m.get_reply_message()
        if reply:
            raw_reply = reply.raw_text or ""
            return self._extract_urls_from_text(
                raw_reply,
                entity_source_text=raw_reply,
                entities=getattr(reply, "entities", None),
            )
        return [], []

    # ─── SSRF Validation (IPv4 + IPv6 + Mapped + Multicast) ─

    @staticmethod
    def _is_public_ip(ip_obj: ipaddress._BaseAddress) -> bool:
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
            ip_obj = ip_obj.ipv4_mapped
        return bool(ip_obj.is_global) and not bool(ip_obj.is_multicast)

    async def _validate_host_ssrf(self, url: str) -> Tuple[Optional[str], Optional[str]]:
        try:
            parsed = urlsplit(url)
        except Exception:
            return None, _UI["ssrf_invalid_url"]

        if parsed.scheme.lower() not in ("http", "https"):
            return None, _UI["ssrf_bad_scheme"].format(scheme=parsed.scheme)

        host = (parsed.hostname or "").strip().strip("[]")
        if not host:
            return None, _UI["ssrf_no_host"]

        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        if not (1 <= port <= 65535):
            return None, _UI["ssrf_bad_port"]

        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except Exception:
            return None, _UI["ssrf_dns_fail"].format(host=host)

        if not infos:
            return None, _UI["ssrf_dns_empty"].format(host=host)

        first_ip = None
        allow_priv = bool(self._cfg_bool("allow_private_targets", False))
        for info in infos:
            ip_str = info[4][0]
            if first_ip is None:
                first_ip = ip_str
            try:
                ip_obj = ipaddress.ip_address(ip_str)
            except ValueError:
                return None, _UI["ssrf_bad_ip"].format(ip=ip_str)
            if not allow_priv and not self._is_public_ip(ip_obj):
                return None, _UI["ssrf_blocked"].format(ip=ip_str, host=host)

        return first_ip, None

    # ─── URL Shortening Providers ───────────────────────────

    async def _shorten_via_provider(
        self,
        url: str,
        provider: str,
        *,
        alias: Optional[str] = None,
        password: Optional[str] = None,
        max_clicks: Optional[int] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        session = await self._get_session()
        timeout = aiohttp.ClientTimeout(total=self._cfg_int("timeout", 12, 5, 30))

        try:
            if provider in ("isgd", "vgd"):
                domain = "is.gd" if provider == "isgd" else "v.gd"
                params = {"format": "json", "url": url, "logstats": "1"}
                if alias:
                    params["shorturl"] = alias
                async with session.get(
                    f"https://{domain}/create.php", params=params, timeout=timeout
                ) as resp:
                    data = await self._read_json_safe(resp)
                    if isinstance(data, dict) and data.get("shorturl"):
                        return str(data["shorturl"]).strip(), None
                    err = (data.get("errormessage") if isinstance(data, dict) else None) or f"HTTP {resp.status}"
                    return None, f"{domain}: {err}"

            if provider == "spoome":
                form: Dict[str, str] = {"url": url}
                if alias:
                    form["alias"] = alias
                if password:
                    form["password"] = password
                if max_clicks is not None:
                    form["max-clicks"] = str(max_clicks)
                async with session.post(
                    "https://spoo.me/",
                    data=form,
                    headers={"Accept": "application/json"},
                    timeout=timeout,
                ) as resp:
                    data = await self._read_json_safe(resp)
                    if resp.status == 200 and isinstance(data, dict) and data.get("short_url"):
                        return str(data["short_url"]).strip(), None
                    err = None
                    if isinstance(data, dict):
                        err = (
                            data.get("AliasError")
                            or data.get("UrlError")
                            or data.get("PasswordError")
                            or data.get("MaxClicksError")
                            or data.get("message")
                        )
                    return None, f"spoo.me: {err or f'HTTP {resp.status}'}"

            if provider == "dagd":
                params = {"url": url}
                if alias:
                    params["shorturl"] = alias
                async with session.get(
                    "https://da.gd/s", params=params, timeout=timeout
                ) as resp:
                    txt = (await resp.text()).strip()
                    if resp.status == 200 and txt.startswith(("http://", "https://")):
                        return txt, None
                    return None, f"da.gd: {txt[:120] or f'HTTP {resp.status}'}"

            if provider == "tinyurl":
                async with session.get(
                    "https://tinyurl.com/api-create.php",
                    params={"url": url},
                    timeout=timeout,
                ) as resp:
                    txt = (await resp.text()).strip()
                    if resp.status == 200 and txt.startswith(("http://", "https://")):
                        return txt, None
                    return None, f"TinyURL: {txt[:120] or f'HTTP {resp.status}'}"

            if provider == "cleanuri":
                async with session.post(
                    "https://cleanuri.com/api/v1/shorten",
                    data={"url": url},
                    timeout=timeout,
                ) as resp:
                    data = await self._read_json_safe(resp)
                    if resp.status == 200 and isinstance(data, dict) and data.get("result_url"):
                        return str(data["result_url"]).strip(), None
                    err = data.get("error") if isinstance(data, dict) else None
                    return None, f"CleanURI: {err or f'HTTP {resp.status}'}"

            return None, _UI["err_unknown_provider"].format(provider=provider)
        except asyncio.TimeoutError:
            return None, _UI["err_timeout"].format(provider=provider)
        except Exception as exc:
            return None, f"{provider}: {str(exc)[:120]}"

    async def _shorten_smart(
        self,
        url: str,
        *,
        provider: Optional[str] = None,
        alias: Optional[str] = None,
        password: Optional[str] = None,
        max_clicks: Optional[int] = None,
        allow_fallback: bool = True,
    ) -> Tuple[Optional[str], str, Optional[str]]:
        if password or max_clicks is not None:
            if provider and not (
                PROVIDERS.get(provider, {}).get("password")
                and PROVIDERS.get(provider, {}).get("max_clicks")
            ):
                return (
                    None,
                    provider,
                    _UI["provider_no_feature"].format(
                        provider=PROVIDERS.get(provider, {}).get("name", provider)
                    ),
                )
            provider = "spoome"
            allow_fallback = False

        chosen = (provider or self._cfg_provider() or "isgd").lower()
        if chosen not in PROVIDERS:
            chosen = "isgd"

        is_custom = bool(alias or password or max_clicks is not None)
        cache_key = f"short:{chosen}:{url}"
        if not is_custom:
            cached = self._cache_get(cache_key)
            if cached:
                return cached, chosen, None

        candidates = [chosen]
        if allow_fallback and not is_custom:
            for p in FALLBACK_ORDER:
                if p not in candidates:
                    candidates.append(p)

        errors: List[str] = []
        for prov in candidates:
            short_url, err = await self._shorten_via_provider(
                url,
                prov,
                alias=alias,
                password=password,
                max_clicks=max_clicks,
            )
            if short_url:
                if not is_custom:
                    self._cache_set(f"short:{prov}:{url}", short_url)
                return short_url, prov, None
            if err:
                errors.append(err)

        return None, chosen, " | ".join(errors[:3]) or _UI["err_all_failed"]

    # ─── Redirect Chain Tracer (HTTP + Meta + JS) ───────────

    async def _trace_redirects(self, start_url: str) -> TraceResult:
        max_hops = int(self._cfg_int("max_redirects", 10, 1, 15) or 10)
        session = await self._get_session()
        timeout = aiohttp.ClientTimeout(total=self._cfg_int("timeout", 12, 5, 30))
        headers = {
            "User-Agent": BROWSER_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,ru;q=0.8",
        }

        chain: List[RedirectHop] = []
        current_url = start_url
        final_ip: Optional[str] = None
        final_status: Optional[int] = None
        page_title: Optional[str] = None
        content_type = ""
        error_note: Optional[str] = None
        visited = set()

        for _hop in range(max_hops + 1):
            if current_url in visited:
                error_note = _UI["trace_loop"]
                break
            visited.add(current_url)

            ip_str, ssrf_err = await self._validate_host_ssrf(current_url)
            if ssrf_err:
                error_note = ssrf_err
                chain.append(RedirectHop(url=current_url, status="BLOCKED", ip=ip_str))
                break

            final_ip = ip_str
            next_url: Optional[str] = None
            hop_type = "HTTP"
            status_code: Optional[int] = None

            try:
                async with session.head(
                    current_url, headers=headers, allow_redirects=False, timeout=timeout
                ) as resp:
                    status_code = resp.status
                    content_type = resp.headers.get("Content-Type", "")
                    loc = resp.headers.get("Location")
                    if status_code in (301, 302, 303, 307, 308) and loc:
                        next_url = urljoin(current_url, loc.strip())
            except Exception:
                status_code = None

            need_get = (
                status_code in (None, 400, 403, 405, 501)
                or (
                    not next_url
                    and status_code == 200
                    and ("html" in content_type.lower() or not content_type)
                )
            )
            if need_get:
                try:
                    async with session.get(
                        current_url, headers=headers, allow_redirects=False, timeout=timeout
                    ) as resp:
                        status_code = resp.status
                        content_type = resp.headers.get("Content-Type", "")
                        loc = resp.headers.get("Location")
                        if status_code in (301, 302, 303, 307, 308) and loc:
                            next_url = urljoin(current_url, loc.strip())
                        elif status_code == 200 and ("html" in content_type.lower() or not content_type):
                            chunk = await resp.content.read(MAX_HTML_SNIPPET_BYTES)
                            snippet = _decode_html_bytes(chunk, content_type)

                            meta_target = _extract_meta_refresh_url(snippet)
                            if meta_target:
                                next_url = urljoin(current_url, meta_target)
                                hop_type = "META"
                            elif len(snippet) < 4096:
                                m_js = JS_REDIRECT_RE.search(snippet)
                                if m_js:
                                    js_target = html.unescape(m_js.group(1)).strip()
                                    if js_target:
                                        next_url = urljoin(current_url, js_target)
                                        hop_type = "JS"

                            if not next_url:
                                m_title = TITLE_RE.search(snippet)
                                if m_title:
                                    t = re.sub(r"\s+", " ", html.unescape(m_title.group(1))).strip()
                                    if t:
                                        page_title = t[:140]
                except asyncio.TimeoutError:
                    error_note = _UI["trace_timeout"]
                    chain.append(RedirectHop(url=current_url, status="TIMEOUT", ip=ip_str))
                    break
                except Exception as exc:
                    error_note = _UI["trace_conn_err"].format(error=str(exc)[:120])
                    chain.append(RedirectHop(url=current_url, status="ERR", ip=ip_str))
                    break

            final_status = status_code
            chain.append(RedirectHop(url=current_url, status=status_code, ip=ip_str, hop_type=hop_type))

            if not next_url or next_url == current_url:
                break
            current_url = next_url
        else:
            error_note = _UI["trace_max_hops"].format(max_hops=max_hops)

        final_url = chain[-1].url if chain else start_url
        cleaned_final, removed_trackers = _clean_tracking_url(final_url)

        return TraceResult(
            start_url=start_url,
            final_url=final_url,
            cleaned_final=cleaned_final,
            removed_trackers=removed_trackers,
            chain=chain,
            final_ip=final_ip,
            final_status=final_status,
            content_type=content_type.split(";")[0].strip() if content_type else "",
            title=page_title,
            warnings=self._analyze_url_security(final_url),
            error=error_note,
        )

    # ─── QR Encoding & Multi-Pass Decoding ──────────────────

    @staticmethod
    def _generate_qr_local(payload: str, *, invert: bool = False) -> Optional[bytes]:
        if qrcode is None:
            return None
        try:
            qr = qrcode.QRCode(
                version=None,
                error_correction=qrcode.constants.ERROR_CORRECT_M,
                box_size=10,
                border=3,
            )
            qr.add_data(payload)
            qr.make(fit=True)
            fill = "#F0F4F8" if invert else "black"
            back = "#0E1117" if invert else "white"
            img = qr.make_image(fill_color=fill, back_color=back)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()
        except Exception as exc:
            logger.debug(f"Local QR generation failed: {exc}")
            return None

    async def _generate_qr_bytes(
        self, payload: str, *, invert: bool = False
    ) -> Tuple[Optional[bytes], Optional[str]]:
        raw = await asyncio.to_thread(self._generate_qr_local, payload, invert=invert)
        if raw:
            return raw, None

        if not self._cfg_bool("allow_online_qr_fallback", True):
            return None, _UI["qr_gen_offline_only"]

        session = await self._get_session()
        timeout = aiohttp.ClientTimeout(total=self._cfg_int("timeout", 12, 5, 30))
        params = {
            "size": "512x512",
            "margin": "16",
            "format": "png",
            "data": payload,
            "color": "F0F4F8" if invert else "000000",
            "bgcolor": "0E1117" if invert else "FFFFFF",
        }
        try:
            async with session.get(
                "https://api.qrserver.com/v1/create-qr-code/",
                params=params,
                timeout=timeout,
            ) as resp:
                if resp.status == 200:
                    data = await resp.read()
                    if data.startswith(b"\x89PNG"):
                        return data, None
                return None, _UI["qr_gen_err"].format(status=resp.status)
        except Exception as exc:
            return None, _UI["qr_gen_exc"].format(error=str(exc)[:120])

    @staticmethod
    def _cv2_decode_frame(detector: Any, frame: Any) -> List[str]:
        found: List[str] = []
        if hasattr(detector, "detectAndDecodeMulti"):
            ok, decoded_info, _, _ = detector.detectAndDecodeMulti(frame)
            if ok and decoded_info:
                for txt in decoded_info:
                    if txt and txt not in found:
                        found.append(txt)
        if not found:
            txt, _, _ = detector.detectAndDecode(frame)
            if txt:
                found.append(txt)
        return found

    def _scan_qr_local(self, filepath: str) -> List[str]:
        # Pass 1: OpenCV multi-pass (original -> 2x upscale -> Otsu threshold -> inverted)
        if cv2 is not None and np is not None:
            try:
                data = np.fromfile(filepath, dtype=np.uint8)
                img = cv2.imdecode(data, cv2.IMREAD_COLOR)
                if img is not None:
                    detector = cv2.QRCodeDetector()
                    candidates = [img]
                    h, w = img.shape[:2]
                    if min(h, w) < 420:
                        candidates.append(cv2.resize(img, (w * 2, h * 2), interpolation=cv2.INTER_CUBIC))
                    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                    _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
                    candidates.append(otsu)
                    candidates.append(cv2.bitwise_not(gray))

                    for frame in candidates:
                        found = self._cv2_decode_frame(detector, frame)
                        if found:
                            return found
            except Exception as exc:
                logger.debug(f"OpenCV QR scan failed: {exc}")

        # Pass 2: pyzbar fallback (original -> inverted grayscale)
        if pyzbar_decode is not None and Image is not None:
            try:
                with Image.open(filepath) as pil_img:
                    frames = [pil_img]
                    if ImageOps is not None:
                        frames.append(ImageOps.invert(pil_img.convert("L")))
                    for frame in frames:
                        found = []
                        for r in pyzbar_decode(frame):
                            txt = r.data.decode("utf-8", errors="replace").strip()
                            if txt and txt not in found:
                                found.append(txt)
                        if found:
                            return found
            except Exception as exc:
                logger.debug(f"pyzbar QR scan failed: {exc}")

        return []

    @staticmethod
    def _prepare_upload_image(filepath: str) -> Tuple[bytes, str]:
        """Converts WebP or non-standard formats to PNG before uploading to remote QR API."""
        ext = os.path.splitext(filepath)[1].lower()
        if ext in (".png", ".jpg", ".jpeg", ".gif"):
            with open(filepath, "rb") as fh:
                return fh.read(), os.path.basename(filepath) or "qr.png"

        if Image is not None:
            try:
                with Image.open(filepath) as im:
                    buf = io.BytesIO()
                    im.convert("RGB").save(buf, format="PNG")
                    return buf.getvalue(), "qr.png"
            except Exception:
                pass

        if cv2 is not None and np is not None:
            try:
                data = np.fromfile(filepath, dtype=np.uint8)
                img = cv2.imdecode(data, cv2.IMREAD_COLOR)
                if img is not None:
                    ok, enc = cv2.imencode(".png", img)
                    if ok:
                        return enc.tobytes(), "qr.png"
            except Exception:
                pass

        with open(filepath, "rb") as fh:
            return fh.read(), os.path.basename(filepath) or "qr.png"

    async def _scan_qr_file(self, filepath: str) -> Tuple[List[str], Optional[str], str]:
        local_res = await asyncio.to_thread(self._scan_qr_local, filepath)
        if local_res:
            return local_res, None, "local"

        has_local_engine = (cv2 is not None) or (pyzbar_decode is not None)
        if not self._cfg_bool("allow_online_qr_fallback", True):
            if not has_local_engine:
                return [], _UI["qr_offline_only"], "none"
            return [], None, "local"

        session = await self._get_session()
        timeout = aiohttp.ClientTimeout(total=self._cfg_int("timeout", 12, 5, 30))
        try:
            file_bytes, filename = await asyncio.to_thread(self._prepare_upload_image, filepath)
            form = aiohttp.FormData()
            form.add_field("file", file_bytes, filename=filename, content_type="image/png")
            async with session.post(
                "https://api.qrserver.com/v1/read-qr-code/",
                data=form,
                timeout=timeout,
            ) as resp:
                if resp.status != 200:
                    return [], _UI["qr_api_err"].format(status=resp.status), "online"
                payload = await self._read_json_safe(resp)
                texts: List[str] = []
                if isinstance(payload, list):
                    for item in payload:
                        for sym in (item or {}).get("symbol") or []:
                            data = sym.get("data")
                            if data and str(data).strip() and str(data).strip() not in texts:
                                texts.append(str(data).strip())
                return texts, None, "online"
        except Exception as exc:
            return [], _UI["qr_scan_exc"].format(error=str(exc)[:140]), "online"

    # ─── Click Analytics ────────────────────────────────────

    async def _fetch_short_stats(self, short_url: str) -> Tuple[Optional[str], Optional[str]]:
        try:
            parsed = urlsplit(short_url)
        except Exception:
            return None, _UI["stats_invalid_url"]

        host = (parsed.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        slug = parsed.path.strip("/").split("/")[0]
        if not slug:
            return None, _UI["stats_no_slug"]

        session = await self._get_session()
        timeout = aiohttp.ClientTimeout(total=self._cfg_int("timeout", 12, 5, 30))

        if host == "spoo.me":
            try:
                async with session.post(
                    f"https://spoo.me/stats/{quote(slug)}",
                    headers={"Accept": "application/json"},
                    timeout=timeout,
                ) as resp:
                    if resp.status != 200:
                        return None, _UI["stats_http_err"].format(host="spoo.me", status=resp.status)
                    data = await self._read_json_safe(resp)
                    if not isinstance(data, dict):
                        return None, _UI["stats_bad_resp"].format(host="spoo.me")

                    lines = [
                        _UI["stats_title"].format(host="spoo.me") + "\n",
                        f"▪ <b>{_UI['lbl_short_url']}:</b> <code>{_esc(short_url)}</code>",
                    ]
                    if data.get("url"):
                        lines.append(
                            f"▪ <b>{_UI['lbl_destination']}:</b> <code>{_esc(str(data['url'])[:220])}</code>"
                        )
                    clicks = data.get("total-clicks", data.get("total_clicks", 0))
                    uniq = data.get("total_unique_clicks")
                    c_line = f"▪ <b>{_UI['lbl_total_clicks']}:</b> <code>{clicks}</code>"
                    if uniq is not None:
                        c_line += f" ({_UI['lbl_unique_clicks'].format(count=uniq)})"
                    lines.append(c_line)
                    if data.get("max-clicks"):
                        lines.append(
                            f"▪ <b>{_UI['lbl_max_clicks']}:</b> <code>{data['max-clicks']}</code>"
                        )
                    if data.get("creation-date"):
                        lines.append(
                            f"▪ <b>{_UI['lbl_created']}:</b> <code>{_esc(str(data['creation-date']))}</code>"
                        )
                    if data.get("last-click"):
                        lines.append(
                            f"▪ <b>{_UI['lbl_last_click']}:</b> <code>{_esc(str(data['last-click']))}</code>"
                        )
                    if isinstance(data.get("country"), dict) and data["country"]:
                        top_c = sorted(data["country"].items(), key=lambda x: -int(x[1] or 0))[:5]
                        lines.append(
                            f"▪ <b>{_UI['lbl_countries']}:</b> "
                            + ", ".join(f"{_esc(str(k))}: <code>{v}</code>" for k, v in top_c)
                        )
                    return "\n".join(lines), None
            except Exception as exc:
                return None, _UI["stats_req_err"].format(host="spoo.me", error=str(exc)[:120])

        if host in ("is.gd", "v.gd"):
            try:
                async with session.get(
                    f"https://{host}/stats.php",
                    params={"url": slug},
                    timeout=timeout,
                ) as resp:
                    if resp.status != 200:
                        return None, _UI["stats_http_err"].format(host=host, status=resp.status)
                    page = await resp.text()
                    if "does not have statistics" in page.lower() or "not logging statistics" in page.lower():
                        return None, _UI["stats_not_logged"].format(host=host)
                    m_clicks = re.search(r"has been accessed\s*<b>\s*([\d,]+)\s*</b>", page, re.IGNORECASE)
                    m_dest = re.search(r'forwards to\s*<a[^>]+href="([^"]+)"', page, re.IGNORECASE)
                    if not m_clicks and not m_dest:
                        return None, _UI["stats_parse_err"].format(host=host)
                    lines = [
                        _UI["stats_title"].format(host=host) + "\n",
                        f"▪ <b>{_UI['lbl_short_url']}:</b> <code>{_esc(short_url)}</code>",
                    ]
                    if m_dest:
                        lines.append(
                            f"▪ <b>{_UI['lbl_destination']}:</b> <code>{_esc(html.unescape(m_dest.group(1))[:220])}</code>"
                        )
                    if m_clicks:
                        lines.append(
                            f"▪ <b>{_UI['lbl_total_clicks']}:</b> <code>{m_clicks.group(1)}</code>"
                        )
                    lines.append(
                        f"🌐 <a href='https://{host}/stats.php?url={quote(slug)}'>"
                        f"{_UI['lbl_open_charts'].format(host=host)}</a>"
                    )
                    return "\n".join(lines), None
            except Exception as exc:
                return None, _UI["stats_req_err"].format(host=host, error=str(exc)[:120])

        return None, _UI["stats_unsupported"].format(prefix=self._p())

    # ─── Card & Keyboard Renderers ──────────────────────────

    def _render_short_card(self, state: Dict[str, Any]) -> str:
        prov_code = state["provider"]
        prov_name = PROVIDERS.get(prov_code, {}).get("name", prov_code)
        short_url = state["short_url"]
        orig_url = state["orig_url"]
        removed = state.get("removed_trackers") or []
        saved_chars = len(orig_url) - len(short_url)

        lines = [
            _UI["card_short_title"].format(provider=_esc(prov_name)) + "\n",
            f"▪ <b>{_UI['lbl_short_url']}:</b> <code>{_esc(short_url)}</code>",
            f"▪ <b>{_UI['lbl_orig_url']}:</b> <code>{_esc(orig_url[:220])}{'…' if len(orig_url) > 220 else ''}</code>",
        ]
        if saved_chars > 0:
            lines.append(
                f"▪ <b>{_UI['lbl_saved_chars']}:</b> <code>-{saved_chars}</code> {_UI['unit_chars']}"
            )
        if removed:
            lines.append(
                f"▪ <b>{_UI['lbl_trackers_removed'].format(count=len(removed))}:</b> "
                f"<code>{_esc(', '.join(removed[:6]))}</code>"
            )
        if state.get("has_password"):
            lines.append(
                f"▪ <b>{_UI['lbl_protection']}:</b> {_UI['val_password_set']}"
            )
        if state.get("max_clicks"):
            lines.append(
                f"▪ <b>{_UI['lbl_max_clicks']}:</b> <code>{state['max_clicks']}</code>"
            )
        return "\n".join(lines)

    def _short_markup(self, skey: str, current_provider: str, short_url: str) -> List[List[dict]]:
        row1: List[dict] = []
        btn_url = _safe_button_url(short_url)
        if btn_url:
            row1.append({"text": _UI["btn_open"], "url": btn_url})
        row1.append({"text": _UI["btn_qr"], "callback": self._cb_send_qr, "args": (skey, "short")})
        row1.append({"text": _UI["btn_unshort"], "callback": self._cb_unshort_state, "args": (skey, "short")})

        rows = [row1]
        if PROVIDERS.get(current_provider, {}).get("stats"):
            rows.append([{"text": _UI["btn_stats"], "callback": self._cb_stats_state, "args": (skey,)}])

        alt_provs = [p for p in ("isgd", "spoome", "dagd", "tinyurl") if p != current_provider][:3]
        if alt_provs:
            rows.append([
                {
                    "text": f"🔁 {PROVIDERS[p]['name']}",
                    "callback": self._cb_reshorten,
                    "args": (skey, p),
                }
                for p in alt_provs
            ])
        rows.append([{"text": _UI["btn_close"], "action": "close"}])
        return rows

    def _render_unshort_card(self, info: TraceResult, spoofs: Optional[List[Tuple[str, str]]] = None) -> str:
        hops = max(0, len(info.chain) - 1)
        final_host = urlsplit(info.final_url).hostname or "—"

        lines = [
            _UI["card_unshort_title"].format(hops=hops) + "\n",
            f"▪ <b>{_UI['lbl_final_url']}:</b>\n<code>{_esc(info.final_url[:400])}</code>",
            f"▪ <b>{_UI['lbl_domain']}:</b> <code>{_esc(final_host)}</code>"
            + (f" (<code>{_esc(info.final_ip)}</code>)" if info.final_ip else ""),
        ]
        if info.final_status is not None:
            ct = f" · <code>{_esc(info.content_type)}</code>" if info.content_type else ""
            lines.append(f"▪ <b>{_UI['lbl_http_status']}:</b> <code>HTTP {info.final_status}</code>{ct}")
        if info.title:
            lines.append(f"▪ <b>{_UI['lbl_page_title']}:</b> {_esc(info.title)}")

        if spoofs:
            lines.append("\n" + _UI["hdr_spoof_alert"])
            for vis, real in spoofs[:2]:
                lines.append(
                    f"▪ {_UI['lbl_visible']}: <code>{_esc(vis[:90])}</code>\n"
                    f"▪ {_UI['lbl_actual']}: <code>{_esc(real[:90])}</code>"
                )

        if info.warnings:
            lines.append("\n" + _UI["hdr_sec_warnings"])
            for w in info.warnings:
                lines.append(f"▪ {w}")

        if info.removed_trackers:
            lines.append(
                f"\n▪ <b>{_UI['lbl_trackers_found']}:</b> <code>{len(info.removed_trackers)}</code> "
                f"(<code>{_esc(', '.join(info.removed_trackers[:5]))}</code>)"
            )

        if info.error:
            lines.append(f"\n⚠️ <b>{_UI['lbl_note']}:</b> <i>{_esc(info.error)}</i>")

        if len(info.chain) > 1:
            chain_lines = []
            for idx, step in enumerate(info.chain, 1):
                tag = f"[{step.hop_type} {step.status}]" if step.hop_type != "HTTP" else f"[{step.status}]"
                u_disp = step.url if len(step.url) <= 85 else step.url[:82] + "…"
                chain_lines.append(f"{idx}. {tag} <code>{_esc(u_disp)}</code>")
            lines.append(
                f"\n<blockquote expandable><b>{_UI['hdr_redirect_chain']}</b>\n"
                + "\n".join(chain_lines)
                + "</blockquote>"
            )

        return "\n".join(lines)

    def _unshort_markup(self, skey: str, info: TraceResult) -> List[List[dict]]:
        rows: List[List[dict]] = []
        row1: List[dict] = []
        btn_url = _safe_button_url(info.final_url)
        if btn_url:
            row1.append({"text": _UI["btn_open"], "url": btn_url})
        row1.append({"text": _UI["btn_qr"], "callback": self._cb_send_qr, "args": (skey, "final")})
        row1.append({"text": _UI["btn_shorten"], "callback": self._cb_shorten_from_state, "args": (skey, "final")})
        rows.append(row1)

        if info.removed_trackers:
            rows.append([{"text": _UI["btn_clean"], "callback": self._cb_show_clean, "args": (skey,)}])
        rows.append([{"text": _UI["btn_close"], "action": "close"}])
        return rows

    # ─── Flag Parsers ───────────────────────────────────────

    @staticmethod
    def _parse_short_flags(raw: str) -> Tuple[ShortFlags, str]:
        opts = ShortFlags()
        tokens = (raw or "").split()
        rest: List[str] = []
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            low = tok.lower()
            if low in ("-s", "--service", "--provider") and i + 1 < len(tokens):
                p = tokens[i + 1].lower().replace(".", "")
                if p in PROVIDERS:
                    opts.provider = p
                else:
                    opts.invalid_provider = tokens[i + 1]
                i += 2
            elif low in ("-a", "--alias") and i + 1 < len(tokens):
                opts.alias = tokens[i + 1][:40]
                i += 2
            elif low in ("-p", "--pass", "--password") and i + 1 < len(tokens):
                opts.password = tokens[i + 1][:64]
                i += 2
            elif low in ("-m", "--max", "--max-clicks") and i + 1 < len(tokens):
                if tokens[i + 1].isdigit() and int(tokens[i + 1]) > 0:
                    opts.max_clicks = int(tokens[i + 1])
                i += 2
            elif low in ("-c", "--clean"):
                opts.clean = True
                i += 1
            elif low in ("--raw", "--noclean"):
                opts.clean = False
                i += 1
            else:
                rest.append(tok)
                i += 1
        return opts, " ".join(rest)

    @staticmethod
    def _parse_qr_flags(raw: str) -> Tuple[bool, str]:
        text = (raw or "").strip()
        invert = False
        for flag in ("-inv", "--invert"):
            if text.lower() == flag:
                return True, ""
            if text.lower().startswith(flag + " "):
                invert = True
                text = text[len(flag) + 1 :].strip()
                break
        return invert, text

    # ─── Commands ───────────────────────────────────────────

    @command("short", doc_ru='[флаги] <url> — сократить одну или несколько ссылок (-s, -a, -p, -m, -c/--raw)',
             doc_en='[flags] <url(s)> — shorten one or multiple URLs (-s, -a, -p, -m, -c/--raw)')
    async def cmd_short(self, event):
        m = self._msg(event)
        """[flags] <url(s)> — shorten one or multiple URLs (-s, -a, -p, -m, -c/--raw)"""
        raw_args = self._args_raw(m)
        opts, clean_args = self._parse_short_flags(raw_args)

        if opts.invalid_provider:
            await self._answer(
                m,
                _UI["shorten_failed"].format(
                    error=_esc(
                        _UI["err_unknown_provider"].format(provider=opts.invalid_provider)
                    )
                ),
            )
            return

        urls, _ = await self._collect_input_urls(m, clean_args)
        if not urls:
            await self._answer(m, _UI["no_url"].format(prefix=self._p()))
            return

        status = await self._answer(m, _UI["processing"])
        do_clean = self._cfg_bool("auto_clean_trackers", True) if opts.clean is None else opts.clean

        if len(urls) > 1:
            sem = asyncio.Semaphore(BATCH_CONCURRENCY)

            async def _one(u: str) -> Tuple[str, Optional[str], Optional[str]]:
                async with sem:
                    target_u = _clean_tracking_url(u)[0] if do_clean else u
                    short_u, prov, err = await self._shorten_smart(
                        target_u,
                        provider=opts.provider,
                        allow_fallback=(opts.provider is None),
                    )
                    if short_u:
                        self._history_add(short_u, target_u, prov)
                    return u, short_u, err

            results = await asyncio.gather(*(_one(u) for u in urls))
            lines = [_UI["batch_short_title"].format(count=len(results)) + "\n"]
            for idx, (orig, short_u, err) in enumerate(results, 1):
                if short_u:
                    host = (urlsplit(orig).hostname or orig)[:40]
                    lines.append(
                        f"{idx}. <code>{_esc(short_u)}</code> ← <i>{_esc(host)}</i>"
                    )
                else:
                    lines.append(f"{idx}. ❌ <i>{_esc(str(err)[:80])}</i>")
            await self._send_form(
                status,
                "\n".join(lines),
                [[{"text": _UI["btn_close"], "action": "close"}]],
            )
            return

        orig_url = urls[0]
        removed: List[str] = []
        target_url = orig_url
        if do_clean:
            target_url, removed = _clean_tracking_url(orig_url)

        short_url, used_prov, err = await self._shorten_smart(
            target_url,
            provider=opts.provider,
            alias=opts.alias,
            password=opts.password,
            max_clicks=opts.max_clicks,
            allow_fallback=(opts.provider is None),
        )
        if not short_url:
            await self._answer(
                status,
                _UI["shorten_failed"].format(error=_esc(err or "unknown")),
            )
            return

        self._history_add(short_url, target_url, used_prov)
        state = {
            "short_url": short_url,
            "orig_url": target_url,
            "provider": used_prov,
            "removed_trackers": removed,
            "has_password": bool(opts.password),
            "max_clicks": opts.max_clicks,
            "chat_id": _chat_id(m),
        }
        skey = self._state_put(state)
        await self._send_form(
            status,
            self._render_short_card(state),
            self._short_markup(skey, used_prov, short_url),
        )

    @command("unshort", doc_ru='<url> — трассировка цепочки перенаправлений и проверка безопасности ссылки',
             doc_en='<url> — trace redirect chain and inspect destination security indicators')
    async def cmd_unshort(self, event):
        m = self._msg(event)
        """<url> — trace redirect chain and inspect destination security indicators"""
        raw_args = self._args_raw(m)
        urls, spoofs = await self._collect_input_urls(m, raw_args)
        if not urls:
            await self._answer(m, _UI["no_url"].format(prefix=self._p()))
            return

        status = await self._answer(m, _UI["unshorting"])
        info = await self._trace_redirects(urls[0])
        state = {
            "unshort_info": info,
            "final_url": info.final_url,
            "cleaned_url": info.cleaned_final,
            "orig_url": info.final_url,
            "chat_id": _chat_id(m),
        }
        skey = self._state_put(state)
        await self._send_form(
            status,
            self._render_unshort_card(info, spoofs=spoofs),
            self._unshort_markup(skey, info),
        )

    @command("cleanlink", doc_ru='<url> — удалить параметры отслеживания (UTM, fbclid, yclid и др.)',
             doc_en='<url(s)> — strip tracking parameters (UTM, fbclid, yclid, etc.)')
    async def cmd_cleanlink(self, event):
        m = self._msg(event)
        """<url(s)> — strip tracking parameters (UTM, fbclid, yclid, domain trackers)"""
        urls, _ = await self._collect_input_urls(m, self._args_raw(m))
        if not urls:
            await self._answer(m, _UI["no_url"].format(prefix=self._p()))
            return

        if len(urls) > 1:
            lines = [_UI["batch_clean_title"].format(count=len(urls)) + "\n"]
            for idx, u in enumerate(urls, 1):
                cleaned, rem = _clean_tracking_url(u)
                badge = (
                    _UI["batch_clean_removed"].format(count=len(rem))
                    if rem
                    else _UI["batch_clean_none"]
                )
                lines.append(f"{idx}. <code>{_esc(cleaned)}</code> ({badge})")
            await self._answer(m, "\n".join(lines))
            return

        cleaned, rem = _clean_tracking_url(urls[0])
        if rem:
            text = (
                f"{_UI['clean_done_title']}\n\n"
                f"▪ <b>{_UI['lbl_clean_url']}:</b>\n<code>{_esc(cleaned)}</code>\n\n"
                f"▪ <b>{_UI['lbl_removed_params'].format(count=len(rem))}:</b> "
                f"<code>{_esc(', '.join(rem[:12]))}</code>"
            )
        else:
            text = (
                f"{_UI['clean_none_title']}\n\n"
                f"▪ <code>{_esc(cleaned)}</code>"
            )

        state = {"final_url": cleaned, "orig_url": cleaned, "chat_id": _chat_id(m)}
        skey = self._state_put(state)
        await self._send_form(
            m,
            text,
            [
                [
                    {"text": _UI["btn_shorten"], "callback": self._cb_shorten_from_state, "args": (skey, "final")},
                    {"text": _UI["btn_qr"], "callback": self._cb_send_qr, "args": (skey, "final")},
                ],
                [{"text": _UI["btn_close"], "action": "close"}],
            ],
        )

    @command("qr", doc_ru='[-inv] <текст|url> — сгенерировать PNG QR-код (-inv для тёмной темы)',
             doc_en='[-inv] <text|url> — generate a PNG QR code image')
    async def cmd_qr(self, event):
        m = self._msg(event)
        """[-inv] <text|url> — generate a PNG QR code image"""
        invert, payload = self._parse_qr_flags(self._args_raw(m))
        if not payload:
            reply = await m.get_reply_message()
            if reply:
                raw_reply = reply.raw_text or ""
                urls, _ = self._extract_urls_from_text(
                    raw_reply, entity_source_text=raw_reply, entities=getattr(reply, "entities", None)
                )
                payload = urls[0] if urls else raw_reply.strip()

        if not payload:
            await self._answer(m, _UI["qr_payload_missing"])
            return

        if len(payload) > 1500:
            await self._answer(m, _UI["qr_payload_too_long"])
            return

        status = await self._answer(m, _UI["generating_qr"])
        png_bytes, err = await self._generate_qr_bytes(payload, invert=invert)
        if not png_bytes:
            await self._answer(status, f"❌ <b>{err}</b>")
            return

        buf = io.BytesIO(png_bytes)
        buf.name = "qrcode.png"
        preview = payload if len(payload) <= 200 else payload[:197] + "…"
        caption = f"{_UI['qr_caption']}\n<code>{_esc(preview)}</code>"
        try:
            await self.client.send_file(
                _chat_id(m),
                buf,
                caption=caption,
                reply_to=getattr(m, "reply_to_msg_id", None),
            )
            try:
                status_msg = status[0] if isinstance(status, list) else status
                await self._delete(status_msg)
            except Exception:
                pass
        except Exception as exc:
            await self._answer(
                status,
                _UI["qr_send_failed"].format(error=_esc(str(exc)[:140])),
            )

    @command("qrscan", doc_ru='(ответ на фото/статичный стикер/файл) — декодировать QR-код и проанализировать содержимое',
             doc_en='(reply to image/static sticker) — decode QR code and inspect extracted content')
    async def cmd_qrscan(self, event):
        m = self._msg(event)
        """(reply to image/static sticker) — decode QR code and inspect extracted content"""
        reply = await m.get_reply_message()
        if not reply:
            await self._answer(m, _UI["no_image"])
            return

        has_photo = bool(getattr(reply, "photo", None))
        doc = getattr(reply, "document", None)
        mime = str(getattr(doc, "mime_type", "") or "").lower() if doc else ""

        if getattr(reply, "sticker", None) and mime and not mime.startswith("image/"):
            await self._answer(m, _UI["qr_animated_sticker"])
            return

        is_img_doc = bool(doc and mime.startswith("image/"))
        if not has_photo and not is_img_doc:
            await self._answer(m, _UI["no_image"])
            return

        if doc and getattr(doc, "size", 0) and doc.size > MAX_QR_IMAGE_BYTES:
            await self._answer(m, _UI["img_too_big"])
            return

        status = await self._answer(m, _UI["scanning_qr"])
        tmpdir = tempfile.mkdtemp(prefix="lt_qr_")
        try:
            filepath = await self.client.download_media(reply, tmpdir)
            if not filepath or not os.path.exists(filepath):
                await self._answer(status, _UI["download_failed"])
                return
            if os.path.getsize(filepath) > MAX_QR_IMAGE_BYTES:
                await self._answer(status, _UI["img_too_big"])
                return

            results, err, engine = await self._scan_qr_file(filepath)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

        if err:
            await self._answer(status, f"❌ <b>{err}</b>")
            return
        if not results:
            await self._answer(status, _UI["qr_not_found"])
            return

        first = results[0]
        eng_badge = (
            _UI["qr_engine_local"]
            if engine == "local"
            else _UI["qr_engine_cloud"]
        )

        # 1. URL payload
        norm_url = _normalize_input_url(first)
        if norm_url:
            warnings = self._analyze_url_security(norm_url)
            cleaned, rem = _clean_tracking_url(norm_url)
            lines = [
                _UI["qr_decoded_title"].format(engine=eng_badge) + "\n",
                f"▪ <b>{_UI['lbl_url']}:</b>\n<code>{_esc(norm_url)}</code>",
            ]
            if warnings:
                lines.append("\n" + _UI["hdr_sec_check"])
                for w in warnings:
                    lines.append(f"▪ {w}")
            if rem:
                lines.append("\n" + _UI["qr_trackers_note"].format(count=len(rem)))
            if len(results) > 1:
                lines.append("\n" + _UI["qr_more_codes"].format(count=len(results) - 1))

            state = {
                "final_url": norm_url,
                "cleaned_url": cleaned,
                "orig_url": norm_url,
                "chat_id": _chat_id(m),
            }
            skey = self._state_put(state)
            kb = [
                [
                    {"text": _UI["btn_unshort"], "callback": self._cb_unshort_state, "args": (skey, "final")},
                    {"text": _UI["btn_shorten"], "callback": self._cb_shorten_from_state, "args": (skey, "final")},
                ],
            ]
            row2: List[dict] = []
            btn_url = _safe_button_url(norm_url)
            if btn_url:
                row2.append({"text": _UI["btn_open"], "url": btn_url})
            if rem:
                row2.append({"text": _UI["btn_clean_short"], "callback": self._cb_show_clean, "args": (skey,)})
            if row2:
                kb.append(row2)
            kb.append([{"text": _UI["btn_close"], "action": "close"}])

            await self._send_form(status, "\n".join(lines), kb)
            return

        # 2. Wi-Fi payload
        wifi_info = _parse_wifi_qr(first)
        if wifi_info:
            lines = [
                _UI["qr_wifi_title"].format(engine=eng_badge) + "\n",
                f"▪ <b>{_UI['lbl_ssid']}:</b> <code>{_esc(wifi_info.get('S', '—'))}</code>",
                f"▪ <b>{_UI['lbl_auth']}:</b> <code>{_esc(wifi_info.get('T', 'Open'))}</code>",
            ]
            if wifi_info.get("P"):
                lines.append(
                    f"▪ <b>{_UI['lbl_password']}:</b> <code>{_esc(wifi_info['P'])}</code>"
                )
            if wifi_info.get("H", "").lower() == "true":
                lines.append(
                    f"▪ <b>{_UI['lbl_hidden_net']}:</b> {_UI['val_yes']}"
                )
            await self._answer(status, "\n".join(lines))
            return

        # 3. 2FA / OTPAuth payload
        otp_info = _parse_otpauth_qr(first)
        if otp_info:
            lines = [
                _UI["qr_otp_title"].format(engine=eng_badge) + "\n",
                f"▪ <b>{_UI['lbl_otp_type']}:</b> <code>{_esc(otp_info['type'])}</code>",
                f"▪ <b>{_UI['lbl_otp_issuer']}:</b> <code>{_esc(otp_info['issuer'])}</code>",
                f"▪ <b>{_UI['lbl_otp_account']}:</b> <code>{_esc(otp_info['account'])}</code>",
                f"▪ <b>{_UI['lbl_otp_secret']}:</b> <tg-spoiler><code>{_esc(otp_info['secret'])}</code></tg-spoiler>",
            ]
            await self._answer(status, "\n".join(lines))
            return

        # 4. vCard contact payload
        vcard_info = _parse_vcard_qr(first)
        if vcard_info:
            lines = [_UI["qr_vcard_title"].format(engine=eng_badge) + "\n"]
            if vcard_info.get("name"):
                lines.append(
                    f"▪ <b>{_UI['lbl_contact_name']}:</b> <code>{_esc(vcard_info['name'])}</code>"
                )
            if vcard_info.get("org"):
                lines.append(
                    f"▪ <b>{_UI['lbl_org']}:</b> <code>{_esc(vcard_info['org'])}</code>"
                )
            for phone in vcard_info.get("phones", [])[:3]:
                lines.append(
                    f"▪ <b>{_UI['lbl_phone']}:</b> <code>{_esc(phone)}</code>"
                )
            for email in vcard_info.get("emails", [])[:3]:
                lines.append(
                    f"▪ <b>{_UI['lbl_email']}:</b> <code>{_esc(email)}</code>"
                )
            if vcard_info.get("url"):
                lines.append(
                    f"▪ <b>{_UI['lbl_url']}:</b> <code>{_esc(vcard_info['url'])}</code>"
                )
            await self._answer(status, "\n".join(lines))
            return

        # 5. Geo coordinates payload
        geo_info = _parse_geo_qr(first)
        if geo_info:
            lat, lon = geo_info
            map_url = f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=16/{lat}/{lon}"
            text = (
                _UI["qr_geo_title"].format(engine=eng_badge) + "\n\n"
                f"▪ <b>{_UI['lbl_coords']}:</b> <code>{lat}, {lon}</code>"
            )
            await self._send_form(
                status,
                text,
                [
                    [{"text": _UI["btn_open_map"], "url": map_url}],
                    [{"text": _UI["btn_close"], "action": "close"}],
                ],
            )
            return

        # 6. mailto / tel payloads
        mailto_info = _parse_mailto_qr(first)
        if mailto_info:
            lines = [
                _UI["qr_mailto_title"].format(engine=eng_badge) + "\n",
                f"▪ <b>{_UI['lbl_email']}:</b> <code>{_esc(mailto_info['email'])}</code>",
            ]
            if mailto_info.get("subject"):
                lines.append(
                    f"▪ <b>{_UI['lbl_subject']}:</b> <code>{_esc(mailto_info['subject'])}</code>"
                )
            await self._answer(status, "\n".join(lines))
            return

        tel_num = _parse_tel_qr(first)
        if tel_num:
            text = (
                _UI["qr_tel_title"].format(engine=eng_badge) + "\n\n"
                f"▪ <b>{_UI['lbl_phone']}:</b> <code>{_esc(tel_num)}</code>"
            )
            await self._answer(status, text)
            return

        # 7. Plain text fallback
        lines = [_UI["qr_decoded_title"].format(engine=eng_badge) + "\n"]
        for idx, txt in enumerate(results[:5], 1):
            prefix_num = f"<b>#{idx}:</b>\n" if len(results) > 1 else ""
            escaped = _esc(txt[:1500])
            block = (
                f"<blockquote expandable><code>{escaped}</code></blockquote>"
                if len(txt) > 180
                else f"<code>{escaped}</code>"
            )
            lines.append(f"{prefix_num}{block}")
        await self._answer(status, "\n\n".join(lines))

    @command("shortstats", doc_ru='<короткий url> — получить статистику переходов (spoo.me, is.gd, v.gd)',
             doc_en='<short url> — retrieve click statistics (spoo.me, is.gd, v.gd)')
    async def cmd_shortstats(self, event):
        m = self._msg(event)
        """<short url> — retrieve click statistics (spoo.me, is.gd, v.gd)"""
        urls, _ = await self._collect_input_urls(m, self._args_raw(m))
        if not urls:
            await self._answer(m, _UI["no_url"].format(prefix=self._p()))
            return

        status = await self._answer(m, _UI["loading_stats"])
        text, err = await self._fetch_short_stats(urls[0])
        if err or not text:
            await self._answer(status, f"⚠️ <b>{err or _UI['stats_unavailable']}</b>")
            return
        await self._answer(status, text)

    @command("linkhistory", doc_ru='[поиск] — открыть журнал сокращённых ссылок',
             doc_en='[query] — inspect, search, and manage shortened URL journal')
    async def cmd_linkhistory(self, event):
        m = self._msg(event)
        """[query] — inspect, search, and manage shortened URL journal"""
        if not self._history:
            await self._answer(m, _UI["history_empty"])
            return
        q = self._args_raw(m).strip()[:50]
        chat_id = _chat_id(m)
        text, kb = self._render_history_page(0, q, chat_id)
        await self._send_form(m, text, kb)

    @command("linkhelp", doc_ru='Вывести справочное руководство по командам и параметрам LinkTools',
             doc_en='Display LinkTools reference documentation')
    async def cmd_linkhelp(self, event):
        m = self._msg(event)
        """Display LinkTools reference documentation"""
        p = self._p()
        local_gen = _UI["help_engine_local"] if qrcode else _UI["help_engine_cloud"]
        local_scan = _UI["help_engine_local"] if (cv2 or pyzbar_decode) else _UI["help_engine_cloud"]
        text = _UI["help_text"].format(
            prefix=p,
            gen_engine=local_gen,
            scan_engine=local_scan,
        )
        await self._answer(m, text)

    # ─── Callbacks (Single-Answer Safe) ─────────────────────

    async def _cb_reshorten(self, call: Any, skey: str, provider: str):
        call = _RichCall(self, call)
        state = self._state_get(skey)
        if not state:
            await call.edit(text=_UI["session_expired"])
            return
        if provider not in PROVIDERS:
            await self._safe_cb_answer(
                call,
                _UI["err_unknown_provider"].format(provider=provider),
                show_alert=True,
            )
            return

        await call.edit(
            text=_UI["cb_reshortening"].format(provider=PROVIDERS[provider]["name"])
        )
        short_url, used_prov, err = await self._shorten_smart(
            state["orig_url"], provider=provider, allow_fallback=False
        )
        if not short_url:
            await self._safe_cb_answer(
                call,
                _UI["cb_error"].format(error=err or "unknown"),
                show_alert=True,
            )
            await call.edit(
                text=self._render_short_card(state),
                reply_markup=self._short_markup(skey, state["provider"], state["short_url"]),
            )
            return

        state["short_url"] = short_url
        state["provider"] = used_prov
        state["has_password"] = False
        state["max_clicks"] = None
        self._history_add(short_url, state["orig_url"], used_prov)
        await call.edit(
            text=self._render_short_card(state),
            reply_markup=self._short_markup(skey, used_prov, short_url),
        )

    async def _cb_shorten_from_state(self, call: Any, skey: str, field: str):
        call = _RichCall(self, call)
        state = self._state_get(skey)
        if not state:
            await call.edit(text=_UI["session_expired"])
            return
        target = state.get("final_url") if field == "final" else state.get("orig_url")
        if not target:
            await self._safe_cb_answer(call, _UI["url_not_found"], show_alert=True)
            return

        await call.edit(text=_UI["cb_shortening"])
        clean_target, rem = (
            _clean_tracking_url(target) if self._cfg_bool("auto_clean_trackers", True) else (target, [])
        )
        short_url, used_prov, err = await self._shorten_smart(clean_target)
        if not short_url:
            await self._safe_cb_answer(
                call,
                _UI["cb_error"].format(error=err or "unknown"),
                show_alert=True,
            )
            await call.edit(
                text=_UI["shorten_failed"].format(error=_esc(err or "unknown")),
                reply_markup=[[{"text": _UI["btn_close"], "action": "close"}]],
            )
            return

        self._history_add(short_url, clean_target, used_prov)
        new_state = {
            "short_url": short_url,
            "orig_url": clean_target,
            "provider": used_prov,
            "removed_trackers": rem,
            "chat_id": state.get("chat_id"),
        }
        new_key = self._state_put(new_state)
        await call.edit(
            text=self._render_short_card(new_state),
            reply_markup=self._short_markup(new_key, used_prov, short_url),
        )

    async def _cb_unshort_state(self, call: Any, skey: str, field: str):
        call = _RichCall(self, call)
        state = self._state_get(skey)
        if not state:
            await call.edit(text=_UI["session_expired"])
            return
        target = state.get("short_url") if field == "short" else state.get("final_url")
        if not target:
            await self._safe_cb_answer(call, _UI["url_not_found"], show_alert=True)
            return

        await call.edit(text=_UI["unshorting"])
        info = await self._trace_redirects(target)
        state["unshort_info"] = info
        state["final_url"] = info.final_url
        state["cleaned_url"] = info.cleaned_final
        await call.edit(
            text=self._render_unshort_card(info),
            reply_markup=self._unshort_markup(skey, info),
        )

    async def _cb_stats_state(self, call: Any, skey: str):
        call = _RichCall(self, call)
        state = self._state_get(skey)
        if not state or not state.get("short_url"):
            await call.edit(text=_UI["session_expired"])
            return

        await call.edit(text=_UI["loading_stats"])
        text, err = await self._fetch_short_stats(state["short_url"])
        if err or not text:
            await self._safe_cb_answer(
                call,
                err or _UI["stats_unavailable"],
                show_alert=True,
            )
            await call.edit(
                text=self._render_short_card(state),
                reply_markup=self._short_markup(skey, state["provider"], state["short_url"]),
            )
            return

        await call.edit(
            text=text,
            reply_markup=[[
                {"text": _UI["btn_back"], "callback": self._cb_back_to_short, "args": (skey,)},
                {"text": _UI["btn_close"], "action": "close"},
            ]],
        )

    async def _cb_back_to_short(self, call: Any, skey: str):
        call = _RichCall(self, call)
        state = self._state_get(skey)
        if not state or not state.get("short_url"):
            await call.edit(text=_UI["session_expired"])
            return
        await call.edit(
            text=self._render_short_card(state),
            reply_markup=self._short_markup(skey, state["provider"], state["short_url"]),
        )

    async def _cb_show_clean(self, call: Any, skey: str):
        call = _RichCall(self, call)
        state = self._state_get(skey)
        if not state or not state.get("cleaned_url"):
            await self._safe_cb_answer(call, _UI["session_expired"], show_alert=True)
            return
        cleaned = state["cleaned_url"]
        state["final_url"] = cleaned
        state["orig_url"] = cleaned
        await call.edit(
            text=f"{_UI['clean_view_title']}\n\n<code>{_esc(cleaned)}</code>",
            reply_markup=[
                [
                    {"text": _UI["btn_shorten"], "callback": self._cb_shorten_from_state, "args": (skey, "final")},
                    {"text": _UI["btn_qr"], "callback": self._cb_send_qr, "args": (skey, "final")},
                ],
                [{"text": _UI["btn_close"], "action": "close"}],
            ],
        )

    async def _cb_send_qr(self, call: Any, skey: str, field: str):
        call = _RichCall(self, call)
        state = self._state_get(skey)
        if not state:
            await self._safe_cb_answer(call, _UI["session_expired"], show_alert=True)
            return
        payload = state.get("short_url") if field == "short" else state.get("final_url")
        chat_id = state.get("chat_id")
        if not payload or not chat_id:
            await self._safe_cb_answer(call, _UI["no_qr_data"], show_alert=True)
            return

        png_bytes, err = await self._generate_qr_bytes(payload)
        if not png_bytes:
            await self._safe_cb_answer(
                call,
                _UI["cb_error"].format(error=err or "QR"),
                show_alert=True,
            )
            return

        buf = io.BytesIO(png_bytes)
        buf.name = "qrcode.png"
        try:
            await self.client.send_file(
                chat_id,
                buf,
                caption=f"{_UI['qr_caption']}\n<code>{_esc(payload[:250])}</code>",
            )
            await self._safe_cb_answer(call, _UI["qr_sent"])
        except Exception as exc:
            await self._safe_cb_answer(
                call,
                _UI["cb_error"].format(error=str(exc)[:100]),
                show_alert=True,
            )

    # ─── Audit Log ──────────────────────────────────────────

    def _filtered_history(self, query: str) -> List[Dict[str, Any]]:
        q = (query or "").strip().lower()
        if not q:
            return self._history
        return [
            h
            for h in self._history
            if q in str(h.get("short", "")).lower()
            or q in str(h.get("orig", "")).lower()
            or q in str(h.get("provider", "")).lower()
        ]

    def _render_history_page(
        self, page: int, query: str, chat_id: Optional[int] = None
    ) -> Tuple[str, List[List[dict]]]:
        items = self._filtered_history(query)
        hdr = _UI["hist_title"] + (
            f" · 🔍 <code>{_esc(query)}</code>" if query else ""
        )
        if not items:
            return (
                hdr + "\n\n" + _UI["history_not_found"],
                [[{"text": _UI["btn_close"], "action": "close"}]],
            )

        per_page = 6
        total_pages = max(1, math.ceil(len(items) / per_page))
        page = page % total_pages
        chunk = items[page * per_page : (page + 1) * per_page]

        page_label = _UI["hist_page"].format(page=page + 1, total=total_pages)
        lines = [f"{hdr} (<code>{len(items)}</code> · {page_label})\n"]
        kb: List[List[dict]] = []
        for idx, h in enumerate(chunk, page * per_page + 1):
            host = (urlsplit(h["orig"]).hostname or h["orig"])[:30]
            lines.append(
                f"{idx}. <code>{_esc(h['short'])}</code> → <i>{_esc(host)}</i> "
                f"({_esc(h.get('ts', ''))})"
            )
            kb.append([
                {
                    "text": f"🔗 {idx}. {h['short'].replace('https://', '')[:32]}",
                    "callback": self._cb_hist_open,
                    "args": (h["id"], page, query, chat_id),
                }
            ])

        if total_pages > 1:
            kb.append([
                {"text": "◀️", "callback": self._cb_hist_page, "args": (page - 1, query, chat_id)},
                {"text": f"{page + 1}/{total_pages}", "callback": self._cb_noop},
                {"text": "▶️", "callback": self._cb_hist_page, "args": (page + 1, query, chat_id)},
            ])
        kb.append([
            {"text": _UI["btn_clear_all"], "callback": self._cb_hist_clear_confirm, "args": (query, chat_id)},
            {"text": _UI["btn_close"], "action": "close"},
        ])
        return "\n".join(lines), kb

    async def _cb_noop(self, call: Any):
        call = _RichCall(self, call)
        await self._safe_cb_answer(call)

    async def _cb_hist_page(self, call: Any, page: int, query: str, chat_id: Optional[int]):
        call = _RichCall(self, call)
        text, kb = self._render_history_page(page, query, chat_id)
        await call.edit(text=text, reply_markup=kb)

    async def _cb_hist_open(
        self, call: Any, item_id: str, back_page: int, query: str, chat_id: Optional[int]
    ):
        call = _RichCall(self, call)
        item = next((h for h in self._history if h.get("id") == item_id), None)
        if not item:
            await self._safe_cb_answer(call, _UI["record_not_found"], show_alert=True)
            return

        prov_name = PROVIDERS.get(item.get("provider", ""), {}).get("name", item.get("provider", ""))
        text = (
            _UI["hist_entry_title"].format(provider=_esc(prov_name)) + "\n\n"
            f"▪ <b>{_UI['lbl_short_url']}:</b> <code>{_esc(item['short'])}</code>\n"
            f"▪ <b>{_UI['lbl_orig_url']}:</b> <code>{_esc(item['orig'][:350])}</code>\n"
            f"▪ <b>{_UI['lbl_created']}:</b> <code>{_esc(item.get('ts', '—'))}</code>"
        )

        row1: List[dict] = []
        btn_url = _safe_button_url(item["short"])
        if btn_url:
            row1.append({"text": _UI["btn_open"], "url": btn_url})
        if chat_id:
            skey = self._state_put({"short_url": item["short"], "chat_id": chat_id})
            row1.append({"text": _UI["btn_qr"], "callback": self._cb_send_qr, "args": (skey, "short")})
        if self._supports_stats(item["short"]):
            row1.append({
                "text": _UI["btn_stats"],
                "callback": self._cb_hist_stats,
                "args": (item_id, back_page, query, chat_id),
            })

        kb: List[List[dict]] = []
        if row1:
            kb.append(row1)
        kb.append([
            {"text": _UI["btn_back"], "callback": self._cb_hist_page, "args": (back_page, query, chat_id)},
            {"text": _UI["btn_delete"], "callback": self._cb_hist_del, "args": (item_id, back_page, query, chat_id)},
            {"text": _UI["btn_close"], "action": "close"},
        ])
        await call.edit(text=text, reply_markup=kb)

    async def _cb_hist_stats(
        self, call: Any, item_id: str, back_page: int, query: str, chat_id: Optional[int]
    ):
        call = _RichCall(self, call)
        item = next((h for h in self._history if h.get("id") == item_id), None)
        if not item:
            await self._safe_cb_answer(call, _UI["record_not_found"], show_alert=True)
            return

        await call.edit(text=_UI["loading_stats"])
        text, err = await self._fetch_short_stats(item["short"])
        if err or not text:
            await self._safe_cb_answer(call, err or _UI["stats_unavailable"], show_alert=True)
            await self._cb_hist_open(call, item_id, back_page, query, chat_id)
            return

        await call.edit(
            text=text,
            reply_markup=[[
                {"text": _UI["btn_back"], "callback": self._cb_hist_open, "args": (item_id, back_page, query, chat_id)},
                {"text": _UI["btn_close"], "action": "close"},
            ]],
        )

    async def _cb_hist_del(
        self, call: Any, item_id: str, back_page: int, query: str, chat_id: Optional[int]
    ):
        call = _RichCall(self, call)
        self._history = [h for h in self._history if h.get("id") != item_id]
        self._save_history()
        await self._safe_cb_answer(call, _UI["record_deleted"])
        text, kb = self._render_history_page(back_page, query, chat_id)
        await call.edit(text=text, reply_markup=kb)

    async def _cb_hist_clear_confirm(self, call: Any, query: str, chat_id: Optional[int]):
        call = _RichCall(self, call)
        await call.edit(
            text=_UI["hist_clear_confirm"],
            reply_markup=[[
                {"text": _UI["btn_confirm_yes"], "callback": self._cb_hist_clear_yes},
                {"text": _UI["btn_confirm_no"], "callback": self._cb_hist_page, "args": (0, query, chat_id)},
            ]],
        )

    async def _cb_hist_clear_yes(self, call: Any):
        call = _RichCall(self, call)
        self._history.clear()
        self._save_history()
        await self._safe_cb_answer(call, _UI["history_cleared"])
        await call.edit(
            text=_UI["history_empty"],
            reply_markup=[[{"text": _UI["btn_close"], "action": "close"}]],
        )

    # ---------- алиасы команд оригинала ----------
    @command("shorten",
             doc_ru="[флаги] <url> — сократить ссылки (алиас short)",
             doc_en="[flags] <url(s)> — shorten URLs (alias of short)")
    async def cmd_shorten(self, event) -> None:
        await self.cmd_short(event)

    @command("expand",
             doc_ru="<url> — трассировка редиректов (алиас unshort)",
             doc_en="<url> — trace redirects (alias of unshort)")
    async def cmd_expand(self, event) -> None:
        await self.cmd_unshort(event)

    @command("linkclean",
             doc_ru="<url> — удалить трекеры (алиас cleanlink)",
             doc_en="<url(s)> — strip trackers (alias of cleanlink)")
    async def cmd_linkclean(self, event) -> None:
        await self.cmd_cleanlink(event)

    @command("makeqr",
             doc_ru="[-inv] <текст|url> — сгенерировать QR-код (алиас qr)",
             doc_en="[-inv] <text|url> — generate a QR code (alias of qr)")
    async def cmd_makeqr(self, event) -> None:
        await self.cmd_qr(event)

    @command("readqr",
             doc_ru="(ответ на фото/стикер) — декодировать QR-код (алиас qrscan)",
             doc_en="(reply to image/sticker) — decode QR code (alias of qrscan)")
    async def cmd_readqr(self, event) -> None:
        await self.cmd_qrscan(event)

    @command("linkstats",
             doc_ru="<короткий url> — статистика переходов (алиас shortstats)",
             doc_en="<short url> — click statistics (alias of shortstats)")
    async def cmd_linkstats(self, event) -> None:
        await self.cmd_shortstats(event)

    @command("shorthistory",
             doc_ru="[поиск] — журнал ссылок (алиас linkhistory)",
             doc_en="[query] — URL journal (alias of linkhistory)")
    async def cmd_shorthistory(self, event) -> None:
        await self.cmd_linkhistory(event)
