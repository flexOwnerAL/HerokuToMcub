# meta developer: @SenkoGuardianModules && ported to mcub by @rootslop

# name: MailChats
# author: @SenkoGuardianModules && ported to mcub by @rootslop
# version: 1.0.2
# description: Массовая рассылка сообщений по чатам и темам, все типы сообщений (нативный порт под MCUB)
"""
MailChats — нативный MCUB-fork порт модуля @SenkoGuardianModules.

Массовая рассылка: список чатов/тем (вручную, по ID/username/ссылке,
несколько за раз, бэкап/загрузка .txt), список сообщений ответом
(текст/фото/видео/стикер/файл), циклы с рандомными паузами между
чатами, сообщениями и кругами, безопасный режим (лимит чатов за круг
и большие паузы), случайное сообщение на чат, уведомления продавцу,
автоудаление ответов модуля. Логика рассылки оригинала сохранена
полностью, включая ретраи при FloodWait/SlowMode и пропуск чата при
ошибке прав. Кнопок и проверки подписки в оригинале не было.
Состояние (чаты/сообщения/продавец) хранится в db модуля (JSON).

Команды (префикс свой, динамический):
  mail_help, add_chat, remove_chat, clear_chats, list_chats,
  add_msg, remove_msg, clear_msgs, list_msgs, set_seller,
  mail_status, start_mail, stop_mail, dump_chats, load_chats

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import ast
import asyncio
import html
import io
import json
import logging
import random
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from telethon import errors
from telethon.tl import types as tl_types
from telethon.utils import get_display_name, get_peer_id

from core.lib.loader.module_base import ModuleBase, command
from core.lib.loader.module_config import Choice, ConfigValue, ModuleConfig

logger = logging.getLogger(__name__)


def _ce(emoji_id: str, char: str) -> str:
    return f'<a href="tg://emoji?id={emoji_id}">{char}</a>'


# Премиум-эмодзи Material Expressive, реальные ID (href-форма).
_CHECK = _ce("5118861066981344121", "✅")
_ERROR = _ce("5352826511328061481", "✖️")
_WARNING = _ce("5348171325124943057", "🔺")
_SEND = _ce("5350454607048913749", "➡️")
_FILE = _ce("5352957447701047124", "📝")
_FOLDER = _ce("5352954217885639975", "💭")
_CLOCK = _ce("5418384076090420168", "⏳")
_GREEN = _ce("5280654855843646320", "🟢")

_TEXTS: Dict[str, Dict[str, str]] = {
    "ru": {
        "help": """<blockquote expandable>
<b>{file} Инструкция по настройке рассылки:</b>

<b>Шаг 1: Добавьте чаты для рассылки</b>
• <b>Вручную:</b> Перейдите в нужный чат и напишите <code>{p}add_chat</code>.
• <b>По ссылке/ID:</b> <code>{p}add_chat @username https://t.me/channel/123</code>

<b>Бэкап и восстановление списка:</b>
• <code>{p}dump_chats</code> — <b>Бэкап.</b> Модуль выгрузит в файл только те чаты, что уже есть в списке рассылки.
• <code>{p}load_chats</code> — <b>Загрузка.</b> Ответьте этой командой на полученный файл, чтобы добавить чаты в рассылку.

<b>Шаг 2: Добавьте сообщения</b>
• Ответьте на любое сообщение (текст, фото, видео) командой <code>{p}add_msg</code>.
• Можно добавить несколько сообщений для рассылки.

<b>Шаг 3: Проверьте списки</b>
• <code>{p}list_chats</code> — посмотреть список чатов. Если их больше 50, отправит файлом.
• <code>{p}list_msgs</code> — посмотреть список сообщений.

<b>Шаг 4: Тонкая настройка (по желанию)</b>
Откройте конфиг командой <code>{p}fcfg MailChats</code>. Вот что значат основные параметры:

<b>-- Режимы работы --</b>
• <code>safe_mode</code>: <b>Безопасный режим.</b> Если включить, рассылка будет идти медленнее и только в группы/каналы, чтобы снизить риск спам-блока.
• <code>randomize_messages</code>: <b>Случайные сообщения.</b> Если включить, в каждый чат будет отправляться только ОДНО случайное сообщение из вашего списка. Если выключить — отправляются ВСЕ по порядку.

<b>-- Настройка пауз (формат: <code>min,max</code> секунд) --</b>
• <code>chats_interval</code>: Пауза между отправкой в <b>разные чаты</b> (обычный режим). Пример: <code>2,5</code>.
• <code>message_interval</code>: Пауза между отправкой <b>нескольких сообщений</b> в ОДИН чат (обычный режим).
• <code>safe_chats_interval</code>: Пауза между чатами в <b>безопасном режиме</b> (больше для безопасности).
• <code>safe_message_interval</code>: Пауза между сообщениями в <b>безопасном режиме</b>.
• <code>safe_cycle_interval</code>: Пауза между <b>кругами рассылки</b> в безопасном режиме (например <code>180,300</code> = 3-5 минут).

<b>-- Прочее --</b>
• <code>delete_replies_delay</code>: Через сколько секунд удалять ответы модуля (например, "Чат добавлен"). Поставьте <code>0</code>, чтобы не удалять.
• <code>max_chats_safe</code>: Сколько максимум чатов обрабатывать за один круг в <b>безопасном режиме</b>.

<b>Шаг 5: Запустите рассылку</b>
• Используйте команду <code>{p}start_mail &lt;время&gt; &lt;пауза&gt;</code>
• <b>Пример:</b> <code>{p}start_mail 3600 180-300</code>
  <i>(Это запустит рассылку на 1 час (3600 сек) с паузой между кругами от 3 до 5 минут).</i>

