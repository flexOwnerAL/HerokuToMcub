# meta developer: @ReMMods && ported to mcub by @rootslop

# meta banner: https://github.com/Remiuc0ff/ii-bot-tupa/blob/main/1794942621637.jpg?raw=true

# name: AutoResponder
# author: @ReMMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Умный автоответчик по графику работы из профиля с поддержкой премиум-эмодзи (нативный порт под MCUB)
"""
AutoResponder — нативный MCUB-fork порт.

Следит за входящими личными сообщениями и, когда по графику работы
(Telegram Business в профиле, время в «О себе» или резервные часы)
закрыто либо включён принудительный оффлайн, один раз отвечает
шаблоном с графиком и временем до открытия. Проверка подписки на
канал из оригинала убрана. Премиум-эмодзи — в href-форме
<a href="tg://emoji?id=...">.
"""

from __future__ import annotations

import datetime
import html
import json
import logging
import re
import time
from typing import Any
from zoneinfo import ZoneInfo

from telethon.tl.functions.users import GetFullUserRequest

from core.lib.loader.module_base import ModuleBase, command, watcher
from core.lib.loader.module_config import ConfigValue, ModuleConfig, String

logger = logging.getLogger(__name__)


def _ce(emoji_id: str, char: str) -> str:
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


# Реальные ID премиум-эмодзи из оригинала, href-форма.
_OLD_EMOJI_RE = re.compile(
    r'<emoji\s+document_id=["\']?(\d+)["\']?\s*>(.*?)</emoji>', re.S)


def _normalize_emoji(text: str) -> str:
    """Старую форму <emoji document_id=...> приводим к href-форме."""
    if not text:
        return ""
    return _OLD_EMOJI_RE.sub(
        lambda m: _ce(m.group(1), re.sub(r"<[^>]+>", "", m.group(2)).strip() or "✨"),
        str(text),
    )


_UI = {
    "toggle_on": f"{_ce('5409234309691244951', '✅')} <b>Автоответчик по графику включен.</b>",
    "toggle_off": f"{_ce('5408830797513784663', '🚫')} <b>Автоответчик выключен.</b>",
    "status_info": (
        f"{_ce('5411236022149219263', '⚙️')} <b>Состояние модуля:</b> {{active}}\n"
        f"{_ce('5411496292872388950', '⌚️')} <b>Статус по графику:</b> {{sched_status}}\n"
        f"{_ce('5409117246062625941', '⚙️')} <b>Принудительный оффлайн:</b> {{force_status}}\n"
        f"{_ce('5332688668102525212', '⌛')} <b>До открытия:</b> <code>{{remaining}}</code>\n"
        f"{_ce('5408862764955373206', '🫂')} <b>Отвечено за смену:</b> <code>{{replied_count}}</code> чел.\n\n"
        "<b>Текущий график:</b>\n<blockquote expandable>{schedule}</blockquote>"
    ),
    "no_schedule": "Не указан в профиле",
    "soon": "Совсем скоро",
    "closed_now": "Закрыто (Оффлайн)",
    "open_now": "Открыто (В сети)",
    "ignored_add": f"{_ce('5409003906170651374', '🔇')} Пользователь <b>{{name}}</b> (<code>{{uid}}</code>) добавлен в белый список (игнор автоответчика).",
    "ignored_rem": f"{_ce('5408901642999335517', '🔔')} Пользователь <b>{{name}}</b> (<code>{{uid}}</code>) удален из белого списка.",
    "ignore_list": f"{_ce('5332510792031959942', '📄')} <b>Белый список (кому бот НЕ отвечает):</b>\n{{users}}",
    "ignore_empty": f"{_ce('5332510792031959942', '📄')} <b>Белый список пуст.</b>",
    "cache_cleared": f"{_ce('5404857686477015710', '🔄')} <b>Кэш графика и список отвеченных пользователей успешно сброшены!</b>",
    "force_on": f"{_ce('5332500900722278433', '💤')} <b>Принудительный режим «Оффлайн» включен.</b>\nБот будет отвечать всем, даже если по графику сейчас открыто.",
    "force_off": f"{_ce('5332420434509988397', '🟢')} <b>Принудительный режим выключен.</b>\nБот снова работает строго по вашему графику.",
    "no_user": f"{_ce('5409235172979672859', '⚠️')} <b>Укажите пользователя (ответом на сообщение, в ЛС или по ID/тегу).</b>",
}

