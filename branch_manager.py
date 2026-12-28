# meta pic: https://r2.fakecrime.bio/uploads/60d09d47-5f96-40d0-95cf-d8af02de56a0.jpg
# meta banner: https://r2.fakecrime.bio/uploads/60d09d47-5f96-40d0-95cf-d8af02de56a0.jpg
# meta developer: @H_SunMods && ported to mcub by @rootslop

# name: BranchManager
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.0.2
# description: Управление ветками и репозиториями юзербота (нативный порт под MCUB)
"""
BranchManager — нативный MCUB-fork порт модуля @H_SunMods.

Панель переключения репозитория/ветки юзербота: список репозиториев
и веток хранится в db модуля, переключение делается git-командами
(stash, remote set-url, fetch, checkout, pull) в каталоге юзербота
(конфиг repo_path, пустой = текущий каталог процесса), затем
запрашивается рестарт ядра, если MCUB его предоставляет; иначе модуль
честно просит перезапустить вручную. Кнопки панели доступны только
владельцу. Добавление репозитория — командой, т.к. inline-input
Hikka в rich-формах MCUB нет.

Команды (префикс свой, динамический):
  branchmanager [add <ссылка.git>] — панель управления версиями
  bm [add <ссылка.git>]            — то же самое (алиас оригинала)

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import os
import re
from typing import Any, Dict, Optional, Tuple

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import ConfigValue, ModuleConfig, String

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
        "panel_msg": ("<b>Current repository:</b> <code>{repo_name}</code>\n"
                      "<b>Current branch:</b> <code>{branch}</code>\n"
                      "<b>Link:</b> <code>{link}</code>"),
        "warning_msg": (f"<b>{EMOJI['warning']}</b> <b>Warning</b>\n"
                        "This module allows you to switch branch of your userbot.\n"
                        "Incorrect branch selection <u>may lead to breakage and other risks</u>.\n"
                        "Clicking the button below, you confirm that you <u>accept all risks and understood the purpose for which you are using this module</u>."),
        "choose_repo": "Choose a repository to switch",
        "choose_branch": "Choose a branch for <code>{repo_name}</code>",
        "repo_added": f"{EMOJI['check']} <code>{{repo_name}}</code> added",
        "repo_not_found": f"{EMOJI['error']} Repository not found",
        "switch_success": (f"{EMOJI['check']} You have successfully switched to "
                           "<code>{branch}</code> branch on "
                           "<code>{repo_name}</code> repository"),
        "restart_manual": "\nRestart the userbot manually to apply it.",
        "add_repo_button": "Add branch",
        "add_repo_input": "Paste the repository link in .git format: <code>{prefix}branchmanager add https://github.com/owner/repo.git</code>",
        "repo_list_button": "List branches",
        "close_button": "Close",
        "back_button": "Back",
        "understand_button": "I understood",
        "owner_only": "Only the owner can use this panel",
        "git_error": f"{EMOJI['error']} <b>Git error:</b> <code>{{}}</code>",
    },
    "ru": {
        "panel_msg": ("<b>Нынешний репозиторий:</b> <code>{repo_name}</code>\n"
                      "<b>Нынешняя ветка:</b> <code>{branch}</code>\n"
                      "<b>Ссылка:</b> <code>{link}</code>"),
        "warning_msg": (f"<b>{EMOJI['warning']}</b> <b>Предупреждение</b>\n"
                        "Этот модуль позволяет переключать ветку вашего юзербота.\n"
                        "Неверный выбор ветки <u>может привести к поломке и другим рискам</u>.\n"
                        "Нажимая на кнопку ниже, вы подтверждаете, что <u>принимаете все риски и понимаете, в каких целях вы используете данный модуль</u>."),
        "choose_repo": "Выберите репозиторий для перехода на него",
        "choose_branch": "Выберите ветку для <code>{repo_name}</code>",
        "repo_added": f"{EMOJI['check']} <code>{{repo_name}}</code> добавлен",
        "repo_not_found": f"{EMOJI['error']} Репозиторий не найден",
        "switch_success": (f"{EMOJI['check']} Вы успешно перешли на ветку "
                           "<code>{branch}</code> репозитория "
                           "<code>{repo_name}</code>"),
        "restart_manual": "\nПерезапусти юзербот вручную, чтобы применить.",
        "add_repo_button": "Добавить ветку",
        "add_repo_input": "Вставьте ссылку на репозиторий в формате .git: <code>{prefix}branchmanager add https://github.com/owner/repo.git</code>",
        "repo_list_button": "Список веток",
        "close_button": "Закрыть",
        "back_button": "Назад",
        "understand_button": "Я понимаю",
        "owner_only": "Панель доступна только владельцу",
        "git_error": f"{EMOJI['error']} <b>Ошибка git:</b> <code>{{}}</code>",
    },
}

_REPO_LINK_RE = re.compile(
    r"^(https://[\w.-]+(?::\d+)?/[\w./~%+-]+|git@[\w.-]+:[\w./~%+-]+)$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][\w./-]*$")


class BranchManager(ModuleBase):
    name = "BranchManager"
    version = "1.0.1"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Модуль для управления версиями вашего юзербота",
        "en": "Module for management of your userbot versions",
    }

    config = ModuleConfig(
        ConfigValue(
            "default_repo", "ZetGoHack/Heroku",
            description="Репозиторий по умолчанию / default repo",
            validator=String(),
        ),
        ConfigValue(
            "default_link", "https://github.com/ZetGoHack/Heroku.git",
            description="Ссылка на репозиторий по умолчанию / default repo link",
            validator=String(),
        ),
        ConfigValue(
            "default_branches", "master,args,beta,dev,kuri",
            description="Ветки репозитория по умолчанию через запятую / default branches, comma-separated",
            validator=String(),
        ),
        ConfigValue(
            "repo_path", "",
            description="Каталог git-репозитория юзербота (пустой = текущий каталог процесса)",
            validator=String(),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_branchmanager": "[add <ссылка.git>] — Открыть панель управления версиями",
            "cmd_bm": "[add <ссылка.git>] — Открыть панель управления версиями (алиас)",
        },
        "en": {
            "cmd_branchmanager": "[add <link.git>] — Open version control panel",
            "cmd_bm": "[add <link.git>] — Open version control panel (alias)",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.default_branch = "master"
        self._repositories: Dict[str, Any] = {}
        self._current_repo = ""
        self._user_see_msg = False
        self._owner_id = 0

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        repos = await self._db_get_json("repositories", {})
        self._repositories = repos if isinstance(repos, dict) else {}
        meta = await self._db_get_json("meta", {})
        if isinstance(meta, dict):
            self._current_repo = str(meta.get("current_repo") or "")
            self._user_see_msg = bool(meta.get("user_see_msg"))
        if not self._repositories:
            self._repositories = {
                self._cfg("default_repo", "ZetGoHack/Heroku"): {
                    "link": self._cfg(
                        "default_link", "https://github.com/ZetGoHack/Heroku.git"),
                    "branches": self._default_branches(),
                    "current_branch": self.default_branch,
                }
            }
            await self._save_repos()
        if not self._current_repo:
            self._current_repo = self._cfg("default_repo", "ZetGoHack/Heroku")
            await self._save_meta()
        try:
            me = await self.client.get_me()
            self._owner_id = getattr(me, "id", 0) or 0
        except Exception:
            pass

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
                "включить", "понимаю", "understood", "continue",
                "confirm", "save", "apply", "enable")):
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

    @staticmethod
    def _caller_id_of(call) -> int:
        user = getattr(call, "from_user", None)
        if user is None:
            for attr in ("_call", "_query", "callback_query", "event", "query"):
                raw = getattr(call, attr, None)
                if raw is not None:
                    user = getattr(raw, "from_user", None)
                    if user is not None:
                        break
        if isinstance(user, int):
            return user
        if isinstance(user, dict):
            return int(user.get("id", 0) or 0)
        uid = getattr(user, "id", None) if user is not None else None
        if not uid:
            uid = getattr(call, "user_id", None) or getattr(call, "sender_id", None)
        try:
            return int(uid or 0)
        except (TypeError, ValueError):
            return 0

    async def _require_owner(self, call) -> bool:
        if not self._owner_id:
            try:
                me = await self.client.get_me()
                self._owner_id = getattr(me, "id", 0) or 0
            except Exception:
                pass
        uid = self._caller_id_of(call)
        if self._owner_id and uid and uid != self._owner_id:
            await self._answer_call(call, self._t("owner_only"), alert=True)
            return False
        return True

    # ---------- state ----------
    def _default_branches(self):
        raw = self._cfg("default_branches", "master,args,beta,dev,kuri")
        return [b.strip() for b in raw.split(",") if b.strip()]

    async def _save_repos(self) -> None:
        await self._db_set_json("repositories", self._repositories)

    async def _save_meta(self) -> None:
        await self._db_set_json("meta", {
            "current_repo": self._current_repo,
            "user_see_msg": self._user_see_msg,
        })

    def get_repos_db(self) -> Tuple[str, str, str]:
        current = self._current_repo or self._cfg("default_repo", "ZetGoHack/Heroku")
        repo_data = self._repositories.get(current, {})
        return (
            current,
            repo_data.get("current_branch", self.default_branch),
            repo_data.get("link", self._cfg(
                "default_link", "https://github.com/ZetGoHack/Heroku.git")),
        )

    def _panel_text(self) -> str:
        repo_name, branch, link = self.get_repos_db()
        return self._t("panel_msg").format(
            repo_name=html.escape(str(repo_name)),
            branch=html.escape(str(branch)),
            link=html.escape(str(link)),
        )

    def main_panel(self):
        return [
            [{"text": self._t("add_repo_button"),
              "callback": self._cb_add_help}],
            [{"text": self._t("repo_list_button"),
              "callback": self._cb_branch_list}],
            [{"text": self._t("close_button"),
              "callback": self._cb_close}],
        ]

    # ---------- git ----------
    async def git_handler(self, *args: str) -> Tuple[str, str]:
        """git без shell: аргументы списком, ссылка/ветка валидируются выше."""
        cwd = self._cfg("repo_path", "").strip() or None
        try:
            process = await asyncio.create_subprocess_exec(
                "git", *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0",
                     "GIT_ASKPASS": "echo"},
            )
            stdout, stderr = await process.communicate()
        except Exception as e:
            return "", str(e)
        return (stdout.decode(errors="replace").strip(),
                stderr.decode(errors="replace").strip())

    @staticmethod
    def owner_and_repo(repo_link: str) -> str:
        clean = repo_link.rstrip("/")
        if clean.endswith(".git"):
            clean = clean[:-4]
        return "/".join(clean.replace(":", "/").split("/")[-2:])

    async def sw_repo(self, repo_link: str) -> None:
        await self.git_handler("stash")
        await self.git_handler("remote", "set-url", "origin", repo_link)
        await self.git_handler("fetch")

    async def fetch_branches(self, repo_link: str) -> Optional[str]:
        """Добавить репозиторий по ссылке. Возвращает имя или None."""
        repo_link = (repo_link or "").strip()
        if not repo_link or not _REPO_LINK_RE.match(repo_link):
            return None
        repo_name = self.owner_and_repo(repo_link)
        output, _ = await self.git_handler("ls-remote", "--heads", repo_link)
        branches = [
            line.split("refs/heads/")[-1].strip()
            for line in output.splitlines()
            if "refs/heads/" in line
        ]
        branches = [b for b in branches if _BRANCH_RE.match(b)]
        if not branches:
            return None
        self._repositories[repo_name] = {
            "link": repo_link,
            "branches": branches,
            "current_branch": branches[0],
        }
        await self._save_repos()
        return repo_name

    async def _restart(self) -> bool:
        for owner in (getattr(self, "kernel", None), self):
            for attr in ("restart", "restart_userbot", "reload"):
                fn = getattr(owner, attr, None)
                if callable(fn):
                    try:
                        result = fn()
                        if asyncio.iscoroutine(result):
                            await result
                        return True
                    except Exception:
                        return False
        return False

    # ---------- callbacks ----------
    async def _cb_close(self, call):
        if not await self._require_owner(call):
            return
        await self._answer_call(call)
        try:
            await call.delete()
        except Exception:
            await self._edit_call(call, f"{EMOJI['error']} <b>Closed.</b>")

    async def _cb_understand(self, call):
        if not await self._require_owner(call):
            return
        self._user_see_msg = True
        await self._save_meta()
        await self._answer_call(call)
        try:
            await call.delete()
        except Exception:
            await self._edit_call(call, self._panel_text(), self.main_panel())

    async def _cb_add_help(self, call):
        if not await self._require_owner(call):
            return
        await self._edit_call(
            call,
            self._t("add_repo_input").format(prefix=self._p()),
            [[{"text": self._t("back_button"),
               "callback": self._cb_upd_main_info}]])

    async def _cb_branch_list(self, call):
        if not await self._require_owner(call):
            return
        btns = [[{"text": repo_name, "callback": self._cb_sw_branch,
                  "args": (repo_name,)}]
                for repo_name in self._repositories]
        btns.append([{"text": self._t("back_button"),
                      "callback": self._cb_upd_main_info}])
        await self._edit_call(call, self._t("choose_repo"), btns)

    async def _cb_sw_branch(self, call, repo_name: str):
        if not await self._require_owner(call):
            return
        branches = self._repositories.get(repo_name, {}).get("branches", [])
        btns = [[{"text": branch, "callback": self._cb_sw_new_repo,
                  "args": (repo_name, branch)}]
                for branch in branches if _BRANCH_RE.match(str(branch))]
        btns.append([{"text": self._t("back_button"),
                      "callback": self._cb_branch_list}])
        await self._edit_call(
            call,
            self._t("choose_branch").format(
                repo_name=html.escape(str(repo_name))),
            btns)

    async def _cb_sw_new_repo(self, call, repo_name: str, branch: str):
        if not await self._require_owner(call):
            return
        repo_data = self._repositories.get(repo_name)
        if repo_data is None or not _BRANCH_RE.match(str(branch)):
            await self._edit_call(call, self._t("repo_not_found"),
                                  self.main_panel())
            return
        link = str(repo_data.get("link") or "")
        if not _REPO_LINK_RE.match(link):
            await self._edit_call(call, self._t("repo_not_found"),
                                  self.main_panel())
            return
        await self._answer_call(call, f"git checkout {branch}…")
        await self.sw_repo(link)
        await self.git_handler("fetch")
        _, err = await self.git_handler("checkout", branch)
        if err and "error" in err.lower():
            await self._edit_call(
                call, self._t("git_error").format(html.escape(err[:500])),
                self.main_panel())
            return
        await self.git_handler("pull")

        repo_data["current_branch"] = branch
        self._repositories[repo_name] = repo_data
        self._current_repo = repo_name
        await self._save_repos()
        await self._save_meta()

        text = self._t("switch_success").format(
            branch=html.escape(str(branch)),
            repo_name=html.escape(str(repo_name)))
        restarted = await self._restart()
        if not restarted:
            text += self._t("restart_manual")
        await self._edit_call(call, text)

    async def _cb_upd_main_info(self, call):
        if not await self._require_owner(call):
            return
        await self._edit_call(call, self._panel_text(), self.main_panel())

    # ---------- commands ----------
    async def _panel_cmd(self, message) -> None:
        args = self._args_raw(message).strip()
        if args:
            parts = args.split(maxsplit=1)
            link = parts[1].strip() if parts[0].lower() == "add" and len(parts) > 1 else args
            repo_name = await self.fetch_branches(link)
            if repo_name:
                await self._send_form(
                    message,
                    self._t("repo_added").format(
                        repo_name=html.escape(repo_name)),
                    self.main_panel(), ttl=86400)
            else:
                await self._send_form(
                    message, self._t("repo_not_found"),
                    self.main_panel(), ttl=86400)
            return
        if not self._user_see_msg:
            await self._send_form(
                message, self._t("warning_msg"),
                [[{"text": self._t("understand_button"),
                   "callback": self._cb_understand}]],
                ttl=86400)
            return
        await self._send_form(message, self._panel_text(),
                              self.main_panel(), ttl=86400)

    @command("branchmanager",
             doc_ru="[add <ссылка.git>] — Открыть панель управления версиями",
             doc_en="[add <link.git>] — Open version control panel")
    async def cmd_branchmanager(self, message):
        """[add <link.git>] — Open version control panel"""
        await self._panel_cmd(self._msg(message))

    @command("bm",
             doc_ru="[add <ссылка.git>] — Открыть панель управления версиями (алиас)",
             doc_en="[add <link.git>] — Open version control panel (alias)")
    async def cmd_bm(self, message):
        """[add <link.git>] — Open version control panel (alias)"""
        await self._panel_cmd(self._msg(message))