<b>Другие команды:</b>
• <code>{p}stop_mail</code> — остановить рассылку.
• <code>{p}mail_status</code> — проверить, сколько времени осталось.
• <code>{p}remove_chat &lt;номер&gt;</code> — удалить чат из списка.
• <code>{p}remove_msg &lt;номер&gt;</code> — удалить сообщение.
• <code>{p}clear_chats</code> / <code>{p}clear_msgs</code> - полная очистка списков.
</blockquote>""",
        "error_getting_entity": f"{_WARNING} Не удалось получить информацию о чате/сущности: {{error}}",
        "invalid_arguments": f"{_WARNING} Неверные аргументы.",
        "chats_empty": f"{_WARNING} Сначала добавьте чаты.",
        "messages_empty": f"{_WARNING} Сначала добавьте сообщения.",
        "already_running": f"{_WARNING} Рассылка уже запущена.",
        "started_mailing": f"{_CHECK} Рассылка запущена на {{duration}} секунд.",
        "stopped_mailing": f"{_CHECK} Рассылка остановлена.",
        "not_running": f"{_WARNING} Рассылка не активна.",
        "chat_removed": f"{_CHECK} #{{num}} '{{name}}' удален из списка рассылки.",
        "invalid_chat_selection": f"{_ERROR} Неверный номер чата.",
        "chats_cleared": f"{_CHECK} Все чаты удалены из списка.",
        "messages_cleared": f"{_CHECK} Список сообщений очищен.",
        "no_chats": f"{_FOLDER} Список чатов пуст.",
        "no_messages": f"{_WARNING} Ответьте на сообщение, чтобы добавить его в список. Список сообщений пуст.",
        "reply_to_add": f"{_WARNING} Ответьте на сообщение, чтобы добавить его в список.",
        "message_added": f"{_CHECK} Сообщение добавлено (Snippet: {{snippet}}).",
        "message_removed": f"{_CHECK} Сообщение №{{num}} удалено (Snippet: {{snippet}}).",
        "invalid_message_number": f"{_WARNING} Укажите корректный номер сообщения.",
        "seller_set": f"{_CHECK} Установлен чат продавца: {{name}} (<code>{{id}}</code>)",
        "seller_no_args": f"{_WARNING} Укажите ID чата, username, ссылку или 'me'.",
        "duration_invalid": f"{_WARNING} Использование: {{p}}start_mail &lt;время_сек&gt; &lt;интервал_цикла_от-до_сек&gt;. Укажите целое число для времени и интервал между циклами (например: 45-70).",
        "mailing_complete": f"{_CHECK} Рассылка завершена!",
        "mailing_empty_stop": "Рассылка остановлена: список чатов или сообщений пуст.",
        "mailing_critical": f"{_ERROR} Критическая ошибка: {{error}}",
        "final_report": "{{status}} (Отправлено: {{sent}})",
        "seller_notification": f"{_SEND} Уведомление: {{report}}",
        "processing_entity": f"{_CLOCK} Обработка сущности...",
        "add_chat_summary_title": "<b>Результаты добавления чатов:</b>\n\n",
        "add_chat_success_header": f"<b>{_CHECK} Добавлено:</b>\n",
        "add_chat_already_exists_header": f"<b>{_WARNING} Уже существуют:</b>\n",
        "add_chat_errors_header": f"<b>{_ERROR} Ошибки:</b>\n",
        "add_chat_added_count": f"<b>{_CHECK} Добавлено:</b> {{count}}\n",
        "add_chat_exists_count": f"<b>{_WARNING} Уже существуют:</b> {{count}}\n",
        "add_chat_errors_count": f"<b>{_ERROR} Ошибки:</b> {{count}}\n",
        "no_valid_chats_provided": f"{_WARNING} Не предоставлено валидных идентификаторов чатов или произошли ошибки при их обработке.",
        "list_chats_header": "Список чатов для рассылки:",
        "list_chats_file": f"{_FILE} <b>Список чатов слишком большой, отправляю файлом...</b>",
        "list_chats_caption": f"{_CHECK} <b>Список из {{count}} чатов.</b>",
        "list_msgs_header": "<b>Список сообщений для рассылки:</b>\n\n",
        "topic": "Тема",
        "photo": "[Фото]",
        "video": "[Видео]",
        "sticker": "[Стикер: {alt}]",
        "media": "[Медиа/Файл]",
        "status": (f"{_SEND} <b>Статус рассылки:</b> Активна {_CHECK}\n"
                   f"{_CLOCK} <b>Прошло:</b> {{elapsed}}\n"
                   f"{_CLOCK} <b>Осталось:</b> {{remaining}}\n"
                   f"{_FILE} <b>Отправлено сообщений:</b> {{sent}}\n"
                   f"{_GREEN} <b>Цикл:</b> {{processed}} чатов обработано"),
        "dump_processing": f"{_CLOCK} <b>Экспорт списка рассылки...</b>",
        "dump_empty": f"{_WARNING} <b>Список чатов для рассылки пуст.</b>",
        "dump_caption": (f"{_CHECK} <b>Экспортировано {{count}} чатов из списка рассылки.</b>\n\n"
                         "Используйте <code>{p}load_chats</code> в ответе на этот файл, чтобы импортировать их."),
        "dump_done": f"{_CHECK} <b>Экспорт завершен!</b>",
        "load_no_reply": f"{_WARNING} <b>Ответьте на .txt файл с ID чатов.</b>",
        "load_not_txt": f"{_WARNING} <b>Файл должен быть в формате .txt</b>",
        "load_processing": f"{_CLOCK} <b>Начинаю загрузку чатов из файла...</b>",
        "load_empty": f"{_WARNING} <b>Файл пуст или не содержит идентификаторов чатов.</b>",
        "load_progress": f"{_CLOCK} <b>Обработано {{done}}/{{total}}...</b>",
        "load_done": f"{_CHECK} <b>Загрузка завершена!</b>\n\n",
        "load_added": "<b>Добавлено новых чатов:</b> {count}\n",
        "load_exists": "<b>Уже были в списке:</b> {count}\n",
        "load_failed": "<b>Не удалось найти:</b> {count}\n",
    },
    "en": {
        "help": """<blockquote expandable>
<b>{file} Mailing setup guide:</b>

<b>Step 1: Add chats for mailing</b>
• <b>Manually:</b> Go to the chat and type <code>{p}add_chat</code>.
• <b>By link/ID:</b> <code>{p}add_chat @username https://t.me/channel/123</code>

<b>Backup and restore:</b>
• <code>{p}dump_chats</code> — <b>Backup.</b> Exports only the chats already in the mailing list to a file.
• <code>{p}load_chats</code> — <b>Load.</b> Reply to the received file with this command to add chats.

<b>Step 2: Add messages</b>
• Reply to any message (text, photo, video) with <code>{p}add_msg</code>.
• You can add several messages.

<b>Step 3: Check the lists</b>
• <code>{p}list_chats</code> — chat list. Over 50 chats it is sent as a file.
• <code>{p}list_msgs</code> — message list.

<b>Step 4: Fine tuning (optional)</b>
Open config with <code>{p}fcfg MailChats</code>:

<b>-- Modes --</b>
• <code>safe_mode</code>: <b>Safe mode.</b> Slower mailing, groups/channels only, lower spam-block risk.
• <code>randomize_messages</code>: <b>Random messages.</b> One random message per chat per cycle; off — all messages in order.