_DEFAULT_TEMPLATE = (
    "{e_head} <b>Автоответчик:</b> в данный момент сообщение не может быть прочитано.\n"
    "{e_work} <b>Рабочие часы:</b>\n<blockquote expandable>{график}</blockquote>\n"
    "{e_status} <b>Статус:</b> Оффлайн\n"
    "{e_time} <b>Появлюсь в сети через:</b> <code>{осталось_времени}</code>"
)


class AutoResponder(ModuleBase):
    name = "AutoResponder"
    version = "1.0.1"
    author = "@ReMMods && ported to mcub by @rootslop"
    description = {
        "ru": "Умный автоответчик по графику работы из профиля с поддержкой премиум-эмодзи",
        "en": "Smart auto-responder based on the working hours from your profile, with premium emoji support",
    }

    # enabled хранится строкой ("true"/"false") и парсится в _enabled().
    config = ModuleConfig(
        ConfigValue(
            "enabled",
            "true",
            description="Включить или выключить работу модуля (true/false)",
            validator=String(),
        ),
        ConfigValue(
            "template",
            _DEFAULT_TEMPLATE,
            description=(
                "Шаблон текста автоответчика. Доступные переменные: "
                "{график}, {осталось_времени}, {e_head}, {e_work}, "
                "{e_status}, {e_time}"
            ),
            validator=String(),
        ),
        ConfigValue(
            "emoji_head",
            _ce("5408901642999335517", "🔔"),
            description="Премиум-эмодзи для 1-й строки (Автоответчик)",
            validator=String(),
        ),
        ConfigValue(
            "emoji_work",
            _ce("5411496292872388950", "⌚️"),
            description="Премиум-эмодзи для 2-й строки (Рабочие часы)",
            validator=String(),
        ),
        ConfigValue(
            "emoji_status",
            _ce("5332500900722278433", "💤"),
            description="Премиум-эмодзи для 3-й строки (Статус)",
            validator=String(),
        ),
        ConfigValue(
            "emoji_time",
            _ce("5332688668102525212", "⌛"),
            description="Премиум-эмодзи для 4-й строки (Появлюсь через)",
            validator=String(),
        ),
        ConfigValue(
            "fallback_hours",
            "09:00-21:00",
            description=(
                "Резервные рабочие часы (ЧЧ:ММ-ЧЧ:ММ), если в профиле не "
                "настроены часы работы Telegram Business и нет времени в О себе"
            ),
            validator=String(),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_away": "[status] — включить/выключить автоответчик или проверить статус",
            "cmd_awaytest": "Предпросмотр сообщения автоответчика",
            "cmd_awayforce": "Принудительно включить/выключить режим «Оффлайн» вне зависимости от графика",
            "cmd_awayignore": "[пользователь/реплай/list] — добавить или убрать человека из белого списка (игнора)",
            "cmd_awayreset": "Сбросить список отвеченных и обновить кэш графика из профиля",
        },
        "en": {
            "cmd_away": "[status] — enable/disable the auto-responder or check status",
            "cmd_awaytest": "Preview the auto-responder message",
            "cmd_awayforce": "Force-toggle offline mode regardless of the schedule",
            "cmd_awayignore": "[user/reply/list] — add or remove a person from the whitelist (ignore)",
            "cmd_awayreset": "Reset the replied list and refresh the schedule cache from the profile",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._cache = None
        self._cache_ts = 0
        self._me_id = None
        self._replied_users: list[int] = []
        self._whitelist: list[int] = []
        self._force_offline = False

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

    def _cfg(self, key: str, default: str = "") -> str:
        try:
            value = self.config.get(key)
        except Exception:
            value = None
        return default if value is None else str(value)

    def _enabled(self) -> bool:
        return self._cfg("enabled", "true").strip().lower() in (
            "true", "1", "yes", "on", "да")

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

    # ---------- state ----------
    async def _load_state(self) -> None:
        try:
            raw = await self.db.db_get(self.name, "state")
            data = json.loads(raw) if isinstance(raw, str) and raw.strip() else {}
        except Exception:
            data = {}
        if not isinstance(data, dict):
            data = {}
        self._replied_users = [int(x) for x in data.get("replied_users", [])]
        self._whitelist = [int(x) for x in data.get("whitelist", [])]
        self._force_offline = bool(data.get("force_offline", False))

    async def _save_state(self) -> None:
        try:
            await self.db.db_set(self.name, "state", json.dumps({
                "replied_users": self._replied_users,
                "whitelist": self._whitelist,
                "force_offline": self._force_offline,
            }, ensure_ascii=False))
        except Exception:
            logger.warning("AutoResponder state save failed")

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
        await super().on_unload()

    # ---------- replied / whitelist ----------
    async def _add_replied_user(self, user_id: int) -> None:
        if user_id not in self._replied_users:
            self._replied_users.append(user_id)
            await self._save_state()

    async def _remove_replied_user(self, user_id) -> None:
        if user_id in self._replied_users:
            self._replied_users.remove(user_id)
            await self._save_state()

    async def _clear_replied_users(self) -> None:
        if self._replied_users:
            self._replied_users = []
            await self._save_state()

    # ---------- schedule ----------
    @staticmethod
    def _fmt_min(m: int) -> str:
        return f"{m // 60:02d}:{m % 60:02d}"

    @staticmethod
    def _fmt_seconds(seconds: int) -> str:
        if seconds <= 0:
            return _UI["soon"]
        days, rem = divmod(seconds, 86400)
        hours, rem = divmod(rem, 3600)
        minutes, _ = divmod(rem, 60)
        parts = []
        if days > 0:
            parts.append(f"{days} д.")
        if hours > 0:
            parts.append(f"{hours} ч.")
        if minutes > 0:
            parts.append(f"{minutes} мин.")
        return " ".join(parts) if parts else "менее 1 мин."

    async def _analyze_schedule(self) -> dict:
        now_ts = time.time()
        if self._cache and (now_ts - self._cache_ts < 60):
            return self._cache

        try:
            full = await self.client(GetFullUserRequest(self._me_id))
            full_user = full.full_user
        except Exception:
            full_user = None

        b_hours = getattr(full_user, "business_work_hours", None) if full_user else None
        if b_hours and getattr(b_hours, "weekly_open", None):
            tz_name = getattr(b_hours, "timezone_id", None)
            try:
                tz = ZoneInfo(tz_name) if tz_name else datetime.datetime.now().astimezone().tzinfo
            except Exception:
                tz = datetime.datetime.now().astimezone().tzinfo

            now_dt = datetime.datetime.now(tz)
            cur_week_min = now_dt.weekday() * 1440 + now_dt.hour * 60 + now_dt.minute
            cur_sec = now_dt.second

            days_names = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
            day_intervals = {i: [] for i in range(7)}
            raw_intervals = []

            for interval in b_hours.weekly_open:
                s_min = interval.start_minute
                e_min = interval.end_minute
                raw_intervals.append((s_min, e_min))

                d_idx = (s_min // 1440) % 7
                s_day_m = s_min % 1440
                e_day_m = e_min % 1440
                end_label = "24:00" if (e_day_m == 0 and e_min > s_min) else self._fmt_min(e_day_m)
                day_intervals[d_idx].append(f"{self._fmt_min(s_day_m)}–{end_label}")

            lines = []
            for idx in range(7):
                t_str = ", ".join(day_intervals[idx]) if day_intervals[idx] else "Закрыто"
                lines.append(f"<b>{days_names[idx]}:</b> {t_str}")
            schedule_text = "\n".join(lines)

            is_open = False
            for s_min, e_min in raw_intervals:
                if s_min <= cur_week_min < e_min:
                    is_open = True
                    break
                if e_min > 10080 and cur_week_min < (e_min - 10080):
                    is_open = True
                    break

            if is_open:
                res = {
                    "is_closed": False,
                    "schedule_text": schedule_text,
                    "remaining_str": "В сети",
                }
                self._cache = res
                self._cache_ts = now_ts
                return res

            min_wait_minutes = None
            for s_min, _ in raw_intervals:
                diff = s_min - cur_week_min
                if diff <= 0:
                    diff += 10080
                if min_wait_minutes is None or diff < min_wait_minutes:
                    min_wait_minutes = diff

            wait_seconds = (min_wait_minutes * 60 - cur_sec) if min_wait_minutes else 0
            res = {
                "is_closed": True,
                "schedule_text": schedule_text,
                "remaining_str": self._fmt_seconds(wait_seconds),
            }
            self._cache = res
            self._cache_ts = now_ts
            return res

        bio = getattr(full_user, "about", "") if full_user else ""
        fallback = self._cfg("fallback_hours", "09:00-21:00")
        schedule_text = html.escape(bio) if bio else fallback

        match = re.search(r"(\d{1,2}):(\d{2})\s*[-–—]\s*(\d{1,2}):(\d{2})", bio or "")
        if not match:
            match = re.search(
                r"(\d{1,2}):(\d{2})\s*[-–—]\s*(\d{1,2}):(\d{2})",
                fallback,
            )

        if match:
            sh, sm, eh, em = map(int, match.groups())
            now_dt = datetime.datetime.now()
            cur_m = now_dt.hour * 60 + now_dt.minute
            start_m = sh * 60 + sm
            end_m = eh * 60 + em

            if start_m <= end_m:
                is_open = start_m <= cur_m < end_m
            else:
                is_open = cur_m >= start_m or cur_m < end_m

            if not is_open:
                target_dt = now_dt.replace(hour=sh, minute=sm, second=0, microsecond=0)
                if target_dt <= now_dt:
                    target_dt += datetime.timedelta(days=1)
                wait_seconds = int((target_dt - now_dt).total_seconds())
                remaining_str = self._fmt_seconds(wait_seconds)
            else:
                remaining_str = "В сети"

            res = {
                "is_closed": not is_open,
                "schedule_text": schedule_text,
                "remaining_str": remaining_str,
            }
            self._cache = res
            self._cache_ts = now_ts
            return res

        res = {
            "is_closed": False,
            "schedule_text": schedule_text or _UI["no_schedule"],
            "remaining_str": _UI["soon"],
        }
        self._cache = res
        self._cache_ts = now_ts
        return res

    def _build_response(self, info: dict) -> str:
        template = _normalize_emoji(self._cfg("template", _DEFAULT_TEMPLATE))
        values = {
            "график": info["schedule_text"],
            "осталось_времени": info["remaining_str"],
            "e_head": _normalize_emoji(self._cfg("emoji_head")),
            "e_work": _normalize_emoji(self._cfg("emoji_work")),
            "e_status": _normalize_emoji(self._cfg("emoji_status")),
            "e_time": _normalize_emoji(self._cfg("emoji_time")),
        }
        try:
            return template.format(**values)
        except (KeyError, IndexError, ValueError):
            # Шаблон с чужими фигурными скобками: подставляем только известные.
            text = template
            for key, value in values.items():
                text = text.replace("{" + key + "}", value)
            return text

    # ---------- commands ----------
    @command("away",
             doc_ru="[status] — включить/выключить автоответчик или проверить статус",
             doc_en="[status] — enable/disable the auto-responder or check status")
    async def cmd_away(self, event) -> None:
        args = self._args_raw(event).lower().strip()

        if args in ("status", "статус", "info"):
            self._cache = None
            info = await self._analyze_schedule()
            active_str = "Включен" if self._enabled() else "Выключен"
            sched_str = _UI["closed_now"] if info["is_closed"] else _UI["open_now"]
            force_str = "Да" if self._force_offline else "Нет"
            await self.edit(
                event,
                _UI["status_info"].format(
                    active=active_str,
                    sched_status=sched_str,
                    force_status=force_str,
                    remaining=info["remaining_str"],
                    replied_count=len(self._replied_users),
                    schedule=info["schedule_text"],
                ),
                as_html=True,
            )
            return

        new_state = not self._enabled()
        await self._set_config("enabled", "true" if new_state else "false")
        if not new_state:
            await self._clear_replied_users()
            await self.edit(event, _UI["toggle_off"], as_html=True)
        else:
            await self.edit(event, _UI["toggle_on"], as_html=True)

    @command("awaytest",
             doc_ru="Предпросмотр сообщения автоответчика",
             doc_en="Preview the auto-responder message")
    async def cmd_awaytest(self, event) -> None:
        self._cache = None
        info = await self._analyze_schedule()
        await self.edit(event, self._build_response(info), as_html=True)

    @command("awayforce",
             doc_ru="Принудительно включить/выключить режим «Оффлайн» вне зависимости от графика",
             doc_en="Force-toggle offline mode regardless of the schedule")
    async def cmd_awayforce(self, event) -> None:
        self._force_offline = not self._force_offline
        await self._save_state()
        if self._force_offline:
            await self.edit(event, _UI["force_on"], as_html=True)
        else:
            await self._clear_replied_users()
            await self.edit(event, _UI["force_off"], as_html=True)

    @command("awayignore",
             doc_ru="[пользователь/реплай/list] — добавить или убрать человека из белого списка (игнора)",
             doc_en="[user/reply/list] — add or remove a person from the whitelist (ignore)")
    async def cmd_awayignore(self, event) -> None:
        message = self._msg(event)
        args = self._args_raw(event).strip()

        if args.lower() in ("list", "список"):
            if not self._whitelist:
                await self.edit(event, _UI["ignore_empty"], as_html=True)
                return
            lines = []
            for uid in self._whitelist:
                try:
                    ent = await self.client.get_entity(uid)
                    name = html.escape(getattr(ent, "first_name", None) or str(uid))
                except Exception:
                    name = str(uid)
                lines.append(f"• <a href='tg://user?id={uid}'>{name}</a> (<code>{uid}</code>)")
            await self.edit(
                event, _UI["ignore_list"].format(users="\n".join(lines)),
                as_html=True)
            return

        user_id = None
        user_name = "Пользователь"

        if getattr(message, "is_reply", False):
            reply = await message.get_reply_message()
            if reply and reply.sender_id:
                user_id = reply.sender_id
                sender = await reply.get_sender()
                user_name = html.escape(
                    getattr(sender, "first_name", None) or str(user_id))
        elif args:
            try:
                ent = await self.client.get_entity(
                    int(args) if args.isdigit() else args)
                user_id = ent.id
                user_name = html.escape(
                    getattr(ent, "first_name", None) or str(user_id))
            except Exception:
                pass
        elif getattr(message, "is_private", False):
            user_id = message.chat_id
            chat = await message.get_chat()
            user_name = html.escape(getattr(chat, "first_name", None) or str(user_id))

        if not user_id:
            await self.edit(event, _UI["no_user"], as_html=True)
            return

        if user_id in self._whitelist:
            self._whitelist.remove(user_id)
            await self._save_state()
            await self.edit(
                event,
                _UI["ignored_rem"].format(name=user_name, uid=user_id),
                as_html=True)
        else:
            self._whitelist.append(user_id)
            await self._save_state()
            await self.edit(
                event,
                _UI["ignored_add"].format(name=user_name, uid=user_id),
                as_html=True)

    @command("awayreset",
             doc_ru="Сбросить список отвеченных и обновить кэш графика из профиля",
             doc_en="Reset the replied list and refresh the schedule cache from the profile")
    async def cmd_awayreset(self, event) -> None:
        self._cache = None
        await self._clear_replied_users()
        await self.edit(event, _UI["cache_cleared"], as_html=True)

    # ---------- watcher (только ЛС, как only_pm в оригинале) ----------
    @watcher()
    async def away_watcher(self, event) -> None:
        if not self._enabled():
            return
        message = self._msg(event)
        if getattr(message, "action", None):
            return
        if not getattr(message, "is_private", False):
            return

        if getattr(message, "out", False):
            await self._remove_replied_user(message.chat_id)
            return

        if message.sender_id == self._me_id:
            return

        if message.sender_id in self._whitelist:
            return

        sender = await message.get_sender()
        if not sender or getattr(sender, "bot", False) or getattr(sender, "verified", False):
            return

        info = await self._analyze_schedule()

        if not info["is_closed"] and not self._force_offline:
            await self._clear_replied_users()
            return

        if message.sender_id in self._replied_users:
            return

        await self._add_replied_user(message.sender_id)
        text = self._build_response(info)
        try:
            await message.reply(text, parse_mode="html", link_preview=False)
        except TypeError:
            await message.reply(text, parse_mode="html")
