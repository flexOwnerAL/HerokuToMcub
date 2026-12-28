# meta developer: @H_SunMods && ported to mcub by @rootslop
# requires: aiohttp
# meta pic: https://r2.fakecrime.bio/uploads/5a53da6e-111c-4174-a468-e71b922075d8.jpg
# meta banner: https://r2.fakecrime.bio/uploads/5a53da6e-111c-4174-a468-e71b922075d8.jpg
# meta fhsdesc: Obsidian, Notes, Web, H_SunMods, Sunnex, SunnexGB

# name: DigitalGarden
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Публикация заметок Obsidian в веб через GitHub (нативный порт под MCUB)
"""
DigitalGarden — нативный MCUB-fork порт модуля @H_SunMods.

Публикует заметку (реплай на сообщение или .txt/.md файл) в
GitHub-репозиторий Digital Garden (src/site/notes/<имя>.md с
frontmatter dg-publish) и обновляет .env сайта (тема, имя,
язык, full resolution). Токен GitHub — только в конфиге модуля.

Команды (префикс свой, динамический):
  dg <Название> [тег1,тег2] — опубликовать заметку (реплаем)
  dgc <Название> <тег1,тег2> — выключить dg-теги у заметки
  guide                      — гайд по настройке модуля

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import base64
import html
import json
import logging
import re
import urllib.parse
from typing import Any, Dict, List, Tuple

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import (
    Choice, ConfigValue, ModuleConfig, String)

logger = logging.getLogger(__name__)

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
EMOJI = {
    key: f'<a href="tg://emoji?id={emoji_id}">{char}</a>'
    for key, (emoji_id, char) in _EMOJI_IDS.items()
}
_HREF_EMOJI_RE = re.compile(
    r'<a\s+href=["\']tg://emoji\?id=(\d+)["\']\s*>(.*?)</a>', re.S)

_UI = {
    "en": {
        "no_config": f"{EMOJI['settings']} <b>Config not set.</b> Use <code>{{prefix}}config DigitalGarden</code> and enter <code>repo_name</code>, <code>username</code> and <code>github_token</code>",
        "no_args": f"{EMOJI['warning']} <b>Usage:</b> <code>{{prefix}}dg Name [tag1,tag2]</code>",
        "no_reply": f"{EMOJI['warning']} <b>Reply to a message or a <code>.txt</code>/<code>.md</code> file</b>",
        "published": f"{EMOJI['check']} <b>Note <code>{{name}}</code> published! Waiting for deploy to finish.</b>",
        "updated": f"{EMOJI['check']} <b>Note <code>{{name}}</code> updated! Waiting for deploy to finish.</b>",
        "tags_updated": f"{EMOJI['check']} <b>Tags for note <code>{{name}}</code> were updated.</b>",
        "not_found": f"{EMOJI['error']} <b>Note <code>{{name}}</code> not found in repository.</b>",
        "unsupported_file": f"{EMOJI['error']} <b>Only <code>.txt</code> and <code>.md</code> are supported</b>",
        "push_error": f"{EMOJI['error']} <b>Failed to push.</b>",
        "no_aiohttp": f"{EMOJI['error']} <b>aiohttp is not installed, GitHub requests are unavailable.</b>",
        "upd_note": "Update note",
        "upd_settings": "Update settings",
        "guide": f"{EMOJI['link']} <b>module setup guide =&gt;</b> <a href=\"https://sunnexgb.github.io/Heroku-documentations-md/guide-for-digital-garden-module/\"><b>here</b></a>",
        "check_note": "Check your note",
    },
    "ru": {
        "no_config": f"{EMOJI['settings']} <b>Конфиг не настроен.</b> Используй <code>{{prefix}}config DigitalGarden</code> и вставь <code>repo_name</code>, <code>username</code> и <code>github_token</code>",
        "no_args": f"{EMOJI['warning']} <b>Ты не указал аргументов:</b> <code>{{prefix}}dg Название [тег1,тег2]</code>",
        "no_reply": f"{EMOJI['warning']} <b>Ответь на сообщение или на файл <code>.txt</code>/<code>.md</code></b>",
        "published": f"{EMOJI['check']} <b>Заметка <code>{{name}}</code> опубликована! Ожидайте окончания деплоя.</b>",
        "updated": f"{EMOJI['check']} <b>Заметка <code>{{name}}</code> обновлена! Ожидайте окончания деплоя.</b>",
        "tags_updated": f"{EMOJI['check']} <b>Для заметки <code>{{name}}</code> были обновлены теги.</b>",
        "not_found": f"{EMOJI['error']} <b>Заметка <code>{{name}}</code> не найдена в репозитории.</b>",
        "unsupported_file": f"{EMOJI['error']} <b>Поддерживаются только <code>.txt</code> и <code>.md</code></b>",
        "push_error": f"{EMOJI['error']} <b>Не удалось запушить.</b>",
        "no_aiohttp": f"{EMOJI['error']} <b>aiohttp не установлен, запросы к GitHub недоступны.</b>",
        "upd_note": "Обновление заметки",
        "upd_settings": "Обновление настроек",
        "guide": f"{EMOJI['link']} <b>гайд по настройке модуля =&gt;</b> <a href=\"https://sunnexgb.github.io/Heroku-documentations-md/guide-for-digital-garden-module/\"><b>тут</b></a>",
        "check_note": "Check your note",
    },
}

_DEFAULT_FILTER = '<tg-emoji\\s+emoji-id="[^"]*">([^<]+)</tg-emoji>,$1,g'


class DigitalGarden(ModuleBase):
    name = "DigitalGarden"
    version = "1.0.1"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Модуль для публикации ваших заметок в веб",
        "en": "Module for publishing your notes to the web",
    }

    config = ModuleConfig(
        ConfigValue(
            "repo_name", "",
            description="The name of the GitHub repository / Название GitHub-репозитория",
            validator=String(),
        ),
        ConfigValue(
            "username", "",
            description="Your GitHub username / Ваш GitHub-юзернейм",
            validator=String(),
        ),
        ConfigValue(
            "github_token", "",
            description="A GitHub token with contents permissions / GitHub-токен с правами на contents",
            validator=String(),
        ),
        ConfigValue(
            "theme", "AnubisNekhet/AnuPpuccin",
            description="Theme of your website (owner/repo) / Тема вашего веб-сайта",
            validator=String(),
        ),
        ConfigValue(
            "sitename", "Digital Garden",
            description="The name of your site, shown as the site header / Имя сайта в заголовке",
            validator=String(),
        ),
        ConfigValue(
            "logo", "",
            description="Raw path to a logo image in your vault, blank = sitename text / Путь к лого, пусто = текст имени сайта",
            validator=String(),
        ),
        ConfigValue(
            "main_lang", "en",
            description="Main page language / Язык сайта",
            validator=String(),
        ),
        ConfigValue(
            "fav_icon", "",
            description="Icon for your site / Иконка сайта",
            validator=String(),
        ),
        ConfigValue(
            "full_resolution", "true",
            description="Use full resolution images instead of compressed / Изображения в оригинале вместо сжатых",
            validator=Choice(choices=["true", "false"]),
        ),
        ConfigValue(
            "custom_filters", _DEFAULT_FILTER,
            description="Regex filters before publishing: pattern, replacement, flags; several filters separated by ;; / Регекс-фильтры: паттерн, замена, флаги; несколько — через ;;",
            validator=String(),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_dg": "<Название> [тег1,тег2] — Опубликовать вашу заметку в веб (реплаем)",
            "cmd_dgc": "<Название> <тег1,тег2> — Управление статусом dg-тегов",
            "cmd_guide": "Гайд для работы с модулем",
        },
        "en": {
            "cmd_dg": "<Name> [tag1,tag2] — Publish your note to the web (by reply)",
            "cmd_dgc": "<Name> <tag1,tag2> — Managing status of dg-tags",
            "cmd_guide": "Getting started guide for the module",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.github_api = "https://api.github.com"
        self.notes_path = "src/site/notes"
        self.settings_path = ".env"

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()

    # ---------- MCUB adapter ----------
    def _p(self) -> str:
        try:
            return self.get_prefix() or "?"
        except Exception:
            kernel = getattr(self, "kernel", None)
            config = getattr(kernel, "config", {}) or {}
            if isinstance(config, dict) and config.get("command_prefix"):
                return str(config["command_prefix"])
            return getattr(kernel, "custom_prefix", "?") or "?"

    def _lang(self) -> str:
        for src in (getattr(self, "lang", None),
                    getattr(getattr(self, "kernel", None), "lang", None)):
            if isinstance(src, str) and src:
                return "en" if src.lower().startswith("en") else "ru"
        try:
            config = getattr(getattr(self, "kernel", None), "config", {}) or {}
            if isinstance(config, dict):
                for key in ("language", "lang", "locale"):
                    val = config.get(key)
                    if isinstance(val, str) and val:
                        return "en" if val.lower().startswith("en") else "ru"
        except Exception:
            pass
        return "ru"

    def _s(self, key: str) -> str:
        lang = self._lang()
        table = self._ui_texts.get(lang) or {}
        if key in table:
            return table[key]
        for fallback in ("ru", "en"):
            table = self._ui_texts.get(fallback) or {}
            if key in table:
                return table[key]
        return key

    def _t(self, key: str) -> str:
        table = _UI.get(self._lang()) or {}
        return table.get(key) or _UI["ru"].get(key) or key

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
        if raw:
            parts = str(raw).split(maxsplit=1)
            return parts[1] if len(parts) > 1 else ""
        try:
            raw = self.args_raw(event)
            if raw is not None:
                return str(raw)
        except Exception:
            pass
        return ""

    async def _answer(self, event, text: str) -> None:
        try:
            await self.edit(event, text, as_html=True)
            return
        except Exception:
            pass
        message = self._msg(event)
        try:
            await message.edit(text, parse_mode="html", link_preview=False)
        except Exception:
            try:
                await message.reply(text, parse_mode="html", link_preview=False)
            except Exception:
                logger.warning("%s: answer failed", self.name)

    def _cfg(self, key: str, default: str = "") -> str:
        try:
            value = self.config.get(key)
        except Exception:
            value = None
        return default if value is None else str(value)

    def _cfg_flag(self, key: str, default: bool = False) -> bool:
        value = self._cfg(key, "true" if default else "false")
        return value.strip().lower() in ("true", "1", "yes", "on", "да")

    async def _db_get_json(self, key: str, default):
        try:
            raw = await self.db.db_get(self.name, key)
            data = json.loads(raw) if isinstance(raw, str) and raw.strip() else default
            return data if isinstance(data, type(default)) else default
        except Exception:
            return default

    async def _db_set_json(self, key: str, data) -> None:
        try:
            await self.db.db_set(
                self.name, key, json.dumps(data, ensure_ascii=False))
        except Exception:
            logger.warning("%s: db save failed (%s)", self.name, key)

    def _store_config_schema(self) -> None:
        try:
            self.kernel.store_module_config_schema(self.name, self.config)
        except Exception:
            pass

    @staticmethod
    def _button_style(label, callback, style=None) -> str:
        if style in ("primary", "success", "danger", "link"):
            return style
        text = str(label or "").lower()
        cb = getattr(callback, "__name__", "").lower()
        if "noop" in cb:
            return "link"
        if any(w in text or w in cb for w in (
                "удалить", "закрыть", "сброс", "остановить", "очистить",
                "отмена", "delete", "close", "reset", "stop", "clear",
                "cancel", "remove")) or any(
                m in text for m in ("🗑", "✖", "🚫")):
            return "danger"
        if "✅" in text or any(w in text or w in cb for w in (
                "продолжить", "подтверд", "сохранить", "применить",
                "включить", "continue", "confirm", "save", "apply",
                "enable")):
            return "success"
        if any(w in text or w in cb for w in (
                "назад", "вернуться", "back", "return")) or any(
                m in text for m in ("◀", "🔙", "«", "↩")):
            return "link"
        return "primary"

    def _rich_button(self, label: str, callback, args: tuple = (),
                     style: str | None = None) -> str:
        kwargs = {"args": tuple(args or ()), "ttl": 86400,
                  "html_tag": True,
                  "style": self._button_style(label, callback, style)}
        try:
            return self.Button.rich.inline(label, callback, **kwargs)
        except Exception:
            kwargs.pop("style", None)
            try:
                return self.Button.rich.inline(label, callback, **kwargs)
            except Exception:
                return f"<tg-badge>{html.escape(str(label))}</tg-badge>"

    @staticmethod
    def _richify(text: str) -> str:
        text = _HREF_EMOJI_RE.sub(
            lambda m: (f'<a href="tg://emoji?id={m.group(1)}">'
                       f'<tg-emoji emoji-id="{m.group(1)}">{m.group(2)}'
                       f'</tg-emoji></a>'),
            str(text))
        return text.replace("\n", "<br/>")

    def _rich_html(self, text: str, rows=None) -> str:
        parts = [f"<p>{self._richify(text)}</p>"]
        for row in rows or []:
            buttons = []
            for btn in row:
                if isinstance(btn, dict):
                    buttons.append(self._rich_button(
                        btn.get("text", ""), btn.get("callback"),
                        tuple(btn.get("args") or ()),
                        style=btn.get("style")))
                else:
                    buttons.append(str(btn))
            if buttons:
                parts.append(f"<p>{' '.join(buttons)}</p>")
        return "".join(parts)

    async def _send_form(self, event, text: str, rows=None,
                         ttl: int = 3600) -> bool:
        chat_id = getattr(event, "chat_id", None) or getattr(
            self._msg(event), "chat_id", None)
        try:
            rich_form = getattr(self.subinline, "rich_form", None)
            if rich_form is not None and chat_id:
                success, _msg = await rich_form(
                    chat_id, self._rich_html(text, rows), ttl=ttl)
                if success:
                    try:
                        await self._msg(event).delete()
                    except Exception:
                        pass
                    return True
        except Exception as e:
            logger.warning("%s: rich form failed: %s", self.name, e)
        await self._answer(event, text)
        return False

    async def _edit_call(self, call, text: str, rows=None) -> bool:
        rich_html = self._rich_html(text, rows)
        try:
            edit_rich = getattr(call, "edit_rich", None)
            if edit_rich is not None:
                await edit_rich(html=rich_html)
                return True
        except Exception as e:
            if "MessageNotModified" in type(e).__name__:
                return True
            logger.warning("%s: panel edit failed: %s", self.name, e)
        try:
            from core.lib.types.inline_message import InlineMessage
            await InlineMessage.from_event(
                call, kernel=self.kernel).edit_rich(html=rich_html)
            return True
        except Exception as e:
            if "MessageNotModified" in type(e).__name__:
                return True
            logger.warning("%s: panel edit fallback failed: %s", self.name, e)
            return False

    @staticmethod
    async def _answer_call(call, text: str = "", alert: bool = False) -> None:
        try:
            await call.answer(text, alert=alert)
            return
        except TypeError:
            pass
        except Exception:
            return
        try:
            await call.answer(text)
        except Exception:
            pass

    # ---------- GitHub ----------
    def _configured(self) -> bool:
        return bool(self._cfg("repo_name").strip()
                    and self._cfg("username").strip()
                    and self._cfg("github_token").strip())

    def _gh_url(self, path: str) -> str:
        user = urllib.parse.quote(self._cfg("username").strip(), safe="")
        repo = urllib.parse.quote(self._cfg("repo_name").strip(), safe="")
        quoted = urllib.parse.quote(path, safe="/")
        return f"{self.github_api}/repos/{user}/{repo}/contents/{quoted}"

    def _gh_headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"token {self._cfg('github_token').strip()}",
            "Accept": "application/vnd.github.v3+json",
        }

    @staticmethod
    def _aiohttp():
        try:
            import aiohttp
        except ImportError:
            raise RuntimeError("aiohttp is not installed")
        return aiohttp

    async def gh_get_file(self, path: str):
        aiohttp = self._aiohttp()
        async with aiohttp.ClientSession() as session:
            async with session.get(
                    self._gh_url(path), headers=self._gh_headers()) as response:
                if response.status == 200:
                    return await response.json()
                return None

    async def gh_push(self, path: str, content: str,
                      commit_message: str) -> Tuple[bool, bool]:
        existing = await self.gh_get_file(path)
        sha = existing.get("sha") if existing else None
        encoded = base64.b64encode(content.encode("utf-8")).decode("utf-8")
        payload: Dict[str, Any] = {"message": commit_message, "content": encoded}
        if sha:
            payload["sha"] = sha
        aiohttp = self._aiohttp()
        async with aiohttp.ClientSession() as session:
            async with session.put(
                    self._gh_url(path), headers=self._gh_headers(),
                    json=payload) as response:
                return response.status in (200, 201), existing is not None

    async def dg_settings(self) -> None:
        existing = await self.gh_get_file(self.settings_path)
        if not existing:
            return
        raw_content = base64.b64decode(
            existing["content"].replace("\n", "")).decode("utf-8")
        theme_settings = {
            "THEME": f"https://raw.githubusercontent.com/{self._cfg('theme', 'AnubisNekhet/AnuPpuccin')}/HEAD/theme.css",
            "SITE_NAME_HEADER": self._cfg("sitename", "Digital Garden"),
            "SITE_MAIN_LANGUAGE": self._cfg("main_lang", "en"),
            "USE_FULL_RESOLUTION_IMAGES": str(
                self._cfg_flag("full_resolution", True)).lower(),
        }
        # logo/fav_icon в оригинале в .env не писались; подставляем только
        # если такие ключи уже есть в .env и значения заданы.
        if self._cfg("logo").strip():
            theme_settings["LOGO"] = self._cfg("logo").strip()
        if self._cfg("fav_icon").strip():
            theme_settings["FAVICON"] = self._cfg("fav_icon").strip()
        result_lines = []
        for line in raw_content.splitlines():
            if "=" in line and not line.startswith("#"):
                key = line.split("=", 1)[0]
                if key in theme_settings:
                    result_lines.append(f"{key}={theme_settings[key]}")
                    continue
            result_lines.append(line)
        await self.gh_push(
            self.settings_path, "\n".join(result_lines),
            self._t("upd_settings"))

    # ---------- note content ----------
    @staticmethod
    def html_to_md(text: str) -> str:
        def replace_code_block(match):
            lang = match.group(1) or ""
            code = (
                match.group(2)
                .replace("&lt;", "<").replace("&gt;", ">")
                .replace("&amp;", "&").replace("&quot;", '"')
                .replace("&#39;", "'")
            )
            return f"```{lang}\n{code}\n```"

        def convert_spoiler(match):
            lines = match.group(1).strip().split("\n")
            return ("> [!spoiler]- Нажмите, чтобы посмотреть текст\n"
                    + "\n".join(f"> {line}" for line in lines))

        text = re.sub(
            r'(?s)<pre><code(?:\s+class="language-([^"]*)")?>(.*?)</code></pre>',
            replace_code_block, text)
        text = re.sub(r"(?s)<tg-spoiler>(.*?)</tg-spoiler>",
                      convert_spoiler, text)
        text = re.sub(r"\[\[([^\]|\\]+)\]\]",
                      lambda m: f"[[{m.group(1)}\\|{m.group(1)}]]", text)
        return (
            text.replace("&lt;", "<").replace("&gt;", ">")
            .replace("&amp;", "&").replace("&quot;", '"')
            .replace("&#39;", "'")
        )

    def _custom_filters(self) -> List[str]:
        raw = self._cfg("custom_filters", _DEFAULT_FILTER)
        return [f.strip() for f in raw.split(";;") if f.strip()]

    def dg_custom_filters(self, text: str) -> str:
        for filter_entry in self._custom_filters():
            parts = filter_entry.split(",")
            if len(parts) < 2:
                continue
            pattern = parts[0]
            replacement = re.sub(r"\$(\d+)", r"\\\1", parts[1])
            flags_str = parts[2] if len(parts) > 2 else ""
            re_flags = re.IGNORECASE if "i" in flags_str else 0
            try:
                text = re.sub(pattern, replacement, text, flags=re_flags)
            except re.error:
                pass
        return text

    @staticmethod
    def create_note(note_name: str, extra_tags=None) -> str:
        frontmatter: Dict[str, Any] = {
            "dg-publish": True,
            "permalink": f"/{note_name}/",
            "dg-note-properties": {},
        }
        if extra_tags:
            for tag, value in extra_tags.items():
                frontmatter[tag] = value
        return f"---\n{json.dumps(frontmatter, ensure_ascii=False)}\n---\n\n"

    @staticmethod
    def tag_keys(content: str):
        if not content.startswith("---"):
            return {}, content
        end_index = content.find("---", 3)
        if end_index == -1:
            return {}, content
        frontmatter_block = content[3:end_index].strip()
        body = content[end_index + 3:].strip()
        try:
            data = json.loads(frontmatter_block)
            tags = {k: v for k, v in data.items()
                    if k not in ("dg-publish", "permalink", "dg-note-properties")}
        except (json.JSONDecodeError, ValueError):
            tags = {}
            for line in frontmatter_block.split("\n"):
                if ":" in line:
                    key, _, raw_value = line.partition(":")
                    key = key.strip()
                    if key != "dg-publish":
                        tags[key] = raw_value.strip().lower() == "true"
        return tags, body

    @staticmethod
    def get_dg_tags(tags_arg: str) -> List[str]:
        return [tag.strip() for tag in tags_arg.split(",") if tag.strip()]

    def _note_url(self, note_name: str) -> str:
        user = urllib.parse.quote(self._cfg("username").strip(), safe="")
        repo = urllib.parse.quote(self._cfg("repo_name").strip(), safe="")
        note = urllib.parse.quote(note_name, safe="")
        return f"https://{user}.github.io/{repo}/{note}/"

    async def _note_form(self, message, text: str, note_name: str) -> None:
        url = self._note_url(note_name)
        rows = [[f'<a href="{html.escape(url, quote=True)}">'
                 f"{html.escape(self._t('check_note'))}</a>"]]
        await self._send_form(message, text, rows, ttl=86400)

    @staticmethod
    def _document_name(reply) -> str:
        file_obj = getattr(reply, "file", None)
        name = getattr(file_obj, "name", None)
        if name:
            return str(name)
        document = getattr(reply, "document", None)
        for attribute in getattr(document, "attributes", []) or []:
            file_name = getattr(attribute, "file_name", None)
            if file_name:
                return str(file_name)
        return ""

    # ---------- commands ----------
    @command("dg",
             doc_ru="<Название> [тег1,тег2] — Опубликовать вашу заметку в веб (реплаем)",
             doc_en="<Name> [tag1,tag2] — Publish your note to the web (by reply)")
    async def cmd_dg(self, message):
        """<Name> [tag1,tag2] — Publish your note to the web (by reply)"""
        message = self._msg(message)
        if not self._configured():
            await self._answer(
                message, self._t("no_config").format(prefix=self._p()))
            return
        args = self._args_raw(message).split()
        if not args:
            await self._answer(
                message, self._t("no_args").format(prefix=self._p()))
            return
        note_name = args[0]
        extra_tags: Dict[str, bool] = {}
        if len(args) > 1:
            for tag in self.get_dg_tags(args[1]):
                extra_tags[tag] = True
        reply = None
        if getattr(message, "is_reply", False):
            try:
                reply = await message.get_reply_message()
            except Exception:
                reply = None
        if not reply:
            await self._answer(message, self._t("no_reply"))
            return
        if getattr(reply, "document", None):
            file_name = self._document_name(reply)
            if not (file_name.endswith(".txt") or file_name.endswith(".md")):
                await self._answer(message, self._t("unsupported_file"))
                return
            note_name = re.sub(r"\.(txt|md)$", "", file_name)
            file_bytes = await reply.download_media(bytes)
            md_content = file_bytes.decode("utf-8")
        else:
            raw_text = getattr(reply, "text", None) or ""
            md_content = self.html_to_md(self.dg_custom_filters(raw_text))
        full_content = self.create_note(note_name, extra_tags) + md_content
        file_path = f"{self.notes_path}/{note_name}.md"
        try:
            success, was_existing = await self.gh_push(
                file_path, full_content, self._t("upd_note"))
        except RuntimeError:
            await self._answer(message, self._t("no_aiohttp"))
            return
        if success:
            try:
                await self.dg_settings()
            except Exception:
                logger.warning("%s: dg_settings failed", self.name)
            key = "updated" if was_existing else "published"
            await self._note_form(
                message,
                self._t(key).format(name=html.escape(note_name)),
                note_name)
        else:
            await self._answer(message, self._t("push_error"))

    @command("dgc",
             doc_ru="<Название> <тег1,тег2> — Управление статусом dg-тегов",
             doc_en="<Name> <tag1,tag2> — Managing status of dg-tags")
    async def cmd_dgc(self, message):
        """<Name> <tag1,tag2> — Managing status of dg-tags"""
        message = self._msg(message)
        if not self._configured():
            await self._answer(
                message, self._t("no_config").format(prefix=self._p()))
            return
        args = self._args_raw(message).split()
        if len(args) < 2:
            await self._answer(
                message, self._t("no_args").format(prefix=self._p()))
            return
        note_name = args[0]
        tags_to_disable = self.get_dg_tags(args[1])
        file_path = f"{self.notes_path}/{note_name}.md"
        try:
            existing = await self.gh_get_file(file_path)
        except RuntimeError:
            await self._answer(message, self._t("no_aiohttp"))
            return
        if not existing:
            await self._answer(
                message,
                self._t("not_found").format(name=html.escape(note_name)))
            return
        raw_content = base64.b64decode(
            existing["content"].replace("\n", "")).decode("utf-8")
        current_tags, body = self.tag_keys(raw_content)
        for tag in tags_to_disable:
            if tag != "dg-publish":
                current_tags[tag] = False
        full_content = self.create_note(note_name, current_tags) + body
        try:
            success, _ = await self.gh_push(
                file_path, full_content, self._t("upd_note"))
        except RuntimeError:
            await self._answer(message, self._t("no_aiohttp"))
            return
        if success:
            await self._note_form(
                message,
                self._t("tags_updated").format(name=html.escape(note_name)),
                note_name)
        else:
            await self._answer(message, self._t("push_error"))

    @command("guide",
             doc_ru="Гайд для работы с модулем",
             doc_en="Getting started guide for the module")
    async def cmd_guide(self, message):
        """Getting started guide for the module"""
        await self._answer(self._msg(message), self._t("guide"))