<b>-- Pauses (format: <code>min,max</code> seconds) --</b>
• <code>chats_interval</code>: Pause between <b>different chats</b> (normal mode). Example: <code>2,5</code>.
• <code>message_interval</code>: Pause between <b>several messages</b> in ONE chat (normal mode).
• <code>safe_chats_interval</code>: Pause between chats in <b>safe mode</b>.
• <code>safe_message_interval</code>: Pause between messages in <b>safe mode</b>.
• <code>safe_cycle_interval</code>: Pause between <b>mailing cycles</b> in safe mode (e.g. <code>180,300</code> = 3-5 minutes).

<b>-- Other --</b>
• <code>delete_replies_delay</code>: Seconds before module replies are deleted. <code>0</code> — never delete.
• <code>max_chats_safe</code>: Max chats per cycle in <b>safe mode</b>.

<b>Step 5: Start mailing</b>
• <code>{p}start_mail &lt;time&gt; &lt;pause&gt;</code>
• <b>Example:</b> <code>{p}start_mail 3600 180-300</code>
  <i>(1 hour of mailing with 3-5 minute pauses between cycles).</i>

<b>Other commands:</b>
• <code>{p}stop_mail</code> — stop mailing.
• <code>{p}mail_status</code> — time left.
• <code>{p}remove_chat &lt;number&gt;</code> — remove a chat.
• <code>{p}remove_msg &lt;number&gt;</code> — remove a message.
• <code>{p}clear_chats</code> / <code>{p}clear_msgs</code> - clear the lists.
</blockquote>""",
        "error_getting_entity": f"{_WARNING} Could not get chat/entity info: {{error}}",
        "invalid_arguments": f"{_WARNING} Invalid arguments.",
        "chats_empty": f"{_WARNING} Add chats first.",
        "messages_empty": f"{_WARNING} Add messages first.",
        "already_running": f"{_WARNING} Mailing is already running.",
        "started_mailing": f"{_CHECK} Mailing started for {{duration}} seconds.",
        "stopped_mailing": f"{_CHECK} Mailing stopped.",
        "not_running": f"{_WARNING} Mailing is not active.",
        "chat_removed": f"{_CHECK} #{{num}} '{{name}}' removed from the mailing list.",
        "invalid_chat_selection": f"{_ERROR} Invalid chat number.",
        "chats_cleared": f"{_CHECK} All chats removed from the list.",
        "messages_cleared": f"{_CHECK} Message list cleared.",
        "no_chats": f"{_FOLDER} Chat list is empty.",
        "no_messages": f"{_WARNING} Reply to a message to add it. Message list is empty.",
        "reply_to_add": f"{_WARNING} Reply to a message to add it to the list.",
        "message_added": f"{_CHECK} Message added (Snippet: {{snippet}}).",
        "message_removed": f"{_CHECK} Message #{{num}} removed (Snippet: {{snippet}}).",
        "invalid_message_number": f"{_WARNING} Specify a valid message number.",
        "seller_set": f"{_CHECK} Seller chat set: {{name}} (<code>{{id}}</code>)",
        "seller_no_args": f"{_WARNING} Specify a chat ID, username, link or 'me'.",
        "duration_invalid": f"{_WARNING} Usage: {{p}}start_mail &lt;time_sec&gt; &lt;cycle_interval_from-to_sec&gt;. Integer time and a cycle interval (e.g. 45-70).",
        "mailing_complete": f"{_CHECK} Mailing complete!",
        "mailing_empty_stop": "Mailing stopped: chat or message list is empty.",
        "mailing_critical": f"{_ERROR} Critical error: {{error}}",
        "final_report": "{{status}} (Sent: {{sent}})",
        "seller_notification": f"{_SEND} Notification: {{report}}",
        "processing_entity": f"{_CLOCK} Processing entity...",
        "add_chat_summary_title": "<b>Chat adding results:</b>\n\n",
        "add_chat_success_header": f"<b>{_CHECK} Added:</b>\n",
        "add_chat_already_exists_header": f"<b>{_WARNING} Already exist:</b>\n",
        "add_chat_errors_header": f"<b>{_ERROR} Errors:</b>\n",
        "add_chat_added_count": f"<b>{_CHECK} Added:</b> {{count}}\n",
        "add_chat_exists_count": f"<b>{_WARNING} Already exist:</b> {{count}}\n",
        "add_chat_errors_count": f"<b>{_ERROR} Errors:</b> {{count}}\n",
        "no_valid_chats_provided": f"{_WARNING} No valid chat identifiers provided or processing failed.",
        "list_chats_header": "Mailing chat list:",
        "list_chats_file": f"{_FILE} <b>Chat list is too large, sending as a file...</b>",
        "list_chats_caption": f"{_CHECK} <b>List of {{count}} chats.</b>",
        "list_msgs_header": "<b>Mailing message list:</b>\n\n",
        "topic": "Topic",
        "photo": "[Photo]",
        "video": "[Video]",
        "sticker": "[Sticker: {alt}]",
        "media": "[Media/File]",
        "status": (f"{_SEND} <b>Mailing status:</b> Active {_CHECK}\n"
                   f"{_CLOCK} <b>Elapsed:</b> {{elapsed}}\n"
                   f"{_CLOCK} <b>Remaining:</b> {{remaining}}\n"
                   f"{_FILE} <b>Messages sent:</b> {{sent}}\n"
                   f"{_GREEN} <b>Cycle:</b> {{processed}} chats processed"),
        "dump_processing": f"{_CLOCK} <b>Exporting mailing list...</b>",
        "dump_empty": f"{_WARNING} <b>Mailing chat list is empty.</b>",
        "dump_caption": (f"{_CHECK} <b>Exported {{count}} chats from the mailing list.</b>\n\n"
                         "Use <code>{p}load_chats</code> in reply to this file to import them."),
        "dump_done": f"{_CHECK} <b>Export complete!</b>",
        "load_no_reply": f"{_WARNING} <b>Reply to a .txt file with chat IDs.</b>",
        "load_not_txt": f"{_WARNING} <b>File must be .txt</b>",
        "load_processing": f"{_CLOCK} <b>Loading chats from file...</b>",
        "load_empty": f"{_WARNING} <b>File is empty or has no chat identifiers.</b>",
        "load_progress": f"{_CLOCK} <b>Processed {{done}}/{{total}}...</b>",
        "load_done": f"{_CHECK} <b>Loading complete!</b>\n\n",
        "load_added": "<b>New chats added:</b> {count}\n",
        "load_exists": "<b>Already in list:</b> {count}\n",
        "load_failed": "<b>Not found:</b> {count}\n",
    },
}


class ChatTarget:
    """Цель добавления: ссылка t.me/.../тема, ID, username или текущий чат."""

    def __init__(self, raw_input: str, context_message=None):
        self.raw = raw_input
        self.context = context_message
        self.entity_to_find: Any = raw_input
        self.topic_id: Optional[int] = None
        self._parse()

    def _parse(self) -> None:
        match = re.match(r"https://t\.me/(?:c/)?([\w\d_.-]+)/(\d+)", self.raw)
        if match:
            chat_identifier = match.group(1)
            if "/c/" in self.raw and chat_identifier.isdigit():
                self.entity_to_find = int(f"-100{chat_identifier}")
            else:
                self.entity_to_find = chat_identifier
            try:
                self.topic_id = int(match.group(2))
            except ValueError:
                pass
        elif self.context is not None:
            self.entity_to_find = self.context.chat_id
            if getattr(self.context, "is_topic_message", False):
                topic_id = getattr(self.context, "reply_to_top_id", None)
                if not topic_id:
                    reply_to = getattr(self.context, "reply_to", None)
                    topic_id = getattr(reply_to, "reply_to_top_id", None)
                self.topic_id = topic_id or self.context.id
        else:
            try:
                self.entity_to_find = int(self.raw)
            except ValueError:
                self.entity_to_find = self.raw


class MailChats(ModuleBase):
    name = "MailChats"
    version = "1.0.1"
    author = "@SenkoGuardianModules && ported to mcub by @rootslop"
    description = {
        "ru": "Массовая рассылка сообщений по чатам и темам, все типы сообщений",
        "en": "Mass mailing to chats and topics, all message types",
    }

    # Все значения строками; bool — Choice true/false, числа/интервалы
    # парсятся в _cfg_int/_validate_interval_tuple.
    config = ModuleConfig(
        ConfigValue(
            "safe_mode", "false",
            description="Безопасный режим: только группы/каналы, больше задержка, true/false",
            validator=Choice(choices=["true", "false"]),
        ),
        ConfigValue(
            "max_chats_safe", "10",
            description="Максимальное кол-во чатов за цикл в безопасном режиме",
        ),
        ConfigValue(
            "chats_interval", "2,5",
            description="Интервал между чатами (сек, от,до). Пример: 2,5",
        ),
        ConfigValue(
            "safe_chats_interval", "10,20",
            description="Интервал между чатами в БЕЗОПАСНОМ режиме (сек, от,до). Пример: 10,20",
        ),
        ConfigValue(
            "safe_cycle_interval", "180,300",
            description="Интервал между циклами в БЕЗОПАСНОМ режиме (сек, от,до). Пример: 180,300",
        ),
        ConfigValue(
            "safe_message_interval", "5,10",
            description="Интервал между сообщениями в 1 чат в БЕЗОПАСНОМ режиме (сек, от,до). Пример: 5,10",
        ),
        ConfigValue(
            "message_interval", "1,3",
            description="Интервал между сообщениями в 1 чат (сек, от,до). Пример: 1,3",
        ),
        ConfigValue(
            "delete_replies_delay", "5",
            description="Задержка автоудаления ответов команд (сек, 0 - не удалять)",
        ),
        ConfigValue(
            "randomize_messages", "false",
            description="Рандомизировать сообщения (1 случайное сообщение на чат за цикл), true/false",
            validator=Choice(choices=["true", "false"]),
        ),
    )

    _ui_texts = {
        "ru": {
            "cmd_mail_help": "Пошаговая инструкция по настройке рассылки",
            "cmd_add_chat": "[ID/username/ссылка ...] — добавить чат/тему (без аргументов — текущий, можно несколько)",
            "cmd_remove_chat": "<номер> — удалить чат/тему по номеру из списка",
            "cmd_clear_chats": "Очистить список чатов",
            "cmd_list_chats": "Показать список чатов/тем для рассылки",
            "cmd_add_msg": "Добавить сообщение (ответом на него)",
            "cmd_remove_msg": "<номер> — удалить сообщение по номеру",
            "cmd_clear_msgs": "Очистить список сообщений",
            "cmd_list_msgs": "Показать список сообщений для рассылки",
            "cmd_set_seller": "<ID/username/ссылка/me> — чат продавца для уведомлений",
            "cmd_mail_status": "Показать статус рассылки",
            "cmd_start_mail": "<время_сек> <интервал_цикла_от-до_сек> — запустить рассылку",
            "cmd_stop_mail": "Остановить рассылку",
            "cmd_dump_chats": "Выгрузить список чатов рассылки в .txt файл (бэкап)",
            "cmd_load_chats": "Загрузить чаты из .txt файла (ответом на файл)",
        },
        "en": {
            "cmd_mail_help": "Step-by-step mailing setup guide",
            "cmd_add_chat": "[ID/username/link ...] — add chat/topic (no args — current, several at once)",
            "cmd_remove_chat": "<number> — remove chat/topic by list number",
            "cmd_clear_chats": "Clear the chat list",
            "cmd_list_chats": "Show mailing chats/topics list",
            "cmd_add_msg": "Add a message (in reply to it)",
            "cmd_remove_msg": "<number> — remove a message by number",
            "cmd_clear_msgs": "Clear the message list",
            "cmd_list_msgs": "Show mailing messages list",
            "cmd_set_seller": "<ID/username/link/me> — seller chat for notifications",
            "cmd_mail_status": "Show mailing status",
            "cmd_start_mail": "<time_sec> <cycle_interval_from-to_sec> — start mailing",
            "cmd_stop_mail": "Stop mailing",
            "cmd_dump_chats": "Export mailing chat list to a .txt file (backup)",
            "cmd_load_chats": "Load chats from a .txt file (in reply to the file)",
        },
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    PERMISSION_ERRORS = {
        "ChatForbiddenError", "UserBannedInChannelError",
        "ChatWriteForbiddenError", "ChatAdminRequiredError", "UserBlocked",
        "TopicClosedError", "TopicEditedError", "ForumTopicDeletedError",
    }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # Кэш состояния; в db пишется JSON (см. _save_*).
        self.chats: Dict[Tuple[int, Optional[int]], str] = {}
        self.messages: List[Dict[str, Any]] = []
        self.mail_task: Optional[asyncio.Task] = None
        self.seller_chat_id: Optional[int] = None
        self.total_messages_sent = 0
        self.start_time: Optional[datetime] = None
        self.end_time: Optional[datetime] = None
        self.is_running = False
        self.lock = asyncio.Lock()
        self._current_cycle_start_time: Optional[datetime] = None
        self._processed_chats_in_cycle = 0
        self._delete_tasks: set = set()
        self._unloading = False

    # ---------- MCUB adapter ----------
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

    def _t(self, key: str, **kwargs: Any) -> str:
        table = _TEXTS.get(self._lang()) or {}
        text = table.get(key) or _TEXTS["ru"].get(key) or key
        if kwargs:
            try:
                return text.format(**kwargs)
            except Exception:
                return text
        return text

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

    def _args(self, event) -> List[str]:
        return self._args_raw(event).split()

    @staticmethod
    def _escape(text: Any) -> str:
        return html.escape(str(text))

    def _cfg(self, key: str, default: str = "") -> str:
        try:
            value = self.config.get(key)
        except Exception:
            value = None
        return default if value is None else str(value)

    def _cfg_flag(self, key: str, default: bool = False) -> bool:
        value = self._cfg(key, "true" if default else "false")
        return value.strip().lower() in ("true", "1", "yes", "on", "да")

    def _cfg_int(self, key: str, default: int) -> int:
        try:
            return int(float(str(self._cfg(key, str(default))).replace(",", ".")))
        except (TypeError, ValueError):
            return default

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

    # ---------- lifecycle / state ----------
    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        await self._load_data()

    async def on_unload(self) -> None:
        self._unloading = True
        self.is_running = False
        if self.mail_task and not self.mail_task.done():
            self.mail_task.cancel()
        for task in list(self._delete_tasks):
            task.cancel()
        await super().on_unload()

    async def _save_chats(self) -> None:
        data = [[cid, tid, name] for (cid, tid), name in self.chats.items()]
        await self._db_set_json("chats", data)

    async def _save_messages(self) -> None:
        await self._db_set_json("messages", self.messages)

    async def _save_seller(self) -> None:
        await self._db_set_json("seller_chat_id", {"id": self.seller_chat_id})

    async def _load_data(self) -> None:
        stored = await self._db_get_json("chats", [])
        chats: Dict[Tuple[int, Optional[int]], str] = {}
        if isinstance(stored, list):
            for item in stored:
                try:
                    if isinstance(item, (list, tuple)) and len(item) == 3:
                        cid, tid, name = item
                        chats[(int(cid), int(tid) if tid is not None else None)] = str(name)
                    else:  # legacy: список голых ID
                        chats[(int(item), None)] = f"Chat {item}"
                except Exception:
                    logger.warning("Could not migrate chat entry %r", item)
        elif isinstance(stored, dict):
            # legacy: {"(chat_id, topic_id)": name} / {"chat_id": name}
            for key, name in stored.items():
                try:
                    parsed = ast.literal_eval(str(key))
                    if isinstance(parsed, tuple) and len(parsed) == 2:
                        cid, tid = parsed
                        chats[(int(cid), int(tid) if tid is not None else None)] = str(name)
                    else:
                        chats[(int(key), None)] = str(name)
                except Exception:
                    try:
                        chats[(int(key), None)] = str(name)
                    except Exception:
                        logger.warning("Could not migrate chat key '%s'", key)
        self.chats = chats
        messages = await self._db_get_json("messages", [])
        self.messages = [m for m in messages if isinstance(m, dict)] \
            if isinstance(messages, list) else []
        seller = await self._db_get_json("seller_chat_id", {})
        seller_id = seller.get("id") if isinstance(seller, dict) else seller
        try:
            self.seller_chat_id = int(seller_id) if seller_id is not None else None
        except (TypeError, ValueError):
            self.seller_chat_id = None

    # ---------- ответы с автоудалением ----------
    async def _edit_or_reply(self, target, text: str,
                             delay: Optional[int] = None):
        if delay is None:
            delay = self._cfg_int("delete_replies_delay", 5)
        message = self._msg(target)
        processed = None
        try:
            processed = await message.edit(
                text, parse_mode="html", link_preview=False)
        except errors.MessageNotModifiedError:
            processed = message
        except Exception as e:
            logger.warning(
                "Edit failed (%s) for %s: %s. Sending new.",
                type(e).__name__, getattr(message, "id", "N/A"), e)
        if processed is None:
            chat_id = getattr(target, "chat_id", None) or getattr(
                message, "chat_id", None)
            if chat_id is None:
                return None
            try:
                processed = await self.client.send_message(
                    chat_id, text, parse_mode="html", link_preview=False)
            except Exception as e:
                logger.error("Edit/reply failed: %s", e)
                return None
        if delay and delay > 0:
            task = asyncio.create_task(
                self._delete_message_after_delay(processed, delay))
            self._delete_tasks.add(task)
            task.add_done_callback(self._delete_tasks.discard)
        return processed

    async def _delete_message_after_delay(self, message, delay: int) -> None:
        try:
            await asyncio.sleep(delay)
            if hasattr(message, "delete") and not getattr(message, "deleted", False):
                await message.delete()
        except asyncio.CancelledError:
            raise
        except errors.MessageDeleteForbiddenError:
            logger.warning("Нет прав на удаление сообщения %s.",
                           getattr(message, "id", "N/A"))
        except Exception as e:
            logger.warning("Ошибка удаления сообщения %s: %s",
                           getattr(message, "id", "N/A"), e)

    async def _find_chat(self, target: ChatTarget) -> Optional[dict]:
        try:
            entity = await self.client.get_entity(target.entity_to_find)
            chat_id = get_peer_id(entity)
            topic_id = target.topic_id if getattr(entity, "forum", False) else None
            display_name = get_display_name(entity)
            if topic_id:
                try:
                    topic_msg = await self.client.get_messages(entity, ids=topic_id)
                    if topic_msg and isinstance(
                            getattr(topic_msg, "action", None),
                            tl_types.MessageActionTopicCreate):
                        display_name += (
                            f" | {self._t('topic')}: '{topic_msg.action.title}'")
                    else:
                        display_name += f" | {self._t('topic')} ID: {topic_id}"
                except Exception:
                    display_name += f" | {self._t('topic')} ID: {topic_id}"
            return {"key": (chat_id, topic_id), "name": display_name}
        except Exception as e:
            logger.error("Не удалось найти чат '%s': %s", target.raw, e)
            return None

    def _sorted_chats(self, chats=None):
        items = (chats if chats is not None else self.chats).items()
        return sorted(items, key=lambda item: (item[1], item[0][0], item[0][1] or -1))

    # ---------- команды: справка и чаты ----------
    @command("mail_help",
             doc_ru="Пошаговая инструкция по настройке рассылки",
             doc_en="Step-by-step mailing setup guide")
    async def cmd_mail_help(self, event) -> None:
        await self._edit_or_reply(
            event, self._t("help", p=self._p(), file=_FILE), delay=240)

    @command("add_chat",
             doc_ru="[ID/username/ссылка ...] — добавить чат/тему (без аргументов — текущий, можно несколько)",
             doc_en="[ID/username/link ...] — add chat/topic (no args — current, several at once)")
    async def cmd_add_chat(self, event) -> None:
        message = self._msg(event)
        args = self._args_raw(event)
        if args.strip():
            targets = [ChatTarget(raw) for raw in args.split()]
        elif getattr(message, "chat_id", None) is not None:
            targets = [ChatTarget(str(message.chat_id), context_message=message)]
        else:
            await self._edit_or_reply(event, self._t("invalid_arguments"))
            return
        status_msg = await self._edit_or_reply(
            event, self._t("processing_entity"), delay=0)
        results = await asyncio.gather(
            *[self._find_chat(target) for target in targets])
        added, exists, errors_list = [], [], []
        async with self.lock:
            for i, res in enumerate(results):
                if res:
                    if res["key"] in self.chats:
                        exists.append(f"• {self._escape(res['name'])}")
                    else:
                        self.chats[res["key"]] = res["name"]
                        added.append(f"• {self._escape(res['name'])}")
                else:
                    errors_list.append(f"• {self._escape(targets[i].raw)}")
        if added:
            await self._save_chats()
        if len(targets) > 50:
            summary = self._t("add_chat_summary_title")
            if added:
                summary += self._t("add_chat_added_count", count=len(added))
            if exists:
                summary += self._t("add_chat_exists_count", count=len(exists))
            if errors_list:
                summary += self._t("add_chat_errors_count", count=len(errors_list))
            final_summary = summary.strip()
        else:
            summary = ""
            if added:
                summary += self._t("add_chat_success_header") + "\n".join(added) + "\n\n"
            if exists:
                summary += self._t("add_chat_already_exists_header") + "\n".join(exists) + "\n\n"
            if errors_list:
                summary += self._t("add_chat_errors_header") + "\n".join(errors_list)
            final_summary = (
                self._t("add_chat_summary_title") + summary.strip()
                if summary.strip() else self._t("no_valid_chats_provided"))
        await self._edit_or_reply(status_msg or event, final_summary)

    @command("remove_chat",
             doc_ru="<номер> — удалить чат/тему по номеру из списка",
             doc_en="<number> — remove chat/topic by list number")
    async def cmd_remove_chat(self, event) -> None:
        args = self._args_raw(event).strip()
        if not args or not args.isdigit():
            await self._edit_or_reply(event, self._t("invalid_chat_selection"))
            return
        idx = int(args) - 1
        removed_name = None
        async with self.lock:
            sorted_keys = [key for key, _ in self._sorted_chats()]
            if 0 <= idx < len(sorted_keys):
                removed_name = self.chats.pop(sorted_keys[idx])
        if removed_name is None:
            await self._edit_or_reply(event, self._t("invalid_chat_selection"))
            return
        await self._save_chats()
        await self._edit_or_reply(event, self._t(
            "chat_removed", num=idx + 1, name=self._escape(removed_name)))

    @command("clear_chats",
             doc_ru="Очистить список чатов",
             doc_en="Clear the chat list")
    async def cmd_clear_chats(self, event) -> None:
        async with self.lock:
            self.chats.clear()
        await self._save_chats()
        await self._edit_or_reply(event, self._t("chats_cleared"))

    @command("list_chats",
             doc_ru="Показать список чатов/тем для рассылки",
             doc_en="Show mailing chats/topics list")
    async def cmd_list_chats(self, event) -> None:
        message = self._msg(event)
        async with self.lock:
            current = dict(self.chats)
        if not current:
            await self._edit_or_reply(event, self._t("no_chats"))
            return
        sorted_items = self._sorted_chats(current)
        header = self._t("list_chats_header")
        if len(sorted_items) > 50:
            lines = [header, ""]
            for i, ((cid, tid), name) in enumerate(sorted_items):
                topic_str = f" | {self._t('topic')}: {tid}" if tid is not None else ""
                lines.append(f"{i + 1}. {name} ({cid}{topic_str})")
            file = io.BytesIO("\n".join(lines).encode("utf-8"))
            file.name = "Mailing_Chat_List.txt"
            await self._edit_or_reply(event, self._t("list_chats_file"), delay=0)
            await self.client.send_file(
                message.chat_id, file,
                caption=self._t("list_chats_caption", count=len(sorted_items)),
                parse_mode="html")
            return
        output = f"<b>{self._escape(header)}</b>\n\n"
        for i, ((cid, tid), name) in enumerate(sorted_items):
            topic_str = (f" | {self._t('topic')}: <code>{tid}</code>"
                         if tid is not None else "")
            output += (f"<b>{i + 1}.</b> {self._escape(name)} "
                       f"(<code>{cid}</code>{topic_str})\n")
        await self._edit_or_reply(event, output, delay=60)

    # ---------- команды: сообщения ----------
    @command("add_msg",
             doc_ru="Добавить сообщение (ответом на него)",
             doc_en="Add a message (in reply to it)")
    async def cmd_add_msg(self, event) -> None:
        message = self._msg(event)
        reply = await message.get_reply_message()
        if not reply:
            await self._edit_or_reply(event, self._t("reply_to_add"))
            return
        if reply.text:
            snippet_text = reply.text.replace("\n", " ")
        elif reply.photo:
            snippet_text = self._t("photo")
        elif reply.video:
            snippet_text = self._t("video")
        elif reply.sticker:
            alt = next(
                (attr.alt for attr in reply.sticker.attributes
                 if isinstance(attr, tl_types.DocumentAttributeSticker)), "?")
            snippet_text = self._t("sticker", alt=alt)
        else:
            snippet_text = self._t("media")
        snippet = snippet_text[:100] + "..." if len(snippet_text) > 100 else snippet_text
        async with self.lock:
            self.messages.append({
                "id": reply.id,
                "chat_id": get_peer_id(reply.peer_id),
                "snippet": snippet,
            })
        await self._save_messages()
        await self._edit_or_reply(event, self._t(
            "message_added", snippet=self._escape(snippet)))

    @command("remove_msg",
             doc_ru="<номер> — удалить сообщение по номеру",
             doc_en="<number> — remove a message by number")
    async def cmd_remove_msg(self, event) -> None:
        args = self._args_raw(event).strip()
        if not args or not args.isdigit():
            await self._edit_or_reply(event, self._t("invalid_message_number"))
            return
        idx = int(args) - 1
        removed = None
        async with self.lock:
            if 0 <= idx < len(self.messages):
                removed = self.messages.pop(idx)
        if removed is None:
            await self._edit_or_reply(event, self._t("invalid_message_number"))
            return
        await self._save_messages()
        await self._edit_or_reply(event, self._t(
            "message_removed", num=idx + 1,
            snippet=self._escape(removed.get("snippet", ""))))

    @command("clear_msgs",
             doc_ru="Очистить список сообщений",
             doc_en="Clear the message list")
    async def cmd_clear_msgs(self, event) -> None:
        async with self.lock:
            self.messages.clear()
        await self._save_messages()
        await self._edit_or_reply(event, self._t("messages_cleared"))

    @command("list_msgs",
             doc_ru="Показать список сообщений для рассылки",
             doc_en="Show mailing messages list")
    async def cmd_list_msgs(self, event) -> None:
        async with self.lock:
            messages = list(self.messages)
        if not messages:
            await self._edit_or_reply(event, self._t("no_messages"))
            return
        text = self._t("list_msgs_header")
        for i, msg in enumerate(messages):
            text += f"<b>{i + 1}.</b> {self._escape(msg.get('snippet', ''))}\n"
        await self._edit_or_reply(event, text, delay=60)

    # ---------- команды: продавец, статус, старт/стоп ----------
    @command("set_seller",
             doc_ru="<ID/username/ссылка/me> — чат продавца для уведомлений",
             doc_en="<ID/username/link/me> — seller chat for notifications")
    async def cmd_set_seller(self, event) -> None:
        args = self._args_raw(event).strip()
        if not args:
            await self._edit_or_reply(event, self._t("seller_no_args"))
            return
        identifier: Any = "me" if args.lower() == "me" else args
        # Ссылка вида t.me/... — entity ищется по username/ID из неё.
        if isinstance(identifier, str) and "t.me/" in identifier:
            identifier = ChatTarget(identifier).entity_to_find
        try:
            entity = await self.client.get_entity(identifier)
            seller_id = get_peer_id(entity)
        except Exception as e:
            await self._edit_or_reply(event, self._t(
                "error_getting_entity", error=self._escape(e)))
            return
        async with self.lock:
            self.seller_chat_id = seller_id
        await self._save_seller()
        await self._edit_or_reply(event, self._t(
            "seller_set", name=self._escape(get_display_name(entity)),
            id=seller_id))

    @command("mail_status",
             doc_ru="Показать статус рассылки",
             doc_en="Show mailing status")
    async def cmd_mail_status(self, event) -> None:
        async with self.lock:
            running = self.is_running
            start_time, end_time = self.start_time, self.end_time
            sent = self.total_messages_sent
            processed = self._processed_chats_in_cycle
        if not running or start_time is None or end_time is None:
            await self._edit_or_reply(event, self._t("not_running"))
            return
        now = datetime.now()
        elapsed = now - start_time
        remaining = end_time - now
        await self._edit_or_reply(event, self._t(
            "status",
            elapsed=str(elapsed).split(".")[0],
            remaining=(str(remaining).split(".")[0]
                       if remaining.total_seconds() > 0 else "0:00:00"),
            sent=sent, processed=processed), delay=30)

    @command("start_mail",
             doc_ru="<время_сек> <интервал_цикла_от-до_сек> — запустить рассылку",
             doc_en="<time_sec> <cycle_interval_from-to_sec> — start mailing")
    async def cmd_start_mail(self, event) -> None:
        message = self._msg(event)
        args = self._args(event)
        if len(args) != 2:
            await self._edit_or_reply(
                event, self._t("duration_invalid", p=self._p()))
            return
        try:
            duration = int(args[0])
            min_interval, max_interval = map(
                float, args[1].replace(",", ".").split("-"))
            if not (duration > 0 and 0 <= min_interval <= max_interval):
                raise ValueError
            cycle_interval = (min_interval, max_interval)
        except Exception:
            await self._edit_or_reply(
                event, self._t("duration_invalid", p=self._p()))
            return
        error_key = None
        async with self.lock:
            if self.is_running:
                error_key = "already_running"
            elif not self.chats:
                error_key = "chats_empty"
            elif not self.messages:
                error_key = "messages_empty"
            else:
                self.is_running = True
                self.total_messages_sent = 0
                self.start_time = datetime.now()
                self.end_time = self.start_time + timedelta(seconds=duration)
                self._current_cycle_start_time = None
                self._processed_chats_in_cycle = 0
                self.mail_task = asyncio.create_task(
                    self._mail_loop(duration, cycle_interval, message.chat_id))
        if error_key:
            await self._edit_or_reply(event, self._t(error_key))
            return
        await self._edit_or_reply(
            event, self._t("started_mailing", duration=duration))

    @command("stop_mail",
             doc_ru="Остановить рассылку",
             doc_en="Stop mailing")
    async def cmd_stop_mail(self, event) -> None:
        async with self.lock:
            running = self.is_running
            if running:
                self.is_running = False
                task = self.mail_task
            else:
                task = None
        if not running:
            await self._edit_or_reply(event, self._t("not_running"))
            return
        if task and not task.done():
            task.cancel()
        await self._edit_or_reply(event, self._t("stopped_mailing"))

    # ---------- цикл рассылки (логика оригинала) ----------
    @staticmethod
    def _validate_interval_tuple(
            value: Any, default_tuple: Tuple[float, float]) -> Tuple[float, float]:
        try:
            v_min, v_max = map(float, str(value).replace("-", ",").split(","))
            if 0 <= v_min <= v_max:
                return (v_min, v_max)
        except Exception:
            pass
        return default_tuple

    async def _is_safe_chat(self, entity) -> bool:
        return isinstance(entity, (tl_types.Chat, tl_types.Channel)) \
            and get_peer_id(entity) < -1000000000

    async def _send_to_chat(
            self, target_chat_id: int, msg_info: dict,
            target_topic_id: Optional[int]) -> Tuple[bool, str]:
        try:
            original_msg = await self.client.get_messages(
                msg_info["chat_id"], ids=msg_info["id"])
            if not original_msg:
                return False, "Original message not found"
            for attempt in range(3):
                try:
                    await self.client.send_message(
                        entity=target_chat_id, message=original_msg,
                        reply_to=target_topic_id)
                    async with self.lock:
                        self.total_messages_sent += 1
                    return True, "OK"
                except errors.FloodWaitError as e:
                    if attempt == 2:
                        return False, f"FloodWait ({e.seconds}s)"
                    await asyncio.sleep(e.seconds + random.uniform(1, 3))
                except errors.SlowModeWaitError as e:
                    await asyncio.sleep(e.seconds + random.uniform(0.2, 0.5))
                except Exception as e:
                    if type(e).__name__ in self.PERMISSION_ERRORS:
                        return False, type(e).__name__
                    if attempt == 2:
                        return False, str(e)
                    await asyncio.sleep(random.uniform(2, 5))
            return False, "Max retries"
        except Exception as e:
            return False, f"Get message error: {e}"

    async def _notify_final(self, chat_id, seller_chat_id, report: str) -> None:
        try:
            await self.client.send_message(
                chat_id, report, parse_mode="html", link_preview=False)
        except Exception as e:
            logger.warning("Final report send failed: %s", e)
        if seller_chat_id:
            try:
                await self.client.send_message(
                    seller_chat_id,
                    self._t("seller_notification", report=report),
                    parse_mode="html", link_preview=False)
            except Exception as e:
                logger.warning("Seller notification failed: %s", e)

    async def _mail_loop(
            self, duration_seconds: int,
            cycle_interval_seconds_range: Tuple[float, float],
            initial_chat_id) -> None:
        """Оригинальный цикл рассылки."""
        end_time_loop = self.start_time + timedelta(seconds=duration_seconds)
        final_status = self._t("mailing_complete")
        try:
            while self.is_running and datetime.now() < end_time_loop:
                self._current_cycle_start_time = datetime.now()
                self._processed_chats_in_cycle = 0
                async with self.lock:
                    current_chats = list(self.chats.keys())
                    current_messages = list(self.messages)
                    is_safe_mode = self._cfg_flag("safe_mode", False)
                    randomize = self._cfg_flag("randomize_messages", False)
                    max_per_cycle = max(1, self._cfg_int("max_chats_safe", 10))
                    chats_key = "safe_chats_interval" if is_safe_mode else "chats_interval"
                    short_interval = self._validate_interval_tuple(
                        self._cfg(chats_key), (10, 20) if is_safe_mode else (2, 5))
                    msg_key = "safe_message_interval" if is_safe_mode else "message_interval"
                    message_interval = self._validate_interval_tuple(
                        self._cfg(msg_key), (5, 10) if is_safe_mode else (1, 3))
                if not current_chats or not current_messages:
                    final_status = self._t("mailing_empty_stop")
                    break
                random.shuffle(current_chats)
                limit = max_per_cycle if is_safe_mode else len(current_chats)
                chats_for_cycle = current_chats[:min(limit, len(current_chats))]
                for i, (chat_id_target, topic_id_target) in enumerate(chats_for_cycle):
                    if not self.is_running or datetime.now() >= end_time_loop:
                        break
                    messages_now = ([random.choice(current_messages)]
                                    if randomize else current_messages)
                    for message_detail in messages_now:
                        if not self.is_running or datetime.now() >= end_time_loop:
                            break
                        success, reason = await self._send_to_chat(
                            chat_id_target, message_detail, topic_id_target)
                        if not success:
                            if reason in self.PERMISSION_ERRORS:
                                logger.warning(
                                    "Permission issue in %s, skipping chat.",
                                    chat_id_target)
                            else:
                                logger.warning(
                                    "Failed to send to %s: %s",
                                    chat_id_target, reason)
                            break
                        if len(messages_now) > 1:
                            await asyncio.sleep(random.uniform(*message_interval))
                    self._processed_chats_in_cycle += 1
                    if i < len(chats_for_cycle) - 1:
                        await asyncio.sleep(random.uniform(*short_interval))
                if not self.is_running or datetime.now() >= end_time_loop:
                    break
                await asyncio.sleep(random.uniform(*cycle_interval_seconds_range))
        except asyncio.CancelledError:
            final_status = self._t("stopped_mailing")
        except Exception as e:
            logger.exception("Критическая ошибка в цикле рассылки:")
            final_status = self._t("mailing_critical", error=type(e).__name__)
        finally:
            report = self._t(
                "final_report", status=final_status,
                sent=self.total_messages_sent)
            seller_chat_id = self.seller_chat_id
            self.is_running = False
            self.mail_task = None
            if not self._unloading:
                # Отдельная задача: при отмене (stop_mail) await прямо в
                # finally снова поднял бы CancelledError и отчёт потерялся.
                asyncio.create_task(
                    self._notify_final(initial_chat_id, seller_chat_id, report))

    # ---------- бэкап / загрузка списка ----------
    @command("dump_chats",
             doc_ru="Выгрузить список чатов рассылки в .txt файл (бэкап)",
             doc_en="Export mailing chat list to a .txt file (backup)")
    async def cmd_dump_chats(self, event) -> None:
        message = self._msg(event)
        status_msg = await self._edit_or_reply(
            event, self._t("dump_processing"), delay=0)
        async with self.lock:
            chats = dict(self.chats)
        if not chats:
            await self._edit_or_reply(status_msg or event, self._t("dump_empty"))
            return
        export_list = []
        for (cid, tid) in chats:
            if tid is not None and cid < -1000000000:
                export_list.append(f"https://t.me/c/{str(cid)[4:]}/{tid}")
            else:
                export_list.append(str(cid))
        file = io.BytesIO("\n".join(export_list).encode("utf-8"))
        file.name = "mailing_list_backup.txt"
        await self.client.send_file(
            message.chat_id, file,
            caption=self._t("dump_caption", count=len(export_list), p=self._p()),
            parse_mode="html")
        await self._edit_or_reply(status_msg or event, self._t("dump_done"))

    @command("load_chats",
             doc_ru="Загрузить чаты из .txt файла (ответом на файл)",
             doc_en="Load chats from a .txt file (in reply to the file)")
    async def cmd_load_chats(self, event) -> None:
        message = self._msg(event)
        reply = await message.get_reply_message()
        if not reply or not reply.document:
            await self._edit_or_reply(event, self._t("load_no_reply"))
            return
        if reply.document.mime_type != "text/plain":
            await self._edit_or_reply(event, self._t("load_not_txt"))
            return
        status_msg = await self._edit_or_reply(
            event, self._t("load_processing"), delay=0)
        content = await reply.download_media(bytes)
        identifiers = [line.strip() for line in
                       content.decode("utf-8").splitlines() if line.strip()]
        if not identifiers:
            await self._edit_or_reply(status_msg or event, self._t("load_empty"))
            return
        added, exists, errors_list = [], [], []
        for i, identifier in enumerate(identifiers):
            if i > 0 and i % 20 == 0:
                status_msg = await self._edit_or_reply(
                    status_msg or event,
                    self._t("load_progress", done=i, total=len(identifiers)),
                    delay=0) or status_msg
            res = await self._find_chat(ChatTarget(identifier))
            if res:
                async with self.lock:
                    if res["key"] not in self.chats:
                        self.chats[res["key"]] = res["name"]
                        added.append(res["name"])
                    else:
                        exists.append(res["name"])
            else:
                errors_list.append(identifier)
        if added:
            await self._save_chats()
        summary = self._t("load_done")
        if added:
            summary += self._t("load_added", count=len(added))
        if exists:
            summary += self._t("load_exists", count=len(exists))
        if errors_list:
            summary += self._t("load_failed", count=len(errors_list))
        await self._edit_or_reply(status_msg or event, summary)
