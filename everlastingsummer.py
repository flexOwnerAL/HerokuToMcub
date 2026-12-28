# meta developer: @H_SunMods && ported to mcub by @rootslop
# requires: pillow
# meta banner: https://i.ibb.co/LdN9FXjc/logo.webp

# name: EverlastingSummer
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.8.3
# description: Бесконечное лето: пролог, все дни и концовки визуальной новеллы с сохранениями (нативный порт под MCUB)
"""
EverlastingSummer — нативный MCUB-fork порт модуля @H_SunMods.

Пролог «Бесконечного лета»: сценарий и маршруты грузятся с GitHub
оригинала, диалоги листаются кнопкой «➤», как в оригинале, выборы ведут по веткам,
5 слотов сохранений (state/slots хранятся в db модуля).
Как в оригинале: обычная inline-форма (subinline.form) — фото сцены
обычным фото, текст подписью с HTML (parse_mode="html"), кнопки
обычные inline (Button.inline). Никакого rich.

Команды (префикс свой, динамический):
  bl — запустить пролог (меню игры)

Установка: отправить файл в Telegram и ответить на него ?iload
(префикс свой, динамический).
"""

from __future__ import annotations

import ast
import asyncio
import copy
import html
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional
from urllib.request import Request, urlopen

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

PROLOGUE_DIALOGS_URL = "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Everlasting_Summer/ddialogs/prologue_only.json"
ROUTES_URL = "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Everlasting_Summer/ddialogs/routes_prologue.json"
MENU_BACKGROUND_URL = "https://raw.githubusercontent.com/sovue/es-doc-assets/main/game/images/gui/title_menu/mainmenu_ground.jpg"  # настоящий главный экран игры: доска с меню
SAVE_BACKGROUND_URL = "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Everlasting_Summer/images/1920/in_telegram_images/Save_Menu.png"

# --- День первый: каноничные события, текст пересказан своими словами ---
_ASSETS = "https://raw.githubusercontent.com/sovue/es-doc-assets/main/game/images/"
_WAKE_GIF = ("https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/"
             "Assets/Everlasting_Summer/images/1920/anim/anim_prolog1_off.gif")


def _scene(name, url, sprites=None):
    node = {"type": "scene", "kind": "bg", "name": name,
            "action": "load_asset", "raw_url": url}
    if sprites:
        node["sprites"] = sprites
    return node


# Поза спрайта определяется эмоцией, как в объявлениях изображений игры:
# файл лица существует только для своей позы (sl_3_angry, dv_5_rage...).
_POSE = {
    "sl": {"normal": 1, "serious": 1, "smile": 1, "happy": 2, "laugh": 2,
           "shy": 2, "smile2": 2, "angry": 3, "sad": 3, "surprise": 3,
           "scared": 4, "tender": 4},
    "un": {"angry": 1, "evil_smile": 1, "normal": 1, "shy": 1, "smile": 1,
           "smile2": 1, "cry": 2, "sad": 2, "scared": 2, "shocked": 2,
           "surprise": 2, "angry2": 3, "grin": 3, "laugh": 3, "rage": 3,
           "serious": 3, "smile3": 3},
    "dv": {"cry": 1, "scared": 1, "shocked": 1, "surprise": 1, "grin": 2,
           "guilty": 3, "sad": 3, "shy": 3, "laugh": 4, "normal": 4,
           "smile": 4, "angry": 5, "rage": 5},
    "us": {"grin": 1, "laugh": 1, "laugh2": 1, "normal": 1, "sad": 1,
           "smile": 1, "angry": 2, "calml": 2, "dontlike": 2, "fear": 2,
           "upset": 2, "cry": 3, "shy": 3, "shy2": 3, "surp1": 3, "surp2": 3,
           "surp3": 3},
    "mt": {"normal": 1, "sad": 1, "smile": 1, "surprise": 1, "angry": 2,
           "rage": 2, "shocked": 2, "grin": 3, "laugh": 3, "scared": 3},
    "el": {"grin": 1, "normal": 1, "smile": 1, "sad": 2, "scared": 2,
           "shocked": 2, "surprise": 2, "upset": 2, "angry": 3,
           "laugh": 3, "serious": 3},
}


def _spr(code, emotion, clothes, x=0.5, far=False):
    """Спрайт персонажа поверх фона, как в игре: тело+одежда+лицо.

    far=True — дальний спрайт (sprites/far, меньше), как show ... far
    в скрипте; обычный — sprites/normal.
    """
    pose = _POSE[code][emotion]
    size = "far" if far else "normal"
    base = _ASSETS + f"sprites/{size}/{code}/{code}_{pose}_"
    return {"layers": [base + "body.png", base + clothes + ".png",
                       base + emotion + ".png"], "x": x}


def _bg(name, sprites=None):
    return _scene(name, _ASSETS + f"bg/{name}.jpg", sprites)


def _anim(name):
    # Кадр катсцены из скрипта (scene anim intro_*): показывается
    # как катсцена — следующий узел тоже сцена, go() выдержит паузу.
    return _scene(name, _ASSETS + f"anim/{name}.jpg")


def _gif(name, url):
    return _scene(name, url)


def _cg(name):
    return _scene(name, _ASSETS + f"cg/{name}.jpg")


# Галерея как в игре: CG дня первого открываются по мере прохождения.
GALLERY_ITEMS = [
    ("d1_grasshopper", "Кузнечик"),
    ("d1_rena_sunset", "Силуэт на закате"),
    ("d1_food_normal", "Обед в столовой"),
    ("d1_food_skolop", "Сколопендра"),
    ("d1_sl_dinner", "Ужин со Славей"),
    ("d1_sl_dinner_0", "Ужин со Славей — второй кадр"),
    ("d2_mirror", "Зеркало"),
    ("d2_lineup", "Линейка"),
    ("d2_miku_piano", "Мику за роялем"),
    ("d2_micu_lib", "Мику в библиотеке"),
    ("d2_water_dan", "Обливание"),
    ("d2_2ch_beach", "Пляж"),
    ("d2_slavya_forest", "Славя в лесу"),
    ("d2_sovenok", "Совёнок"),
    ("d2_ussr_falling", "Ульяна падает"),
]
GALLERY_NAMES = {name for name, _title in GALLERY_ITEMS}
GALLERY_LOCKED_URL = _ASSETS + "bg/int_bus_black.jpg"

DEFAULT_SETTINGS = {
    "cutscenes": True,      # показывать катсцены с паузой
    "gifs": True,           # показывать гифки пробуждения/сна
    "sprites": True,        # спрайты персонажей поверх фона
    "cut_speed": 3,         # пауза катсцены, секунды
    "gallery_all": False,   # галерея: все CG сразу, без открытия
}


def _narr(text):
    return {"type": "narration", "text": text}


def _dlg(who, text):
    return {"type": "dialogue", "character": who, "text": text}


def _label(name):
    return {"type": "label", "name": name}


def _jump(name):
    return {"type": "jump", "label": name}


DAY1_ROUTES = {
    "day1_gate": {
        "question": "<b>Ответить девушке?</b>",
        "options": {
            "Не отвечать ей": {"jump": "day1_gate_silent", "effects": {}},
            "Ответить": {"jump": "day1_gate_answer", "effects": {"sl_points": 1}},
        },
    },
    "day1_electronic": {
        "question": "<b>Алиса гонится за Электроником. Что делать?</b>",
        "options": {
            "Побежать за ним": {"jump": "day1_electronic_run", "effects": {}},
            "Ничего не делать": {"jump": "day1_electronic_stay", "effects": {"dv_points": 1}},
        },
    },
    "day1_cutlet": {
        "question": "<b>Ульяна стащила котлету. Что делать?</b>",
        "options": {
            "Попытаться отнять котлету": {"jump": "day1_cutlet_take", "effects": {"us_points": 1}},
            "Не пытаться отнять котлету": {"jump": "day1_cutlet_leave", "effects": {}},
        },
    },
    "day1_keys": {
        "question": "<b>В двери столовой торчат ключи.</b>",
        "options": {
            "Взять ключи": {"jump": "day1_keys_take", "effects": {"took_keys": 1}},
            "Не трогать": {"jump": "day1_keys_leave", "effects": {}},
        },
    },
    "day1_book": {
        "question": "<b>Лена читает «Унесённые ветром».</b>",
        "options": {
            "Похвалить книгу": {"jump": "day1_book_praise", "effects": {"un_points": 1}},
            "Ничего не говорить": {"jump": "day1_book_silent", "effects": {}},
        },
    },
}

# Полный день первый по структуре Ren'Py-скрипта игры (day1.rpy из
# открытых декодированных исходников): порядок сцен, фонов и CG,
# моменты появления/исчезновения спрайтов — как в скрипте. Спрайт
# появляется только в той точке, где скрипт делает show, то есть
# когда начинается диалог с персонажем или о нём, не раньше.
# Текст — близкий по смыслу пересказ своими словами.
DAY1_NODES = [
    _label("day1_start"),
    _gif("anim_prolog1_off", _WAKE_GIF),
    _scene("black", _ASSETS + "bg/int_bus_black.jpg"),
    _narr("<i>День первый.</i>"),
    _bg("int_bus"),
    _narr("В глаза бьёт яркий дневной свет. Я ещё не до конца проснулся и сначала не придаю этому значения."),
    _dlg("Семён", "Чёрт, похоже, проспал остановку!"),
    _narr("Ноги сами несут меня к двери, но двери на привычном месте нет. Оглядываю салон — это не потёртый городской ЛиАЗ, а настоящий междугородний Икарус. Пустой."),
    _narr("В голове крутятся объяснения одно хуже другого, а за окном вместо снега — лето."),
    _bg("ext_bus"),
    _narr("Выхожу наружу. Солнце, зелень, тёплый воздух — и ни следа зимы, в которой я засыпал."),
    _narr("Телефон не ловит сеть. Время на экране будто замерло. Я стою в зимней одежде посреди лета и пытаюсь понять, сон это или нет."),
    _anim("intro_14"),
    _anim("intro_15"),
    _anim("intro_16"),
    _narr("В памяти всплывает дорога из сна: леса, поля, озёра — и девушка, склонившаяся надо мной и что-то шепчущая на ухо. Потом провал."),
    _bg("ext_bus"),
    _bg("ext_road_day"),
    _narr("Иду вдоль дороги. Поля, столбы, пустота. Кричу — никто не отвечает. Теории сменяют друг друга: розыгрыш, съёмки, параллельный мир."),
    _narr("Автобус, на котором я приехал, стоит там же, где остановился. Водителя нет и, похоже, не было."),
    _bg("ext_camp_entrance_day"),
    _narr("Дорога приводит меня к воротам. Над входом — «Совёнок», по бокам статуи пионеров. Пионерлагерь, как из учебника истории."),
    _dlg("Семён", "И что мне теперь делать?.."),
    _narr("Никого. Ворота открыты, за ними аллея и тишина. Я возвращаюсь к автобусу, будто там может найтись объяснение."),
    _bg("ext_bus"),
    _narr("У автобуса всё так же пусто. Закрываю глаза, считаю до десяти и открываю — лето никуда не делось."),
    _narr("Остаётся одно: идти в лагерь и разбираться на месте."),
    _bg("ext_camp_entrance_day"),
    _narr("Снова ворота «Совёнка». И тут из них выходит светловолосая девушка в пионерской форме — белая рубашка, галстук, две длинные косы."),
    _scene("ext_camp_entrance_day_sl_far",
           _ASSETS + "bg/ext_camp_entrance_day.jpg",
           [_spr("sl", "normal", "pioneer", 0.5, far=True)]),
    _narr("Она замечает меня издалека и идёт навстречу — без всякого удивления, будто ждала."),
    _scene("ext_camp_entrance_day_sl",
           _ASSETS + "bg/ext_camp_entrance_day.jpg",
           [_spr("sl", "smile", "pioneer", 0.5)]),
    _narr("Подойдя ближе, она улыбается. Вид у меня, должно быть, тот ещё: зимнее пальто посреди лета."),
    _dlg("Девушка", "Привет! Ты только приехал?"),
    {"type": "route", "id": "day1_gate"},
    _label("day1_gate_silent"),
    _narr("Я остолбенел от удивления и не могу вымолвить ни слова. Бежать уже поздно."),
    _scene("ext_camp_entrance_day_sl_normal",
           _ASSETS + "bg/ext_camp_entrance_day.jpg",
           [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Девушка", "Я что-то не то сказала?"),
    _narr("Приходится приложить немало усилий, чтобы выдавить ответ."),
    _dlg("Семён", "Ну… да…"),
    _scene("ext_camp_entrance_day_sl_surprise",
           _ASSETS + "bg/ext_camp_entrance_day.jpg",
           [_spr("sl", "surprise", "pioneer", 0.5)]),
    _dlg("Девушка", "Что?"),
    _dlg("Семён", "А, нет, я в смысле — только что приехал."),
    _narr("Быстро поправляюсь, испугавшись, что ляпнул не то."),
    _jump("day1_gate_after"),
    _label("day1_gate_answer"),
    _dlg("Семён", "Ну… да… только что."),
    _label("day1_gate_after"),
    _scene("ext_camp_entrance_day_sl_smile2",
           _ASSETS + "bg/ext_camp_entrance_day.jpg",
           [_spr("sl", "smile2", "pioneer", 0.5)]),
    _dlg("Девушка", "Что же, добро пожаловать!"),
    _narr("Она широко улыбается. Передо мной совершенно обычная девочка, а у меня в голове стучит кровь."),
    _scene("ext_camp_entrance_day_sl_normal2",
           _ASSETS + "bg/ext_camp_entrance_day.jpg",
           [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Девушка", "Тебе к вожатой надо, она всё расскажет. Идёшь прямо до площади, затем налево, дальше домики. Спросишь, где домик Ольги Дмитриевны."),
    _dlg("Семён", "Я… эээ…"),
    _scene("ext_camp_entrance_day_sl_smile",
           _ASSETS + "bg/ext_camp_entrance_day.jpg",
           [_spr("sl", "smile", "pioneer", 0.5)]),
    _dlg("Девушка", "А мне пора."),
    _bg("ext_camp_entrance_day"),
    _narr("Она уходит по своим делам. Я остаюсь с мыслью, что здесь, похоже, устраивают историческую реконструкцию — слишком уж всё настоящее."),
    _bg("ext_clubs_day"),
    _narr("Иду внутрь лагеря. Возле здания кружков кто-то есть."),
    _scene("ext_clubs_day_un_far", _ASSETS + "bg/ext_clubs_day.jpg",
           [_spr("un", "normal", "pioneer", 0.25, far=True)]),
    _narr("Девушка с фиолетовыми волосами стоит у кружков и читает. Заметив меня, она вздрагивает."),
    _scene("ext_clubs_day_un_surprise", _ASSETS + "bg/ext_clubs_day.jpg",
           [_spr("un", "surprise", "pioneer", 0.25, far=True)]),
    _narr("Она смотрит на меня с испугом, будто я появился из ниоткуда. Впрочем, так оно и есть."),
    _scene("ext_clubs_day_un_us", _ASSETS + "bg/ext_clubs_day.jpg",
           [_spr("un", "surprise", "pioneer", 0.25, far=True),
            _spr("us", "grin", "sport", 0.75, far=True)]),
    _narr("Тут же подбегает маленькая рыжая девочка в красной футболке с надписью «СССР» — и суёт фиолетоволосой прямо под нос живого кузнечика."),
    _scene("ext_clubs_day_un_shy_us", _ASSETS + "bg/ext_clubs_day.jpg",
           [_spr("un", "shy", "pioneer", 0.25, far=True),
            _spr("us", "surp3", "sport", 0.75, far=True)]),
    _narr("Та вскрикивает и убегает."),
    _cg("d1_grasshopper"),
    _dlg("Девушка", "А-а-а!"),
    _narr("Кузнечик, рыжая хулиганка и испуганная читательница — лагерь встречает меня во всей красе."),
    _scene("ext_clubs_day_us", _ASSETS + "bg/ext_clubs_day.jpg",
           [_spr("us", "grin", "sport", 0.25)]),
    _narr("Маленькая рыжая в футболке «СССР» хитро улыбается мне и бросается за убежавшей девочкой."),
    _bg("ext_clubs_day"),
    _narr("Остаюсь один у кружков. Ладно, мне нужно к вожатой."),
    _bg("ext_houses_day"),
    _narr("Иду мимо жилых домиков. Лагерь живёт обычной жизнью: смех, разговоры, кто-то куда-то спешит. Только я здесь лишний."),
    _narr("Вдруг — хлопок по плечу. Оборачиваюсь."),
    _scene("ext_houses_day_dv", _ASSETS + "bg/ext_houses_day.jpg",
           [_spr("dv", "angry", "pioneer2", 0.5)]),
    _narr("Рыжеволосая девушка, форма повязана на свой лад, взгляд с вызовом. От удивления я просто открываю рот."),
    _dlg("Рыжая девушка", "Челюсть с пола подними."),
    _dlg("Рыжая девушка", "Новенький, значит?"),
    _scene("ext_houses_day_dv_normal", _ASSETS + "bg/ext_houses_day.jpg",
           [_spr("dv", "normal", "pioneer2", 0.5)]),
    _dlg("Рыжая девушка", "Ладно, увидимся!"),
    _bg("ext_houses_day"),
    _narr("Она уходит, не дожидаясь ответа. Кажется, здесь меня уже все знают — кроме меня самого."),
    _bg("ext_square_day"),
    _narr("Выхожу на площадь. В центре — памятник человеку в очках. На табличке фамилия: Генда. Такого деятеля я не помню, а ведь должен был бы."),
    _narr("Площадь, флагшток, домики по кругу. Всё как в советском пионерлагере из учебников — только я почему-то внутри этой картинки."),
    _bg("ext_path_day"),
    _narr("Сворачиваю с площади — кажется, не туда."),
    _bg("ext_boathouse_day"),
    _narr("Тропинка приводит на пристань. У воды тихо, пахнет рекой."),
    _dlg("Девушка", "Ты свернул не туда!"),
    _scene("ext_boathouse_day_sl_swim", _ASSETS + "bg/ext_boathouse_day.jpg",
           [_spr("sl", "smile", "swim", 0.5)]),
    _narr("Та самая светловолосая девушка с ворот, теперь в купальнике. Она только что купалась."),
    _dlg("Девушка", "Домик вожатой в другой стороне. Подожди, я переоденусь и провожу тебя."),
    _dlg("Семён", "Хорошо… А как тебя зовут?"),
    _dlg("Славя", "Славяна. Но все зовут просто Славей."),
    _scene("ext_boathouse_day_sl_smile2", _ASSETS + "bg/ext_boathouse_day.jpg",
           [_spr("sl", "smile2", "swim", 0.5)]),
    _dlg("Славя", "Я помощница вожатой, так что если что — обращайся."),
    _bg("ext_boathouse_day"),
    _narr("Славя уходит переодеваться. Я жду у пристани и смотрю на воду."),
    _scene("ext_boathouse_day_sl_pioneer", _ASSETS + "bg/ext_boathouse_day.jpg",
           [_spr("sl", "smile", "pioneer", 0.5)]),
    _narr("Она возвращается уже в форме, и мы идём обратно через площадь."),
    _bg("ext_square_day"),
    _narr("На площади шумно: кого-то гоняют по кругу."),
    _scene("ext_square_day_dv_us", _ASSETS + "bg/ext_square_day.jpg",
           [_spr("dv", "smile", "pioneer2", 0.25, far=True),
            _spr("us", "grin", "sport", 0.75, far=True)]),
    _narr("Рыжая девушка гонится за маленькой хулиганкой в футболке «СССР»."),
    _scene("ext_square_day_chase", _ASSETS + "bg/ext_square_day.jpg",
           [_spr("sl", "angry", "pioneer", 0.5),
            _spr("us", "laugh", "sport", 0.75, far=True)]),
    _dlg("Славя", "Ульяна! Опять ты за своё? Ольга Дмитриевна узнает — мало не покажется!"),
    _dlg("Ульяна", "А я ничего! Я просто играю!"),
    _scene("ext_square_day_sl_normal", _ASSETS + "bg/ext_square_day.jpg",
           [_spr("sl", "normal", "pioneer", 0.5)]),
    _narr("Так я узнаю имя маленькой рыжей: Ульяна. Она ничуть не раскаивается и убегает вместе со старшей рыжей."),
    _bg("ext_houses_day"),
    _narr("Идём дальше мимо домиков. Славя рассказывает о лагере спокойно и буднично, будто взрослый человек в зимней одежде — норма."),
    _bg("ext_house_of_mt_day"),
    _narr("Домик вожатой окружён сиренью, у входа гамак."),
    _scene("ext_house_of_mt_day_sl", _ASSETS + "bg/ext_house_of_mt_day.jpg",
           [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Славя", "Вот здесь живёт Ольга Дмитриевна."),
    _narr("Изнутри слышно, как вожатая отчитывает Ульяну за издевательства над Леной. Имя я ослышиваюсь и на секунду принимаю Лену за Рену — героиню одного аниме."),
    _cg("d1_rena_sunset"),
    _narr("На мгновение перед глазами — тёмный силуэт с чем-то в руке. Моргаю, и видение пропадает. Наверное, жара и нервы."),
    _scene("ext_house_of_mt_day_sl2", _ASSETS + "bg/ext_house_of_mt_day.jpg",
           [_spr("sl", "normal", "pioneer", 0.5)]),
    _narr("Из домика выбегает Ульяна."),
    _scene("ext_house_of_mt_day_us", _ASSETS + "bg/ext_house_of_mt_day.jpg",
           [_spr("sl", "normal", "pioneer", 0.5),
            _spr("us", "grin", "sport", 0.25, far=True)]),
    _narr("Она проносится мимо нас и исчезает за домиками."),
    _scene("ext_house_of_mt_day_un", _ASSETS + "bg/ext_house_of_mt_day.jpg",
           [_spr("sl", "normal", "pioneer", 0.5),
            _spr("un", "normal", "pioneer", 0.25, far=True)]),
    _narr("Следом выходит Лена — та самая фиолетоволосая читательница."),
    _dlg("Славя", "Лена, не обращай на неё внимания."),
    _scene("ext_house_of_mt_day_un_shy", _ASSETS + "bg/ext_house_of_mt_day.jpg",
           [_spr("sl", "normal", "pioneer", 0.5),
            _spr("un", "shy", "pioneer", 0.25)]),
    _dlg("Лена", "Я… пойду."),
    _scene("ext_house_of_mt_day_sl3", _ASSETS + "bg/ext_house_of_mt_day.jpg",
           [_spr("sl", "normal", "pioneer", 0.5)]),
    _narr("Заметив меня, Лена снова убегает. Славя вздыхает и ведёт меня внутрь."),
    _bg("int_house_of_mt_day"),
    _narr("В домике прохладно и пахнет деревом."),
    _scene("int_house_of_mt_day_mt_far", _ASSETS + "bg/int_house_of_mt_day.jpg",
           [_spr("mt", "normal", "pioneer", 0.5, far=True)]),
    _narr("Вожатая Ольга Дмитриевна встречает меня так, будто ждала опоздавшего пионера, а не человека из другого времени."),
    _dlg("Ольга Дмитриевна", "Заходи, Семён."),
    _scene("int_house_of_mt_day_mt", _ASSETS + "bg/int_house_of_mt_day.jpg",
           [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Ты на неделю опоздал к заезду, но ничего, наверстаешь."),
    _dlg("Семён", "А когда будет следующий автобус? Мне нужно обратно."),
    _scene("int_house_of_mt_day_mt_smile", _ASSETS + "bg/int_house_of_mt_day.jpg",
           [_spr("mt", "smile", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Автобус будет в конце смены. А пока оформляйся."),
    _scene("int_house_of_mt_day_mt_surprise", _ASSETS + "bg/int_house_of_mt_day.jpg",
           [_spr("mt", "surprise", "pioneer", 0.5)]),
    _dlg("Семён", "Хотя бы скажите, где мы находимся. Родителям письмо написать."),
    _scene("int_house_of_mt_day_mt_normal", _ASSETS + "bg/int_house_of_mt_day.jpg",
           [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "С твоими родителями я полчаса назад по телефону разговаривала, в райцентре. Тебе туда нельзя, а письмо потом напишешь."),
    _narr("Родители, райцентр, телефон — всё звучит уверенно и совершенно не сходится с моей жизнью."),
    _scene("int_house_of_mt_day_mt_smile2", _ASSETS + "bg/int_house_of_mt_day.jpg",
           [_spr("mt", "smile", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Вот форма, переодевайся. Зимние вещи оставишь здесь."),
    _narr("Спорить бесполезно. Мне выдают летнюю форму, а пальто остаётся в домике вожатой."),
    _scene("int_house_of_mt_day_mt_sl", _ASSETS + "bg/int_house_of_mt_day.jpg",
           [_spr("mt", "normal", "pioneer", 0.5),
            _spr("sl", "normal", "pioneer", 0.75)]),
    _narr("В домик заглядывает Славя."),
    _scene("int_house_of_mt_day_mt_surprise2", _ASSETS + "bg/int_house_of_mt_day.jpg",
           [_spr("mt", "surprise", "pioneer", 0.5),
            _spr("sl", "normal", "pioneer", 0.75)]),
    _dlg("Ольга Дмитриевна", "Славя, покажи Семёну лагерь, когда он переоденется."),
    _scene("int_house_of_mt_day_mt_smile3", _ASSETS + "bg/int_house_of_mt_day.jpg",
           [_spr("mt", "smile", "pioneer", 0.5),
            _spr("sl", "normal", "pioneer", 0.75)]),
    _dlg("Ольга Дмитриевна", "И не опаздывайте к ужину."),
    _scene("int_house_of_mt_day_sl", _ASSETS + "bg/int_house_of_mt_day.jpg",
           [_spr("sl", "smile", "pioneer", 0.75)]),
    _narr("Вожатая уходит. Славя улыбается и тоже выходит, чтобы я мог переодеться."),
    _dlg("Славя", "Я подожду снаружи."),
    _bg("int_house_of_mt_day"),
    _narr("Переодеваюсь в пионерскую форму. В зеркале — подросток лет семнадцати. Отлично, просто отлично."),
    _bg("ext_houses_day"),
    _narr("Выхожу прогуляться по лагерю и подумать. У домиков меня окликают."),
    _scene("ext_houses_day_el_far", _ASSETS + "bg/ext_houses_day.jpg",
           [_spr("el", "normal", "pioneer", 0.5, far=True)]),
    _narr("Пионер в очках машет мне рукой."),
    _dlg("Пионер", "Эй, новенький!"),
    _scene("ext_houses_day_el", _ASSETS + "bg/ext_houses_day.jpg",
           [_spr("el", "grin", "pioneer", 0.5)]),
    _dlg("Пионер", "Я Электроник. Фамилия Сыроежкин, но все зовут Электроником."),
    _dlg("Семён", "Семён. А ты тут давно?"),
    _scene("ext_houses_day_el_smile", _ASSETS + "bg/ext_houses_day.jpg",
           [_spr("el", "smile", "pioneer", 0.5)]),
    _dlg("Электроник", "Пошли, всё покажу. Тут не заблудишься, если знать места."),
    _bg("ext_square_day"),
    _narr("На площади Электроник кого-то замечает."),
    _scene("ext_square_day_el_un", _ASSETS + "bg/ext_square_day.jpg",
           [_spr("el", "normal", "pioneer", 0.35),
            _spr("un", "normal", "pioneer", 0.65)]),
    _dlg("Электроник", "А это Лена. Лена, это Семён, он только приехал."),
    _dlg("Семён", "Привет."),
    _scene("ext_square_day_el_un_shy", _ASSETS + "bg/ext_square_day.jpg",
           [_spr("el", "normal", "pioneer", 0.35),
            _spr("un", "shy", "pioneer", 0.65)]),
    _dlg("Лена", "П-привет…"),
    _narr("Лена снова смущается, но хотя бы не убегает. Электроник ведёт меня дальше."),
    _bg("ext_dining_hall_away_day"),
    _narr("Дальше — столовая."),
    _scene("ext_dining_hall_away_day_el", _ASSETS + "bg/ext_dining_hall_away_day.jpg",
           [_spr("el", "normal", "pioneer", 0.5)]),
    _dlg("Электроник", "Вот столовая. Кормят нормально, не переживай."),
    _scene("ext_dining_hall_away_day_el_smile", _ASSETS + "bg/ext_dining_hall_away_day.jpg",
           [_spr("el", "smile", "pioneer", 0.5)]),
    _dlg("Электроник", "А ещё тут есть одна рыжая гроза…"),
    _scene("ext_dining_hall_away_day_el_dv", _ASSETS + "bg/ext_dining_hall_away_day.jpg",
           [_spr("el", "normal", "pioneer", 0.5),
            _spr("dv", "normal", "pioneer2", 0.25, far=True)]),
    _narr("Из-за угла появляется та самая рыжая девушка."),
    _scene("ext_dining_hall_away_day_el_scared", _ASSETS + "bg/ext_dining_hall_away_day.jpg",
           [_spr("el", "scared", "pioneer", 0.5),
            _spr("dv", "normal", "pioneer2", 0.25, far=True)]),
    _dlg("Электроник", "Это Алиса Двачевская. Только не вздумай называть её ДваЧе, она этого терпеть не может."),
    _scene("ext_dining_hall_away_day_dv_angry", _ASSETS + "bg/ext_dining_hall_away_day.jpg",
           [_spr("el", "scared", "pioneer", 0.5),
            _spr("dv", "angry", "pioneer2", 0.25, far=True)]),
    _dlg("Алиса", "Что ты сказал?!"),
    _scene("ext_dining_hall_away_day_el_shocked", _ASSETS + "bg/ext_dining_hall_away_day.jpg",
           [_spr("el", "shocked", "pioneer", 0.5),
            _spr("dv", "angry", "pioneer2", 0.25, far=True)]),
    _dlg("Электроник", "Я ничего! Семён, бежим!"),
    _scene("ext_dining_hall_away_day_dv", _ASSETS + "bg/ext_dining_hall_away_day.jpg",
           [_spr("dv", "angry", "pioneer2", 0.25, far=True)]),
    _narr("Электроник срывается с места, Алиса бросается за ним."),
    {"type": "route", "id": "day1_electronic"},
    _label("day1_electronic_run"),
    _bg("ext_square_day"),
    _narr("Бегу следом, сам не понимая зачем. Погоня уводит нас через площадь, и я быстро отстаю."),
    _narr("Электроник и Алиса исчезают. Я остаюсь один посреди лагеря."),
    _jump("day1_playground"),
    _label("day1_electronic_stay"),
    _scene("ext_dining_hall_away_day_dv_left", _ASSETS + "bg/ext_dining_hall_away_day.jpg",
           [_spr("dv", "angry", "pioneer2", 0.25)]),
    _narr("Остаюсь на месте. Алиса, пробегая мимо, останавливается на мгновение."),
    _dlg("Алиса", "А с тобой мы позже разберёмся!"),
    _dlg("Семён", "А я что? Я ничего!"),
    _narr("К словам добавляется вымученная виноватая улыбка. Она не отвечает и бежит догонять Электроника."),
    _bg("ext_dining_hall_away_day"),
    _narr("Алиса уходит. Дорога приводит меня к спортивной площадке."),
    _label("day1_playground"),
    _bg("ext_playground_day"),
    _narr("Футбольное поле. Кто-то гоняет мяч."),
    _scene("ext_playground_day_us", _ASSETS + "bg/ext_playground_day.jpg",
           [_spr("us", "laugh", "sport", 0.5, far=True)]),
    _dlg("Ульяна", "Новенький, давай с нами! Нам как раз игрока не хватает!"),
    _narr("Ульяна смеётся и машет мне. Играть в пионерской форме — так себе идея."),
    _dlg("Семён", "Не могу, у меня формы подходящей нет."),
    _bg("ext_playground_day"),
    _narr("Отказываюсь. Ульяна пожимает плечами и возвращается к игре."),
    _scene("black2", _ASSETS + "bg/int_bus_black.jpg"),
    _narr("Время идёт. Я брожу по лагерю и пытаюсь собрать в голове всё увиденное."),
    _bg("ext_square_day"),
    _narr("К вечеру сижу на площади. Лагерь, пионеры, Генда, райцентр — картина не складывается."),
    _narr("Из динамика звучит сигнал к ужину."),
    _bg("ext_dining_hall_away_day"),
    _narr("Иду к столовой. Меня встречает вожатая."),
    _scene("ext_dining_hall_away_day_mt_far", _ASSETS + "bg/ext_dining_hall_away_day.jpg",
           [_spr("mt", "normal", "pioneer", 0.5, far=True)]),
    _narr("Ольга Дмитриевна идёт мне навстречу."),
    _scene("ext_dining_hall_away_day_mt", _ASSETS + "bg/ext_dining_hall_away_day.jpg",
           [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Семён, пошли ужинать. Не отставай."),
    _bg("int_dining_hall_people_day"),
    _narr("В столовой шумно и пахнет едой. Пионеры рассаживаются по столам."),
    _scene("int_dining_hall_people_day_mt", _ASSETS + "bg/int_dining_hall_people_day.jpg",
           [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Садись пока здесь. И форму поправь."),
    _scene("int_dining_hall_people_day_mt_rage", _ASSETS + "bg/int_dining_hall_people_day.jpg",
           [_spr("mt", "rage", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Алиса! Это что за вид? Галстук где?"),
    _scene("int_dining_hall_people_day_dv", _ASSETS + "bg/int_dining_hall_people_day.jpg",
           [_spr("mt", "rage", "pioneer", 0.5),
            _spr("dv", "normal", "pioneer2", 0.25)]),
    _dlg("Алиса", "Да тут он, тут…"),
    _scene("int_dining_hall_people_day_dv_sad", _ASSETS + "bg/int_dining_hall_people_day.jpg",
           [_spr("mt", "rage", "pioneer", 0.5),
            _spr("dv", "sad", "pioneer2", 0.25)]),
    _dlg("Алиса", "Сейчас поправлю."),
    _scene("int_dining_hall_people_day_dv_pioneer", _ASSETS + "bg/int_dining_hall_people_day.jpg",
           [_spr("mt", "rage", "pioneer", 0.5),
            _spr("dv", "normal", "pioneer", 0.25)]),
    _narr("Алиса приводит форму в порядок и уходит за свой стол."),
    _scene("int_dining_hall_people_day_mt_normal", _ASSETS + "bg/int_dining_hall_people_day.jpg",
           [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Вот так. Семён, приятного аппетита."),
    _scene("int_dining_hall_people_day_mt_smile", _ASSETS + "bg/int_dining_hall_people_day.jpg",
           [_spr("mt", "smile", "pioneer", 0.5)]),
    _dlg("Семён", "Спасибо."),
    _bg("int_dining_hall_people_day"),
    _narr("Вожатая уходит. Рядом со мной садится Ульяна — и это, как выясняется, было ошибкой."),
    _scene("int_dining_hall_people_day_us", _ASSETS + "bg/int_dining_hall_people_day.jpg",
           [_spr("us", "normal", "pioneer", 0.5)]),
    _dlg("Ульяна", "Привет, новенький. Как первый день?"),
    _dlg("Семён", "Странно. Очень странно."),
    _scene("int_dining_hall_people_day_us_dontlike", _ASSETS + "bg/int_dining_hall_people_day.jpg",
           [_spr("us", "dontlike", "pioneer", 0.5)]),
    _dlg("Ульяна", "Ты какой-то скучный."),
    _scene("int_dining_hall_people_day_us_grin", _ASSETS + "bg/int_dining_hall_people_day.jpg",
           [_spr("us", "grin", "pioneer", 0.5)]),
    _dlg("Ульяна", "Ладно, я за добавкой."),
    _bg("int_dining_hall_people_day"),
    _narr("Ульяна уходит. Я смотрю в тарелку — котлеты нет. Пока я отвлекался, она её стащила."),
    _scene("int_dining_hall_people_day_us_grin2", _ASSETS + "bg/int_dining_hall_people_day.jpg",
           [_spr("us", "grin", "pioneer", 0.5)]),
    _narr("Ульяна возвращается и смотрит невинно, будто так и было."),
    _dlg("Семён", "Эй, а где моя котлета?"),
    {"type": "route", "id": "day1_cutlet"},
    _label("day1_cutlet_take"),
    _narr("Грозно смотрю на неё и уже тяну руку, чтобы отнять котлету."),
    _jump("day1_cutlet_after"),
    _label("day1_cutlet_leave"),
    _narr("Не пытаюсь отнимать. Ульяна всё равно смотрит с хитрым ожиданием."),
    _label("day1_cutlet_after"),
    _dlg("Ульяна", "Нету у меня её, смотри!"),
    _narr("Её тарелка пуста: ест она так же быстро, как ворует котлеты."),
    _scene("int_dining_hall_people_day_us_laugh", _ASSETS + "bg/int_dining_hall_people_day.jpg",
           [_spr("us", "laugh", "pioneer", 0.5)]),
    _dlg("Ульяна", "Ты не расстраивайся, сейчас что-нибудь придумаем!"),
    _bg("int_dining_hall_people_day"),
    _narr("Она ставит передо мной тарелку и смотрит слишком внимательно для человека с чистой совестью."),
    _cg("d1_food_normal"),
    _dlg("Ульяна", "Ешь давай, остынет."),
    _dlg("Семён", "Что-то ты слишком добрая…"),
    _cg("d1_food_skolop"),
    _narr("Поднимаю котлету — а под котлетой лежит сколопендра. Ужин испорчен окончательно."),
    _bg("int_dining_hall_people_day"),
    _dlg("Семён", "Ульяна!!!"),
    _scene("int_dining_hall_people_day_us_laugh2", _ASSETS + "bg/int_dining_hall_people_day.jpg",
           [_spr("us", "laugh2", "pioneer", 0.5, far=True)]),
    _narr("Ульяна хохочет и срывается с места."),
    _bg("ext_dining_hall_away_day"),
    _narr("Бросаюсь за ней из столовой."),
    _bg("ext_square_day"),
    _narr("Погоня идёт через площадь. Ульяна быстрее и знает все ходы."),
    _bg("ext_clubs_day"),
    _narr("Мимо кружков — и след её теряется."),
    _bg("ext_path_day"),
    _narr("Тропинка, лес, сумерки. Я сам не замечаю, как теряюсь."),
    _narr("Лагерь остался где-то позади, а вокруг только деревья и тишина."),
    _bg("ext_no_bus_sunset"),
    _narr("Выхожу к дороге у остановки. Автобуса нет и, похоже, не будет. Сижу и смотрю на пустую дорогу."),
    _narr("Мысли крутятся по кругу: автобус 410, зима, лето, лагерь из снов. Ответов нет, а ночь уже близко."),
    _bg("ext_no_bus_night"),
    _narr("Темнеет. Я всё ещё сижу у дороги, голодный и злой."),
    _scene("ext_no_bus_night_sl", _ASSETS + "bg/ext_no_bus_night.jpg",
           [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Славя", "Семён? Ты чего здесь сидишь?"),
    _dlg("Семён", "Автобус жду."),
    _scene("ext_no_bus_night_sl_smile", _ASSETS + "bg/ext_no_bus_night.jpg",
           [_spr("sl", "smile", "pioneer", 0.5)]),
    _dlg("Славя", "Автобуса сегодня не будет. И вообще, ты ужин пропустил."),
    _narr("Она знает про сколопендру. Видимо, весь лагерь уже в курсе."),
    _scene("ext_no_bus_night_sl_normal", _ASSETS + "bg/ext_no_bus_night.jpg",
           [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Славя", "Пошли, я тебя накормлю. У меня есть ключи от столовой."),
    _scene("ext_no_bus_night_sl_smile2", _ASSETS + "bg/ext_no_bus_night.jpg",
           [_spr("sl", "smile", "pioneer", 0.5)]),
    _dlg("Славя", "Не спать же голодным в первый день."),
    _bg("ext_square_night"),
    _narr("Идём через ночную площадь."),
    _scene("ext_square_night_sl", _ASSETS + "bg/ext_square_night.jpg",
           [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Славя", "Тихо только, все уже по домикам."),
    _bg("ext_dining_hall_away_night"),
    _narr("У столовой темно и пусто."),
    _bg("ext_dining_hall_near_night"),
    _narr("Подходим к двери. Замок на месте, но кто-то уже возится у входа."),
    _scene("ext_dining_hall_near_night_dv", _ASSETS + "bg/ext_dining_hall_near_night.jpg",
           [_spr("dv", "normal", "pioneer", 0.5)]),
    _narr("Алиса пытается вскрыть дверь, чтобы стащить булок с кефиром."),
    _dlg("Алиса", "Тихо! Ты чего тут делаешь?"),
    _dlg("Семён", "Сюда Славя идёт, с ключами."),
    _scene("ext_dining_hall_near_night_dv_angry", _ASSETS + "bg/ext_dining_hall_near_night.jpg",
           [_spr("dv", "angry", "pioneer", 0.5)]),
    _dlg("Алиса", "Что?! А раньше сказать не мог?"),
    _scene("ext_dining_hall_near_night_dv_smile", _ASSETS + "bg/ext_dining_hall_near_night.jpg",
           [_spr("dv", "smile", "pioneer", 0.5)]),
    _dlg("Алиса", "Ладно, я исчезла. Меня тут не было."),
    _scene("ext_dining_hall_near_night_dv_rage", _ASSETS + "bg/ext_dining_hall_near_night.jpg",
           [_spr("dv", "rage", "pioneer", 0.5)]),
    _dlg("Алиса", "И попробуй только рассказать!"),
    _bg("ext_dining_hall_near_night"),
    _narr("Алиса мгновенно исчезает в темноте. Славе о попытке взлома я ничего не рассказываю."),
    _scene("ext_dining_hall_near_night_sl", _ASSETS + "bg/ext_dining_hall_near_night.jpg",
           [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Славя", "Ну что, заходим?"),
    _bg("int_dining_hall_night"),
    _narr("Славя открывает столовую, и мы заходим в пустой тёмный зал."),
    _scene("int_dining_hall_night_sl", _ASSETS + "bg/int_dining_hall_night.jpg",
           [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Славя", "Садись, я сейчас принесу что-нибудь."),
    _bg("int_dining_hall_night"),
    _narr("Она уходит на кухню и возвращается с булками и кефиром."),
    _cg("d1_sl_dinner"),
    _narr("Мы ужинаем булками с кефиром в пустом зале. После всего дня это кажется почти домашним."),
    _cg("d1_sl_dinner_0"),
    _dlg("Славя", "Ну как тебе первый день в лагере?"),
    _dlg("Семён", "Странно. Но, наверное, удовлетворительно."),
    _cg("d1_sl_dinner"),
    _narr("Ловлю себя на мысли, что обитатели лагеря — обычные люди, а не часть какого-то заговора. От этого и легче, и страшнее."),
    _dlg("Славя", "Люди тут хорошие, освоишься."),
    _cg("d1_sl_dinner_0"),
    _dlg("Славя", "Как-нибудь сходим вместе на пляж."),
    _dlg("Семён", "Было бы неплохо."),
    _cg("d1_sl_dinner"),
    _dlg("Славя", "А теперь пора по домикам, поздно уже."),
    _cg("d1_sl_dinner_0"),
    _narr("Собираемся уходить. Славя уже у двери."),
    _scene("int_dining_hall_night_sl_smile", _ASSETS + "bg/int_dining_hall_night.jpg",
           [_spr("sl", "smile", "pioneer", 0.5)]),
    _dlg("Славя", "Спокойной ночи, Семён."),
    _scene("int_dining_hall_night_sl_laugh", _ASSETS + "bg/int_dining_hall_night.jpg",
           [_spr("sl", "laugh", "pioneer", 0.5)]),
    _narr("Она смеётся над чем-то своим и выходит."),
    _bg("int_dining_hall_night"),
    _narr("Внимание привлекает связка ключей, торчащая из двери столовой. Славя уже ушла, а где она живёт, я не знаю."),
    {"type": "route", "id": "day1_keys"},
    _label("day1_keys_take"),
    _narr("Беру ключи: завтра отдам, а то мало ли, что тут по ночам творится."),
    _jump("day1_after_keys"),
    _label("day1_keys_leave"),
    _narr("Не трогаю ключи. Зачем они мне, в конце концов?"),
    _label("day1_after_keys"),
    _bg("ext_dining_hall_near_night"),
    _narr("Выхожу из столовой в ночной лагерь."),
    _bg("ext_square_night"),
    _narr("Посидев немного на ночной площади, собираюсь идти в домик вожатой. И тут замечаю кого-то с книгой."),
    _scene("ext_square_night_un_far", _ASSETS + "bg/ext_square_night.jpg",
           [_spr("un", "normal", "pioneer", 0.5, far=True)]),
    _narr("Лена читает под фонарём — роман «Унесённые ветром»."),
    _scene("ext_square_night_un", _ASSETS + "bg/ext_square_night.jpg",
           [_spr("un", "normal", "pioneer", 0.5)]),
    _dlg("Семён", "Не спится?"),
    _scene("ext_square_night_un_surprise", _ASSETS + "bg/ext_square_night.jpg",
           [_spr("un", "surprise", "pioneer", 0.5)]),
    _narr("Лена вздрагивает от неожиданности."),
    _scene("ext_square_night_un_shy", _ASSETS + "bg/ext_square_night.jpg",
           [_spr("un", "shy", "pioneer", 0.5)]),
    _dlg("Лена", "Я… просто читаю."),
    {"type": "route", "id": "day1_book"},
    _label("day1_book_praise"),
    _dlg("Семён", "Хорошая книга. Классика."),
    _dlg("Лена", "Спасибо."),
    _jump("day1_book_after"),
    _label("day1_book_silent"),
    _narr("Ничего не говорю. Разговор всё равно не клеится."),
    _label("day1_book_after"),
    _scene("ext_square_night_un_normal", _ASSETS + "bg/ext_square_night.jpg",
           [_spr("un", "normal", "pioneer", 0.5)]),
    _dlg("Лена", "А ты почему не спишь?"),
    _dlg("Семён", "День был… насыщенный."),
    _scene("ext_square_night_un_surprise2", _ASSETS + "bg/ext_square_night.jpg",
           [_spr("un", "surprise", "pioneer", 0.5)]),
    _dlg("Лена", "Ты правда только сегодня приехал?"),
    _scene("ext_square_night_un_shy2", _ASSETS + "bg/ext_square_night.jpg",
           [_spr("un", "shy", "pioneer", 0.5)]),
    _narr("Мы немного разговариваем о книге и лагере. Лена постепенно перестаёт смущаться."),
    _scene("ext_square_night_un_smile", _ASSETS + "bg/ext_square_night.jpg",
           [_spr("un", "smile", "pioneer", 0.5)]),
    _dlg("Лена", "Ладно, мне пора. Спокойной ночи."),
    _scene("ext_square_night_un_normal2", _ASSETS + "bg/ext_square_night.jpg",
           [_spr("un", "normal", "pioneer", 0.5)]),
    _narr("Она собирается уходить."),
    _scene("ext_square_night_un_shy3", _ASSETS + "bg/ext_square_night.jpg",
           [_spr("un", "shy", "pioneer", 0.5)]),
    _dlg("Лена", "До завтра, Семён."),
    _bg("ext_square_night"),
    _narr("Лена уходит в темноту. Я остаюсь один на ночной площади."),
    _bg("ext_house_of_mt_night"),
    _narr("Возвращаюсь в домик вожатой поздно. Свет ещё горит."),
    _bg("int_house_of_mt_noitem_night"),
    _narr("Внутри тихо. Ольга Дмитриевна ещё не спит."),
    _scene("int_house_of_mt_noitem_night_mt", _ASSETS + "bg/int_house_of_mt_noitem_night.jpg",
           [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Семён, ты где пропадал? Уже поздно."),
    _dlg("Семён", "Гулял. А спать мне где?"),
    _scene("int_house_of_mt_noitem_night_mt_surprise", _ASSETS + "bg/int_house_of_mt_noitem_night.jpg",
           [_spr("mt", "surprise", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Здесь, конечно. Жить будешь со мной."),
    _scene("int_house_of_mt_noitem_night_mt_smile", _ASSETS + "bg/int_house_of_mt_noitem_night.jpg",
           [_spr("mt", "smile", "pioneer", 0.5)]),
    _narr("Новость так себе, но выбора у меня нет."),
    _dlg("Семён", "Жить с тобой? А ты сама не против?"),
    _scene("int_house_of_mt_noitem_night_mt_surprise2", _ASSETS + "bg/int_house_of_mt_noitem_night.jpg",
           [_spr("mt", "surprise", "pioneer", 0.5)]),
    _narr("Зря я сказал «ты»."),
    _scene("int_house_of_mt_noitem_night_mt_angry", _ASSETS + "bg/int_house_of_mt_noitem_night.jpg",
           [_spr("mt", "angry", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Семён! Пионеры должны уважать старших!"),
    _scene("int_house_of_mt_noitem_night_mt_rage", _ASSETS + "bg/int_house_of_mt_noitem_night.jpg",
           [_spr("mt", "rage", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Обращаться ко мне — на «вы»! Понял?"),
    _dlg("Семён", "Понял… Извините."),
    _scene("int_house_of_mt_noitem_night_mt_smile2", _ASSETS + "bg/int_house_of_mt_noitem_night.jpg",
           [_spr("mt", "smile", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Вот и хорошо. Ложись спать, завтра рано вставать."),
    _gif("anim_prolog1_off_sleep", _WAKE_GIF),
    _scene("black3", _ASSETS + "bg/int_bus_black.jpg"),
    _narr("Мы с ней почти одного возраста, но здесь я — пионер, а она — вожатая. Принимаю условия и ложусь спать."),
    _bg("ext_bus"),
    _narr("Во сне снова автобус 410 у ворот лагеря."),
    _bg("ext_square_day"),
    _narr("Потом — площадь и памятник Генде."),
    _scene("int_dining_hall_people_day_dream", _ASSETS + "bg/int_dining_hall_people_day.jpg",
           [_spr("us", "laugh", "pioneer", 0.5)]),
    _narr("Ульяна смеётся в столовой."),
    _scene("ext_boathouse_day_dream", _ASSETS + "bg/ext_boathouse_day.jpg",
           [_spr("sl", "smile", "swim", 0.5)]),
    _narr("Славя на пристани."),
    _scene("ext_square_night_dream", _ASSETS + "bg/ext_square_night.jpg",
           [_spr("un", "normal", "dress", 0.5)]),
    _narr("Лена на ночной площади."),
    _scene("ext_houses_day_dream", _ASSETS + "bg/ext_houses_day.jpg",
           [_spr("dv", "angry", "pioneer2", 0.5)]),
    _narr("Алиса между домиками. Лица и места первого дня кружатся, будто лагерь уже успел стать частью моей жизни."),
    _scene("black4", _ASSETS + "bg/int_bus_black.jpg"),
    _narr("<i>Так заканчивается первый день. Завтра начнётся второй.</i>"),
    _narr("<i>День второй.</i>"),
    _jump("day2_main1"),
]


# День второй, часть 1 (day2_main1 + карта локаций): структура, сцены,
# CG и появления спрайтов — как в day2.rpy строки 8-850, текст —
# близкий пересказ своими словами. Спрайты только sl/un/dv/us/mt/el;
# Мику, Шурик, Женя и Виола идут без спрайтов (только фон/CG и реплики).

DAY2_PART1_ROUTES = {
    "day2_map_choice": {
        "question": "<b>Обходной лист в руках. Куда отправиться сначала?</b>",
        "options": {
            "Музыкальный клуб": {"jump": "day2_musclub", "effects": {}},
            "Кружки": {"jump": "day2_clubs", "effects": {}},
            "Библиотека": {"jump": "day2_library", "effects": {}},
            "Медпункт": {"jump": "day2_aidpost", "effects": {}},
            "Столовая (обед)": {"jump": "day2_dinner", "effects": {"us_points": 1}},
        },
    },
    "day2_map_again": {
        "question": "<b>Куда дальше по обходному листу?</b>",
        "options": {
            "Музыкальный клуб": {"jump": "day2_musclub", "effects": {}},
            "Кружки": {"jump": "day2_clubs", "effects": {}},
            "Библиотека": {"jump": "day2_library", "effects": {}},
            "Медпункт": {"jump": "day2_aidpost", "effects": {}},
            "Столовая (обед)": {"jump": "day2_dinner", "effects": {"us_points": 1}},
            "Обход закончен — идти дальше": {"jump": "day2_main2", "effects": {}},
        },
    },
}

DAY2_PART1_NODES = [
    _label("day2_main1"),
    _gif("anim_prolog1_off_day2", _WAKE_GIF),
    _narr("<i>День второй.</i>"),
    _scene("black", _ASSETS + "bg/int_bus_black.jpg"),
    _narr("Ночью мне снится пустота: ни земли, ни неба, только я один во всей Вселенной, будто она свернулась обратно в точку перед самым началом."),
    _narr("И вот-вот что-то должно случиться. В тишине появляется голос — слов не разобрать, но он знакомый и шепчет ласково, как колыбельную."),
    _narr("Понимаю: это та самая незнакомка из автобуса, девушка из сна. Что она пытается сказать и кто она вообще?"),
    _bg("int_house_of_mt_day"),
    _narr("Просыпаюсь в домике вожатой. Солнце бьёт в глаза, время уже ближе к полудню."),
    _narr("Потянувшись, вспоминаю вчерашнее: автобус, лагерь, пионеры. Всё проносится перед глазами за несколько секунд."),
    _narr("И тут меня накрывает: неправильно не само положение, а моё отношение к нему. Вчера я спокойно беседовал с местными, шутил и лёг спать, будто так и надо."),
    _narr("По логике я должен был шарахаться от каждого шороха и не доверять никому. Вчерашняя лёгкость теперь кажется похмельной дымкой."),
    _narr("Как после хорошей пьянки: вечером всё казалось нормальным, утром выглядит кошмаром. Но прошлого не вернуть — возможно, я просто действовал по ситуации."),
    _narr("Осматриваюсь: домик Ольги Дмитриевны тот же, что вчера, никуда меня больше не забросило. Разве что на спинке кровати висит пионерская форма."),
    _narr("Кручу её в руках с недоверием, но надеваю: всё лучше, чем ходить в зимнем. Интересно, как я в этом выгляжу — наверное, как клоун."),
    _narr("Нужно зеркало. Находится оно на дверце шкафа."),
    _cg("d2_mirror"),
    _dlg("Семён", "Вот чёрт!.."),
    _narr("Отпрыгиваю от зеркала: оттуда смотрит какой-то подросток. Похож на меня, но не я."),
    _narr("Ни щетины, ни мешков под глазами, ни сутулости и смертельной усталости на лице. Неужели меня просто поменяли с кем-то телами?"),
    _narr("Приглядываюсь внимательнее — и узнаю себя самого, только образца конца школы. Ладно, хотя бы так."),
    _narr("Вожатая вчера это заметила и отчитала меня за неподобающее обращение. А я, человек в стрессе, слона-то и не приметил."),
    _bg("int_house_of_mt_day"),
    _narr("Вряд ли внешность что-то меняет. Судя по часам, завтрак давно прошёл — попробую найти еду в столовой, вчера со Славей ведь получилось."),
    _narr("От воспоминаний невольно улыбаюсь и выхожу на улицу."),
    _bg("ext_house_of_mt_day"),
    _narr("Яркое солнце, лёгкий ветерок. Давно я не чувствовал себя с утра так хорошо — проблемы на секунду растворились в редких белых облаках."),
    _narr("И тут словно из ниоткуда передо мной появляется Ольга Дмитриевна."),
    _bg("ext_house_of_mt_day", [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "С добрым утром, Семён!"),
    _dlg("Семён", "И вам доброе!"),
    _narr("Улыбаюсь, стараясь показать, что утро у меня и правда доброе."),
    _dlg("Ольга Дмитриевна", "Ты только вчера приехал, будить не стала. Но завтрак ты проспал, так что…"),
    _bg("ext_house_of_mt_day", [_spr("mt", "smile", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Ладно уж, держи!"),
    _narr("Она протягивает бумажный свёрток; по масляным пятнам понятно — внутри бутерброды."),
    _dlg("Семён", "Ой, спасибо большое!"),
    _bg("ext_house_of_mt_day", [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "А теперь марш умываться! Хотя подожди минутку."),
    _bg("ext_house_of_mt_day"),
    _narr("Вожатая забегает в домик и возвращается с небольшим пакетиком: зубная щётка, мыло, полотенце и что-то ещё."),
    _bg("ext_house_of_mt_day", [_spr("mt", "smile", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Пионер всегда должен быть чистым и опрятным! Давай галстук завяжу как следует, а то болтается. Потом сам научишься."),
    _dlg("Семён", "Может, не надо? Я же умываться иду."),
    _narr("Ещё зацеплюсь галстуком за кран — и всё."),
    _bg("ext_house_of_mt_day", [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Хорошо, тогда позже. И про линейку не забудь."),
    _dlg("Семён", "Какую ещё линейку?"),
    _bg("ext_house_of_mt_day", [_spr("mt", "angry", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "В каком смысле — какую?! Сегодня же понедельник!"),
    _narr("Странно, по моим подсчётам воскресенье. Впрочем, сдвинувшийся день недели — не самое страшное здесь."),
    _bg("ext_house_of_mt_day", [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Обычно линейка рано утром, до завтрака, но по понедельникам она в двенадцать. Не опаздывай!"),
    _dlg("Семён", "Понял. А где она проходит?"),
    _dlg("Ольга Дмитриевна", "На площади, разумеется!"),
    _narr("Спорить бессмысленно. Иду в сторону умывальников."),
    _bg("ext_washstand_day"),
    _narr("Отдельного душа и туалета ждать не приходится. Умывальник — причудливая жестяная черепашка на ножках-кранах с кафельным брюшком — выглядит удручающе."),
    _narr("Я не брезгливый, но тут понимаю: есть минимальный уровень привычного комфорта, без которого жить трудно. Теряешь обыденное — и понимаешь, каким оно было незаменимым."),
    _narr("Да чёрт с ним, выбирать всё равно не из чего."),
    _bg("ext_washstand2_day"),
    _narr("Вода ледяная. Руки помыть ещё можно, а умыться и прополоскать рот — уже подвиг."),
    _narr("Зубной пасты в пакетике нет, зато в полотенце завёрнута круглая коробочка — зубной порошок. Прелестно, ещё один плюс к версии, что я в прошлом."),
    _narr("Умываюсь быстро, во многом из-за ледяной воды."),
    _bg("ext_washstand_day"),
    _narr("Кто-то быстро идёт, почти бежит в мою сторону. Оборачиваюсь."),
    _bg("ext_washstand_day", [_spr("sl", "normal", "sport", 0.5)]),
    _narr("Передо мной Славя в спортивном костюме. Эта девочка, похоже, будет хорошо выглядеть в чём угодно — хоть в форме, хоть в купальнике, хоть в скафандре."),
    _bg("ext_washstand_day", [_spr("sl", "smile", "sport", 0.5)]),
    _dlg("Славя", "Физкульт-привет!"),
    _dlg("Семён", "Охай… то есть… доброе утро!"),
    _narr("Приветствие удаётся выбрать не сразу."),
    _bg("ext_washstand_day", [_spr("sl", "normal", "sport", 0.5)]),
    _dlg("Славя", "А почему на завтрак не пришёл?"),
    _dlg("Семён", "Проспал. Но Ольга Дмитриевна мне бутерброды принесла."),
    _narr("Говорю это так, будто горжусь достижением."),
    _bg("ext_washstand_day", [_spr("sl", "smile", "sport", 0.5)]),
    _dlg("Славя", "Тогда отлично! Про линейку не забудь."),
    _dlg("Семён", "Конечно, не забуду."),
    _narr("Забудешь тут."),
    _dlg("Славя", "Ладно, я побежала. Не скучай!"),
    _bg("ext_washstand_day"),
    _narr("Она машет на прощание и скрывается за поворотом. Линейка, судя по всему, через пару минут."),
    _narr("Стоит быстренько забежать домой, бросить умывальные принадлежности, съесть бутерброды — и на площадь."),
    _bg("ext_house_of_mt_day"),
    _narr("Распахиваю дверь домика вожатой и влетаю внутрь, как в последний вагон уходящего поезда."),
    _bg("ext_house_of_mt_day"),
    _narr("И тут же понимаю, что это было не лучшим решением: посреди комнаты стоит Ольга Дмитриевна — и переодевается."),
    _narr("Застываю как вкопанный, стараясь даже не дышать."),
    _bg("ext_house_of_mt_day"),
    _narr("Наконец вожатая меня замечает."),
    _dlg("Ольга Дмитриевна", "Семён!"),
    _narr("Тут же отворачиваюсь."),
    _dlg("Ольга Дмитриевна", "Стучаться надо! А теперь вон отсюда!"),
    _bg("ext_house_of_mt_day"),
    _narr("Да, неудобно получилось. Хотя зрелище, честно говоря, мне понравилось."),
    _narr("Через минуту выходит и сама Ольга Дмитриевна."),
    _bg("ext_house_of_mt_day", [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Вот, держи. Теперь это и твой дом тоже."),
    _narr("Она протягивает ключ, я кладу его в карман. Дом… Лагерь, если отбросить фантасмагорию, место неплохое, но назвать его домом после одного дня я не смогу — вряд ли смогу и через год."),
    _dlg("Ольга Дмитриевна", "Ладно, пошли, мы опаздываем."),
    _dlg("Семён", "А бутерброды как же?.."),
    _dlg("Ольга Дмитриевна", "По дороге съешь!"),
    _bg("ext_houses_day"),
    _narr("Идём вдоль домиков: я уплетаю бутерброды с колбасой, Ольга Дмитриевна трещит без умолку, как трансформатор. Меня сейчас не волнует ничего, кроме еды."),
    _bg("ext_houses_day", [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Ты всё понял?"),
    _dlg("Семён", "А? Что?"),
    _bg("ext_houses_day", [_spr("mt", "angry", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Ты меня не слушаешь!"),
    _dlg("Семён", "Простите…"),
    _bg("ext_houses_day", [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Сегодня начинается твоя новая пионерская жизнь, и ты должен сделать всё, чтобы она была счастливой!"),
    _dlg("Семён", "А, да, конечно…"),
    _bg("ext_houses_day", [_spr("mt", "surprise", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Я серьёзно! У пионера много обязанностей: общественная работа, помощь младшим, учёба, учёба и ещё раз учёба. Мы тут все одна большая семья, и тебе предстоит стать её частью."),
    _narr("Я готов расписаться где угодно, лишь бы не слушать эту лекцию."),
    _bg("ext_houses_day", [_spr("mt", "smile", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Надеюсь, после смены у тебя останутся самые лучшие воспоминания о лагере. На всю жизнь!"),
    _dlg("Семён", "А когда смена заканчивается?"),
    _bg("ext_houses_day", [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Что ты вечно глупости спрашиваешь?"),
    _narr("Ответов от неё не добиться, а жаль. Этот мир дружелюбен, но представиться так и не соизволил."),
    _narr("Как будто у нас негласное перемирие: он меня не трогает, но и вопросы задавать запрещено. Узнать бы хоть, где это «здесь»…"),
    _dlg("Ольга Дмитриевна", "Главное для тебя — провести время здесь с пользой."),
    _dlg("Семён", "Я постараюсь."),
    _narr("Разговор меня изрядно утомил. Наконец мы приходим на площадь."),
    _bg("ext_square_day"),
    _narr("Пионеры уже выстроились в шеренгу."),
    _bg("ext_square_day", [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Семён", "А что, ещё не все собрались?"),
    _dlg("Ольга Дмитриевна", "Да вроде все."),
    _narr("Она окидывает взглядом свой отряд."),
    _dlg("Ольга Дмитриевна", "Ладно, иди становись в строй."),
    _narr("Странно: если все здесь, почему она говорила, что спальных мест больше нет?"),
    _bg("ext_square_day"),
    _cg("d2_lineup"),
    _narr("Пока вожатая рассказывает план мероприятий на неделю, я осматриваю присутствующих: недалеко Электроник, чуть дальше Лена и Славя, в конце шеренги Ульянка и Алиса. Все знакомые на месте."),
    _narr("Ольга Дмитриевна говорит о спортивных соревнованиях, а я смотрю на памятник. Генда… Ни одного революционера с такой фамилией не вспоминается."),
    _narr("И поза у него странная — будто смотрит на всё с недоверием, если не с пренебрежением. Наверное, какой-то местный деятель."),
    _dlg("Славя", "О чём мечтаешь?"),
    _bg("ext_square_day", [_spr("mt", "normal", "pioneer", 0.25),
                           _spr("sl", "normal", "pioneer", 0.75)]),
    _narr("Славя выводит меня из раздумий. Рядом стоит Ольга Дмитриевна."),
    _dlg("Ольга Дмитриевна", "План на неделю запомнил?"),
    _dlg("Семён", "План? План я никогда не забуду!"),
    _bg("ext_square_day", [_spr("mt", "smile", "pioneer", 0.25),
                           _spr("sl", "normal", "pioneer", 0.75)]),
    _dlg("Ольга Дмитриевна", "Вот и отлично!"),
    _narr("Она смотрит на Славю."),
    _bg("ext_square_day", [_spr("mt", "normal", "pioneer", 0.25),
                           _spr("sl", "normal", "pioneer", 0.75)]),
    _dlg("Ольга Дмитриевна", "Принесла?"),
    _dlg("Славя", "Да, вот."),
    _narr("Славя протягивает мне листок."),
    _dlg("Ольга Дмитриевна", "Это обходной лист, тут четыре позиции. Сегодня нужно везде отметиться: записаться в клуб — кружки в здании кружков, музыкальный отдельно, — зайти в медпункт и в библиотеку. Всё понял?"),
    _dlg("Семён", "Да, понял."),
    _narr("Обходной — неплохой шанс что-нибудь выяснить: в этих местах я ещё не бывал."),
    _dlg("Ольга Дмитриевна", "Тогда начинай прямо сейчас."),
    _dlg("Семён", "А как же обед?"),
    _dlg("Ольга Дмитриевна", "Ничего страшного, я тебе ещё бутербродов принесу. Обходной важнее!"),
    _dlg("Славя", "Удачи тебе!"),
    _bg("ext_square_day"),
    _narr("Они уходят так быстро, что я и слова сказать не успеваю. Пропустил завтрак, теперь ещё и обед пропускать?"),
    _narr("Обед в час. Если пойду есть, могу не успеть в какое-нибудь место из списка. Ладно, в столовую пока всё равно рано."),
    {"type": "route", "id": "day2_map_choice"},

    _label("day2_musclub"),
    _bg("ext_musclub_day"),
    _narr("Музыкальный клуб — небольшое одноэтажное здание поодаль от остальных построек. Не раздумывая, открываю дверь и вхожу."),
    _bg("int_musclub_day"),
    _narr("Внутри целый оркестр: барабаны, гитары и даже рояль. Изучаю инструменты, пытаясь понять, из какого они времени, — и вдруг под роялем что-то шевелится."),
    _cg("d2_miku_piano2"),
    _narr("Девочка. Кажется, что-то ищет под роялем, стоя на четвереньках в такой позе, что я не сразу решаюсь заговорить."),
    _dlg("Семён", "Простите…"),
    _cg("d2_miku_piano"),
    _dlg("Девушка", "Ааа! Кто здесь?!"),
    _narr("Она пытается вскочить, но днище рояля оказывается непреодолимой преградой — глухой удар."),
    _dlg("Девушка", "Ай!"),
    _bg("int_musclub_day"),
    _narr("С трудом, но девочка выбирается из-под рояля."),
    _dlg("Семён", "Извини, что напугал…"),
    _dlg("Девушка", "Да ничего! Вижу, у тебя обходной — новенький, значит?"),
    _dlg("Семён", "А? Да, новенький."),
    _dlg("Девушка", "Меня Мику зовут."),
    _dlg("Мику", "Нет, честно-честно! Никто не верит, а меня правда так зовут. Мама у меня из Японии, папа с ней познакомился, когда строил там… ну, не строил, он инженер… атомную станцию! Или плотину… или мост… неважно!"),
    _narr("Она говорит с такой скоростью, что половину слов просто проглатывает."),
    _dlg("Семён", "А я Семён."),
    _dlg("Мику", "Отлично! Не хочешь к нам в клуб? Я тут пока одна, с тобой нас будет двое! Ты на чём-нибудь играть умеешь?"),
    _narr("Когда-то в своём отшельничестве я купил гитару и выучил пару аккордов, но забросил, как и всё, что требовало больше нескольких часов."),
    _dlg("Семён", "Знаешь, я как-то не планировал особо…"),
    _dlg("Мику", "Да ладно тебе, я научу! Хочешь на трубе? Или на скрипке? Я на всём умею, честно-честно!"),
    _narr("Спорить с девочкой-мультиинструменталистом бессмысленно: в ответ последует ещё одна пулемётная очередь слов."),
    _dlg("Семён", "Я подумаю. А пока подпиши, пожалуйста, обходной."),
    _dlg("Мику", "Да-да-да, конечно, давай! Ты заходи, не стесняйся! Я ещё и пою хорошо — послушаешь японские народные песни. Или, если не нравится, что-нибудь из современных шлягеров?"),
    _dlg("Семён", "Обязательно зайду… А сейчас мне пора, извини."),
    _dlg("Мику", "Конечно, приходи непременно…"),
    _bg("ext_musclub_day"),
    _narr("Окончание её фразы скрывается за закрытой дверью. С одной стороны, посидеть вечером, побренчать на гитаре неплохо, но в такой компании…"),
    _bg("ext_musclub_day", [_spr("dv", "normal", "pioneer2", 0.5)]),
    _narr("Поворачиваюсь уходить — и сталкиваюсь нос к носу с Алисой. Она смотрит на меня недобро."),
    _dlg("Алиса", "Зачем приходил?"),
    _dlg("Семён", "Обходной подписать…"),
    _dlg("Алиса", "Подписал?"),
    _dlg("Семён", "Да…"),
    _dlg("Алиса", "Тогда свободен!"),
    _bg("ext_musclub_day"),
    _narr("Алиса входит внутрь, а я поспешно покидаю это место."),
    _jump("day2_map_again"),

    _label("day2_clubs"),
    _bg("ext_clubs_day"),
    _narr("Иду к зданию кружков. Общественная работа мне никогда не нравилась: в школе я пропускал субботники под любым предлогом, в институте не рвался в студсовет, секции бокса и авиамоделирования не интересовали. Сюда я пришёл только отметиться."),
    _bg("int_clubs_male_day"),
    _narr("Внутри никого. Берлога юного робототехника: повсюду провода, платы, микросхемы, на столе осциллограф."),
    _narr("Из соседней комнаты слышатся голоса, и через секунду входят двое пионеров."),
    _bg("int_clubs_male_day", [_spr("el", "normal", "pioneer", 0.25)]),
    _narr("Одного узнаю — Электроник, второй мне незнаком."),
    _dlg("Электроник", "Привет, Семён! А мы тебя ждали."),
    _narr("Кажется, он знает всё и обо всех."),
    _dlg("Семён", "А чего это вы меня ждали?"),
    _dlg("Электроник", "Ну как же, ты же в наш клуб кибернетиков записываться пришёл, так?"),
    _narr("Ответить он мне не даёт."),
    _bg("int_clubs_male_day", [_spr("el", "smile", "pioneer", 0.25)]),
    _dlg("Электроник", "Знакомься, это Шурик, он у нас главный!"),
    _dlg("Семён", "Вас в клубе, полагаю, только двое?"),
    _bg("int_clubs_male_day", [_spr("el", "normal", "pioneer", 0.25)]),
    _dlg("Электроник", "Можешь считать, что уже трое."),
    _narr("Шурик подходит и уверенно протягивает руку. Лицо его почему-то кажется знакомым."),
    _dlg("Шурик", "Добро пожаловать в клуб!"),
    _dlg("Семён", "Угу…"),
    _dlg("Электроник", "Давай я тебе всё покажу! Не стесняйся, располагайся."),
    _dlg("Семён", "Да нет, ребята, я вообще-то…"),
    _dlg("Шурик", "Новым членам мы всегда рады."),
    _narr("Он произносит это так, что в голове невольно заиграл гимн Советского Союза. Удивительно, но слова я ещё помню — в первом классе была тетрадка с гимном на обороте."),
    _dlg("Семён", "Мне бы просто обходной лист подписать."),
    _bg("int_clubs_male_day", [_spr("el", "grin", "pioneer", 0.25)]),
    _dlg("Электроник", "Так запишись к нам, а мы и подпишем."),
    _narr("Он хитро улыбается. Я уже готовлюсь к долгому нудному разговору, как вдруг в комнату кто-то входит."),
    _bg("int_clubs_male_day", [_spr("el", "normal", "pioneer", 0.15),
                               _spr("sl", "normal", "pioneer", 0.5)]),
    _narr("Оборачиваюсь — Славя."),
    _dlg("Славя", "А, Семён! Надеюсь, они тебя тут не достают?"),
    _bg("int_clubs_male_day", [_spr("el", "normal", "pioneer", 0.15),
                               _spr("sl", "angry", "pioneer", 0.5)]),
    _narr("Она строго смотрит на будущих светил отечественного роботостроения."),
    _dlg("Славя", "А то я их знаю — они могут!"),
    _dlg("Семён", "Понимаешь, мне на самом деле просто обходной подписать надо…"),
    _narr("Решаю воспользоваться ситуацией."),
    _bg("int_clubs_male_day", [_spr("el", "normal", "pioneer", 0.15),
                               _spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Славя", "Так это не проблема, давай сюда."),
    _narr("Славя берёт листок и подходит к Шурику."),
    _dlg("Славя", "Подписывай!"),
    _dlg("Шурик", "Ну подожди, мы ещё не закончили…"),
    _bg("int_clubs_male_day", [_spr("el", "normal", "pioneer", 0.15),
                               _spr("sl", "angry", "pioneer", 0.5)]),
    _dlg("Славя", "Закончили! Подписывай!"),
    _narr("Она смотрит на него так, что возражать Шурик не решается. Он ставит свою закорючку, я благодарю Славю и с чистой совестью иду дальше."),
    _jump("day2_map_again"),

    _label("day2_library"),
    _bg("ext_library_day"),
    _narr("Читать я, конечно, люблю, но просиживать дни в библиотеке при нынешних обстоятельствах не планирую. Этот пункт стоит пройти побыстрее."),
    _bg("int_library_day"),
    _narr("Внутри всплывает яркое детское воспоминание: мне лет семь-восемь, мы с мамой в библиотеке, она выбирает учебные книжки, а я разглядываю комиксы и не понимаю, почему их нельзя забрать домой."),
    _narr("Понятия коллективной собственности тогда для меня не существовало — как и собственности вообще. Тем страннее это воспоминание здесь, в лагере, где коммунизм, похоже, построили за три года."),
    _narr("Советская символика повсюду, на полках в основном книги соответствующей тематики. Полное собрание сочинений Маркса — одна из последних вещей, за которые я взялся бы добровольно."),
    _narr("Но где же библиотекарь? Найти её оказывается несложно."),
    _cg("d2_micu_lib"),
    _narr("Короткая стрижка, толстые очки, довольно приятное лицо. Она так мило спит, что будить совсем не хочется."),
    _narr("Пожалуй, подожду: если через полчаса не проснётся, тогда уж придётся."),
    _bg("int_library_day"),
    _narr("Сидеть просто так скучно, беру с полки первую попавшуюся книгу — Шопенгауэр, «Мир как воля и представление». Открываю примерно на середине."),
    _narr("Читаю про человеческую жизнь как сплошные труды, нужду и страдание, про вину, заложенную в самом существовании, и про страх смерти, который удерживает нас в жизни вопреки всем её горестям."),
    _narr("Дальше — про то, что и влечение, заманившее нас в жизнь, столь же иллюзорно, а его чистейшее выражение — страстные взгляды влюблённых, в которых воля к жизни хочет благополучия для себя, для других, для всех."),
    _narr("В дверь стучат. Быстро закрываю книгу и ставлю на место. Отличная привычка — стучать, надо взять на вооружение."),
    _narr("В библиотеку входит Лена."),
    _bg("int_library_day", [_spr("un", "normal", "pioneer", 0.25)]),
    _dlg("Лена", "Ой…"),
    _bg("int_library_day", [_spr("un", "shy", "pioneer", 0.25)]),
    _dlg("Семён", "Привет!"),
    _narr("Улыбаюсь ей."),
    _dlg("Лена", "Привет. Я вот книжку пришла отдать…"),
    _narr("В руках у неё «Унесённые ветром», которую я видел вчера."),
    _dlg("Лена", "Ой, а Женя спит. Тогда я попозже зайду…"),
    _dlg("Женя", "Уже не сплю."),
    _narr("Удивлённо смотрю на библиотекаршу: она сидит за столом и пристально меня разглядывает."),
    _dlg("Женя", "А тебе чего надо?"),
    _dlg("Семён", "Мне бы обходной подписать…"),
    _dlg("Женя", "Давай сюда."),
    _narr("Библиотекарша быстро расписывается и протягивает листок. Вид у неё такой, что продолжать разговор не хочется."),
    _narr("Лена подходит и отдаёт ей книгу, я благодарю Женю и выхожу."),
    _jump("day2_map_again"),

    _label("day2_aidpost"),
    _bg("ext_aidpost_day"),
    _narr("И что я забыл в медпункте? Здоровье не шалит, местный воздух явно пошёл на пользу — чувствую себя бодрее обычного. Но раз надо, значит надо. Вхожу."),
    _bg("int_aidpost_day"),
    _narr("Обычный медпункт, в школе у нас был примерно такой же. За столом сидит женщина средних лет — очевидно, медсестра. Она оценивающе смотрит на меня и продолжает что-то писать."),
    _dlg("Медсестра", "Ну, здравствуй… пионер."),
    _narr("Говорит она, не отрываясь от своего занятия."),
    _dlg("Семён", "Добрый день… Мне бы вот…"),
    _dlg("Медсестра", "Ты присаживайся."),
    _narr("Оглядываю комнату."),
    _dlg("Медсестра", "На кушеточку."),
    _narr("Сажусь."),
    _dlg("Медсестра", "Раздевайся."),
    _narr("Всё это произносится совершенно ровным тоном."),
    _dlg("Семён", "Зачем?.."),
    _dlg("Медсестра", "Смотреть тебя будем, слушать, здоровье проверять. Меня, кстати, Виолетта зовут, но можешь звать просто Виолой."),
    _narr("Она поворачивается ко мне."),
    _dlg("Виола", "Ну, чего сидишь? Раздевайся."),
    _dlg("Семён", "Да я ни на что не жалуюсь. Мне бы вот обходной…"),
    _narr("Аккуратно протягиваю ей листок."),
    _dlg("Виола", "Потом."),
    _narr("Она снимает с шеи стетоскоп и, кажется, собирается меня им препарировать. Но тут в дверь стучат."),
    _narr("Медсестра нехотя отвечает."),
    _dlg("Виола", "Входите!"),
    _narr("Дверь моментально распахивается, и в комнату влетает Электроник."),
    _bg("int_aidpost_day", [_spr("el", "sad", "pioneer", 0.15, far=True)]),
    _dlg("Электроник", "Здрасьте! Я тут это… на футболе упал. Глупости, конечно, я бы и так, но меня Ольга Дмитриевна сюда отправила…"),
    _narr("Под глазом у Электроника здоровенный фингал. Что-то сомневаюсь, что такой можно заработать на футболе."),
    _dlg("Виола", "Садись, сейчас посмотрим."),
    _narr("Это уже ему. Потом она поворачивается ко мне."),
    _dlg("Виола", "А ты давай сюда свой обходной."),
    _narr("Медсестра быстро подписывает листок."),
    _dlg("Виола", "Если что заболит — сразу ко мне… пионер."),
    _narr("Ничего не отвечаю и выхожу, закрыв за собой дверь."),
    _bg("ext_aidpost_day"),
    _narr("Медсестра здесь, конечно, ещё та…"),
    _jump("day2_map_again"),

    _label("day2_dinner"),
    _bg("ext_dining_hall_away_day"),
    _narr("Решаю всё же пообедать. Обходной никуда не денется, подпишу потом, а желудок до ужина ждать явно не намерен. С этими мыслями вхожу в столовую."),
    _bg("int_dining_hall_day"),
    _narr("Внутри почти никого — большинство пионеров уже пообедало. Внушительная повариха выдаёт мне обед из трёх блюд: суп, гуляш с картошкой, сваренной по рецептам конца XV века, и компот."),
    _narr("Такому меню позавидовали бы лучшие рестораны мира, но мне плевать — голод сильнее. По сравнению с моими обычными пельменями с макаронами и дошираком это весьма неплохо."),
    _narr("Сажусь за первый попавшийся стол и сосредоточенно жую. Сосредоточенность длится недолго: кто-то бьёт меня по спине так, что я давлюсь."),
    _narr("Передо мной стоит Ульянка и торжествующе улыбается."),
    _bg("int_dining_hall_day", [_spr("us", "laugh", "pioneer", 0.5)]),
    _dlg("Семён", "Я тебя когда-нибудь удушу!"),
    _bg("int_dining_hall_day", [_spr("us", "laugh", "pioneer", 0.5)]),
    _dlg("Ульяна", "Не догонишь!"),
    _narr("Она показывает мне язык."),
    _bg("int_dining_hall_day", [_spr("us", "grin", "pioneer", 0.5)]),
    _dlg("Ульяна", "Один раз уже пытался — и не догнал же."),
    _dlg("Семён", "Хорошо, тогда я тебя где-нибудь подкараулю!"),
    _bg("int_dining_hall_day", [_spr("us", "surp2", "pioneer", 0.5)]),
    _dlg("Ульяна", "Так нечестно!"),
    _dlg("Семён", "Ты на себя посмотри, честная!"),
    _narr("Ухмыляюсь."),
    _bg("int_dining_hall_day", [_spr("us", "laugh", "pioneer", 0.5)]),
    _dlg("Ульяна", "Ладно, подожди, сейчас обед возьму и вернусь — вместе поедим."),
    _bg("int_dining_hall_day"),
    _narr("Не самая радужная перспектива. Стараюсь закончить обед побыстрее, но Ульянка возвращается буквально через полминуты."),
    _bg("int_dining_hall_day", [_spr("us", "smile", "pioneer", 0.5)]),
    _narr("На её тарелке огромный кусок жареного мяса и несколько отварных картофелин. По сравнению с моей королевской трапезой…"),
    _dlg("Семён", "Это ты как?.. Откуда?.."),
    _bg("int_dining_hall_day", [_spr("us", "laugh", "pioneer", 0.5)]),
    _dlg("Ульяна", "Уметь надо!"),
    _narr("Она улыбается во все свои тридцать два — или сколько их у неё там — зуба. Такого оскорбления я не потерплю."),
    _narr("Подшучивать над людьми я никогда толком не умел, в школе чаще прикалывались надо мной. Но отомстить как-то необходимо."),
    _dlg("Семён", "А если Ольга Дмитриевна узнает, что ты еду воруешь?"),
    _bg("int_dining_hall_day", [_spr("us", "surp2", "pioneer", 0.5)]),
    _dlg("Ульяна", "Так я не ворую!"),
    _narr("Возмущается Ульяна."),
    _dlg("Семён", "Это ты ей будешь рассказывать. Думаешь, поверит?"),
    _bg("int_dining_hall_day", [_spr("us", "surp2", "pioneer", 0.5)]),
    _dlg("Ульяна", "И откуда же она узнает?!"),
    _dlg("Семён", "Ну… это зависит от многих обстоятельств."),
    _bg("int_dining_hall_day", [_spr("us", "normal", "pioneer", 0.5)]),
    _dlg("Ульяна", "Например?"),
    _narr("Она внимательно смотрит на меня."),
    _dlg("Семён", "Принеси мне булочку. Сладкую."),
    _bg("int_dining_hall_day", [_spr("us", "shy", "pioneer", 0.5)]),
    _dlg("Ульяна", "Откуда же я тебе её возьму?"),
    _dlg("Семён", "Наверное, оттуда же, где взяла это."),
    _narr("Показываю на её тарелку. Ульянка мнётся."),
    _bg("int_dining_hall_day", [_spr("us", "angry", "pioneer", 0.5)]),
    _dlg("Ульяна", "Ладно. Но только одну!"),
    _bg("int_dining_hall_day", [_spr("us", "surp2", "pioneer", 0.5)]),
    _dlg("Ульяна", "И обещай, что после этого не расскажешь Ольге Дмитриевне!"),
    _dlg("Семён", "Слово пионера!"),
    _bg("int_dining_hall_day"),
    _narr("Она убегает в сторону буфета, а я, недолго думая, беру перечницу, откручиваю крышку и высыпаю всё содержимое Ульянке в компот."),
    _narr("Только заканчиваю — неугомонная девочка возвращается."),
    _bg("int_dining_hall_day", [_spr("us", "laugh", "pioneer", 0.5)]),
    _dlg("Ульяна", "Держи, вымогатель!"),
    _narr("Кажется, она ничего не заметила."),
    _dlg("Семён", "А теперь давай наперегонки: кто быстрее выпьет компот!"),
    _bg("int_dining_hall_day", [_spr("us", "surp2", "pioneer", 0.5)]),
    _dlg("Ульяна", "Что ещё за глупости!"),
    _dlg("Семён", "Почему глупости? Я выиграю, вот увидишь!"),
    _bg("int_dining_hall_day", [_spr("us", "angry", "pioneer", 0.5)]),
    _dlg("Ульяна", "Не буду я с тобой в детские игры играть."),
    _dlg("Семён", "Сама-то разве не ребёнок?"),
    _narr("Ехидно улыбаюсь."),
    _bg("int_dining_hall_day", [_spr("us", "angry", "pioneer", 0.5)]),
    _dlg("Ульяна", "Ах так! Ладно! Раз, два, три!"),
    _narr("Она не даёт мне даже взять чашку, а сама моментально, одним глотком, выпивает весь свой компот."),
    _bg("int_dining_hall_day", [_spr("us", "sad", "pioneer", 0.5)]),
    _narr("Через секунду на её лице выражение первобытного ужаса: щёки покраснели, глаза, кажется, готовы вылезти из орбит."),
    _bg("int_dining_hall_day"),
    _narr("Ульяна вскакивает и бежит к чайникам с водой, на ходу выкрикивая угрозы в мой адрес."),
    _dlg("Ульяна", "Ты! Ты! Ты…"),
    _narr("Решаю не дожидаться, пока она придёт в себя, и, посмеиваясь, выхожу из столовой, на ходу доедая булочку."),
    _jump("day2_map_again"),

    _label("day2_map_again"),
    _narr("Обходной лист всё ещё со мной. Куда отправиться дальше?"),
    {"type": "route", "id": "day2_map_again"},
]

# День второй, часть 2: day2_main2 — обходной сдан, ужин, вечер,
# карты: выбор со Славей/одному, спор с Алисой, начало турнира.
# Структура/сцены/CG/спрайты/выборы — как в day2.rpy (строки 851–1450
# локальной копии без пустых строк), текст — пересказ своими словами.
DAY2_PART2_ROUTES = {
    "day2_cards_choice": {
        "question": "<b>Славя предлагает сходить за картами вместе.</b>",
        "options": {
            "Пойти за картами со Славей": {
                "jump": "day2_cards_with_sl", "effects": {"sl_points": 1}},
            "Пойти одному": {
                "jump": "day2_cards_without_sl", "effects": {}},
        },
    },
    "day2_bet_choice": {
        "question": "<b>Алиса предлагает поспорить, что обыграет тебя в карты, "
                    "и грозит в противном случае всем рассказать, будто ты "
                    "к ней приставал.</b>",
        "options": {
            "Поспорить с Алисой": {
                "jump": "day2_dv_bet_yes",
                "effects": {"dv_points": 2, "un_points": -1}},
            "Не спорить с Алисой": {
                "jump": "day2_dv_bet_no",
                "effects": {"dv_points": -2, "un_points": 1}},
        },
    },
}

DAY2_PART2_NODES = [
    _label("day2_main2"),
    _bg("int_bus_black"),
    _narr("Все подписи на обходном листе собраны. Осталось отнести его Ольге Дмитриевне — и формальности на сегодня закончатся."),
    _bg("ext_house_of_mt_day", [_spr("mt", "normal", "pioneer", 0.5, far=True)]),
    _narr("Вожатая сидит у своего домика с книжкой. До образа идеальной пионерки, который она пытается слепить из меня, ей самой, похоже, далеко: её работа — пламенные речи на линейке, выговоры Ульяне и моё воспитание."),
    _bg("ext_house_of_mt_day", [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Семён", "Вот, держите…"),
    _narr("Протягиваю обходной. Она, даже не взглянув, суёт его в карман. Значит, можно было расписаться за всех самому и никуда не ходить."),
    _bg("ext_house_of_mt_day", [_spr("mt", "smile", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Молодец! Ну что, с нашей медсестрой уже познакомился?"),
    _dlg("Семён", "Да…"),
    _narr("От этого вопроса почему-то мурашки по коже."),
    _bg("ext_house_of_mt_day", [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "А в кружок какой записался?"),
    _dlg("Семён", "Пока ни в какой. Надо подумать."),
    _bg("ext_house_of_mt_day", [_spr("mt", "surprise", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Ну что же ты! Завтра обязательно куда-нибудь запишись!"),
    _narr("Конечно, всенепременно."),
    _bg("ext_house_of_mt_day", [_spr("mt", "normal", "pioneer", 0.5)]),
    _dlg("Ольга Дмитриевна", "Ладно, пора уже на ужин."),
    _narr("Наконец-то. Я давно проголодался."),
    _bg("ext_dining_hall_away_day"),
    _narr("Идём к столовой вдвоём. Солнце уже клонится к закату."),
    _bg("ext_dining_hall_near_day", [_spr("el", "normal", "pioneer", 0.15),
                                     _spr("dv", "normal", "pioneer", 0.85)]),
    _narr("На крыльце столовой уже собралась компания: Алиса, Электроник…"),
    _bg("ext_dining_hall_near_day", [_spr("el", "normal", "pioneer", 0.15),
                                     _spr("us", "normal", "pioneer", 0.35),
                                     _spr("sl", "normal", "pioneer", 0.65),
                                     _spr("dv", "normal", "pioneer", 0.85)]),
    _narr("…Ульяна и Славя. Подойдя ближе, слышу, о чём спорят."),
    _bg("ext_dining_hall_near_day", [_spr("el", "surprise", "pioneer", 0.15),
                                     _spr("us", "normal", "pioneer", 0.35),
                                     _spr("sl", "normal", "pioneer", 0.65),
                                     _spr("dv", "angry", "pioneer", 0.85)]),
    _dlg("Алиса", "И не смей больше называть меня ДваЧе, а то ещё получишь!"),
    _dlg("Электроник", "Да не называл я тебя так! Показалось тебе!"),
    _bg("ext_dining_hall_near_day", [_spr("el", "surprise", "pioneer", 0.15),
                                     _spr("us", "grin", "pioneer", 0.35),
                                     _spr("sl", "normal", "pioneer", 0.65),
                                     _spr("dv", "angry", "pioneer", 0.85)]),
    _dlg("Ульяна", "Называл, называл! Я всё слышала!"),
    _bg("ext_dining_hall_near_day", [_spr("el", "angry", "pioneer", 0.15),
                                     _spr("us", "grin", "pioneer", 0.35),
                                     _spr("sl", "normal", "pioneer", 0.65),
                                     _spr("dv", "angry", "pioneer", 0.85)]),
    _dlg("Электроник", "Тебя там вообще не было!"),
    _dlg("Ульяна", "А вот и была! В кустах сидела!"),
    _bg("ext_dining_hall_near_day", [_spr("el", "angry", "pioneer", 0.15),
                                     _spr("sl", "angry", "pioneer", 0.65),
                                     _spr("dv", "angry", "pioneer", 0.85)]),
    _narr("Ульяна куда-то исчезает, а Славя пытается разнять спорщиков."),
    _dlg("Славя", "Хватит вам! Прекратите!"),
    _narr("Значит, своё «боевое ранение» Электроник получил вовсе не на футболе. Хотя медсестра подлатала его на славу — от фингала и следа не осталось."),
    _bg("ext_dining_hall_near_day", [_spr("el", "angry", "pioneer", 0.15),
                                     _spr("mt", "normal", "pioneer", 0.5),
                                     _spr("sl", "angry", "pioneer", 0.65),
                                     _spr("dv", "angry", "pioneer", 0.85)]),
    _narr("Ольга Дмитриевна подходит выяснить, что за шум."),
    _dlg("Ольга Дмитриевна", "Что вы тут ругаетесь?"),
    _dlg("Славя", "Алиса Сыроежкину в глаз…"),
    _dlg("Алиса", "Ничего я не делала!"),
    _bg("ext_dining_hall_near_day", [_spr("el", "angry", "pioneer", 0.15),
                                     _spr("mt", "normal", "pioneer", 0.5),
                                     _spr("sl", "angry", "pioneer", 0.65)]),
    _narr("Алиса обиженно фыркает и уходит внутрь."),
    _dlg("Ольга Дмитриевна", "Ладно, пора ужинать."),
    _bg("int_dining_hall_people_day"),
    _narr("В столовую я захожу последним. Свободных мест почти не осталось: пара стульев рядом с Алисой — но лучше поголодать неделю, чем садиться к ней; место рядом с Ульяной — тоже сомнительное удовольствие. И ещё одно — рядом с Мику. Из трёх зол выбираю наименьшее."),
    _dlg("Семён", "Не возражаешь, если я тут присяду?"),
    _dlg("Мику", "Ой, да, конечно! То есть нет, не возражаю! То есть да, садись, конечно!"),
    _narr("Сажусь."),
    _dlg("Мику", "Смотри, сегодня гречка! Ты любишь гречку? И курица варёная! Я курицу вообще не люблю. Ну, то есть не то чтобы не люблю… Но если бы меня спросили, чего хочется больше всего, — бефстроганов или рагу… Нет, просто котлету! Или ромштекс! Ты любишь ромштексы?"),
    _dlg("Семён", "Я не особо привередливый."),
    _narr("И это чистая правда."),
    _dlg("Мику", "Понятно. А десерты мне здесь не очень нравятся. Я мороженое люблю! Ты любишь мороженое? Особенно пломбир «48 копеек», но и «Ленинградское» тоже. Ой, прости, я всё о себе! Может, ты эскимо больше любишь?"),
    _narr("Ужин в её компании превращается в пытку. А я не умею просто игнорировать собеседника — мы же за одним столом."),
    _dlg("Мику", "Знаешь, я однажды купила вафельный рожок, начала есть, а внутри — шуруп! Настоящий! Или болт… Я в них, честно говоря, не разбираюсь!"),
    _dlg("Мику", "Шурупы — это которыми гайки закручивают, а болты — те, что отвёрткой, да?"),
    _narr("Если бы существовал чемпионат по скоростному поеданию ужина, призовое место было бы моим."),
    _dlg("Семён", "Ладно, я пойду. Приятного аппетита!"),
    _narr("Встаю и иду к выходу. Мику что-то кричит вслед, но её слова тонут в шуме ужинающих пионеров."),
    _bg("ext_dining_hall_near_sunset"),
    _narr("Выхожу и сажусь на ступеньки — подождать, пока ужин уляжется, и посмотреть, как на лагерь опускается вечер."),
    _narr("Днём здесь всё кипит: смех, крики, беготня, игры, купания. Но с темнотой «Совёнок» преображается: звуки сменяет тишина, изредка нарушаемая сверчками и ночными птицами. Лагерь засыпает."),
    _narr("В каждой тени мерещится кто угодно — привидение, леший, зверь, — только не пионер. Местные строго живут по распорядку: днём лагерь во власти людей, ночью — сил природы. Это я понял ещё вчера."),
    _narr("Кто-то легонько хлопает меня по плечу. Оборачиваюсь."),
    _bg("ext_dining_hall_near_sunset", [_spr("el", "normal", "pioneer", 0.25)]),
    _narr("Электроник."),
    _dlg("Электроник", "Пойдём в карты играть."),
    _dlg("Семён", "В карты?"),
    _dlg("Электроник", "Да! Я новую игру придумал. Интере-е-есную!"),
    _dlg("Семён", "И какую же?"),
    _dlg("Электроник", "Сначала надо карты найти, потом расскажу."),
    _dlg("Семён", "Так ищи, в чём проблема?"),
    _bg("ext_dining_hall_near_sunset", [_spr("el", "upset", "pioneer", 0.25)]),
    _dlg("Электроник", "Они только у Ольги Дмитриевны есть, а она мне не даст…"),
    _dlg("Семён", "Почему?"),
    _dlg("Электроник", "Ну, в прошлый раз…"),
    _narr("На крыльцо выходят вожатая и Славя."),
    _bg("ext_dining_hall_near_sunset", [_spr("el", "normal", "pioneer", 0.25),
                                        _spr("mt", "normal", "pioneer", 0.5),
                                        _spr("sl", "normal", "pioneer", 0.75)]),
    _dlg("Электроник", "Ольга Дмитриевна! А Семён как раз хотел у вас карты попросить!"),
    _dlg("Семён", "Я вообще-то…"),
    _dlg("Ольга Дмитриевна", "Зачем?"),
    _bg("ext_dining_hall_near_sunset", [_spr("el", "smile", "pioneer", 0.25),
                                        _spr("mt", "normal", "pioneer", 0.5),
                                        _spr("sl", "normal", "pioneer", 0.75)]),
    _dlg("Электроник", "Мы новую игру придумали!"),
    _narr("Не «мы», а ты."),
    _bg("ext_dining_hall_near_sunset", [_spr("el", "smile", "pioneer", 0.25),
                                        _spr("mt", "surprise", "pioneer", 0.5),
                                        _spr("sl", "normal", "pioneer", 0.75)]),
    _dlg("Ольга Дмитриевна", "Что за игра?"),
    _dlg("Электроник", "Будут карты — покажу."),
    _bg("ext_dining_hall_near_sunset", [_spr("el", "smile", "pioneer", 0.25),
                                        _spr("mt", "sad", "pioneer", 0.5),
                                        _spr("sl", "normal", "pioneer", 0.75)]),
    _dlg("Ольга Дмитриевна", "Ох, не нравится мне эта затея… Но раз и Семён за, то, наверное, ничего страшного…"),
    _dlg("Семён", "Да я вообще-то…"),
    _bg("ext_dining_hall_near_sunset", [_spr("el", "smile", "pioneer", 0.25),
                                        _spr("mt", "sad", "pioneer", 0.5),
                                        _spr("sl", "smile", "pioneer", 0.75)]),
    _dlg("Славя", "Давайте я с ним схожу, принесу!"),
    {"type": "route", "id": "day2_cards_choice"},
    _label("day2_cards_with_sl"),
    _bg("ext_dining_hall_near_sunset", [_spr("el", "smile", "pioneer", 0.25),
                                        _spr("mt", "sad", "pioneer", 0.5),
                                        _spr("sl", "smile", "pioneer", 0.75)]),
    _dlg("Семён", "Если ты не против…"),
    _dlg("Славя", "Конечно! Пошли."),
    _bg("ext_houses_sunset"),
    _narr("Идём в сторону домика вожатой. Где-то на полпути Славя вдруг останавливается."),
    _bg("ext_houses_sunset", [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Славя", "Ой, я же совсем забыла: карты-то у меня!"),
    _narr("Очень вовремя."),
    _dlg("Семён", "А твой домик где?"),
    _bg("ext_houses_sunset", [_spr("sl", "smile", "pioneer", 0.5)]),
    _dlg("Славя", "Тут рядом, пойдём!"),
    _narr("Подходим к домику, больше похожему на вагончик."),
    _bg("ext_houses_sunset", [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Славя", "Подожди тут минутку, я сейчас!"),
    _bg("ext_houses_sunset"),
    _narr("Минуты ждать не приходится — она возвращается через пару секунд."),
    _bg("ext_houses_sunset", [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Славя", "Вот!"),
    _narr("Она показывает довольно потрёпанную колоду."),
    _dlg("Семён", "Краплёные, небось?"),
    _bg("ext_houses_sunset", [_spr("sl", "smile", "pioneer", 0.5)]),
    _dlg("Славя", "Жульничать неспортивно!"),
    _narr("А уж жульничать, не зная правил…"),
    _dlg("Славя", "Пойдём?"),
    _dlg("Семён", "Пойдём."),
    _bg("ext_houses_sunset"),
    _narr("На обратном пути решаю разговорить её — вдруг что-нибудь выясню."),
    _bg("ext_houses_sunset", [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Семён", "Ты давно приехала?"),
    _dlg("Славя", "Уже неделю здесь."),
    _dlg("Семён", "Понятно… А сама откуда?"),
    _dlg("Славя", "Я с севера."),
    _dlg("Семён", "А поточнее?"),
    _bg("ext_houses_sunset", [_spr("sl", "smile", "pioneer", 0.5)]),
    _dlg("Славя", "С холодного севера."),
    _narr("Она улыбается. Похоже, в этом лагере никто не отвечает даже на самые невинные вопросы. Пробую с другой стороны."),
    _dlg("Семён", "А что тебе нравится? Ну, увлечения твои?"),
    _bg("ext_houses_sunset", [_spr("sl", "smile2", "pioneer", 0.5)]),
    _dlg("Славя", "Ааа… Я природу люблю."),
    _narr("Сейчас она почему-то немногословна."),
    _dlg("Семён", "Природу?.. Хочешь натуралистом стать?"),
    _dlg("Славя", "Скорее краеведом. Всегда интересовалась историей родной страны."),
    _narr("Это действительно на неё похоже. Из всех местных она кажется единственной, в ком нет никаких загадок. А вдруг её тоже сюда забросило, и она, как и я, никому не доверяет до конца? Прощупываю почву."),
    _bg("ext_houses_sunset", [_spr("sl", "smile2", "pioneer", 0.5)]),
    _dlg("Семён", "А почему именно в этот лагерь поехала?"),
    _bg("ext_houses_sunset", [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Славя", "Родителям путёвку на работе дали."),
    _narr("Опять облом."),
    _dlg("Семён", "Ну а если бы выбор был?"),
    _dlg("Славя", "Здесь хорошо. Не думаю, что выбрала бы другое место: тут кажется, что становишься каким-то другим человеком!"),
    _narr("Мне такого совершенно не кажется."),
    _dlg("Семён", "В смысле «другим»?"),
    _dlg("Славя", "Ну, столько возможностей, столькому можно научиться, стольких людей узнать!"),
    _narr("Сейчас она рассуждает как вожатая, и это настораживает. Решаю пока прекратить расспросы."),
    _bg("ext_dining_hall_near_sunset", [_spr("sl", "normal", "pioneer", 0.35),
                                        _spr("mt", "normal", "pioneer", 0.65)]),
    _narr("Когда мы возвращаемся, Ольга Дмитриевна говорит Славе:"),
    _dlg("Ольга Дмитриевна", "Я же вспомнила, что карты у тебя!"),
    _dlg("Славя", "Да ничего, мы принесли."),
    _bg("ext_dining_hall_near_sunset", [_spr("sl", "normal", "pioneer", 0.35),
                                        _spr("mt", "smile", "pioneer", 0.65)]),
    _dlg("Ольга Дмитриевна", "Ну и отлично!"),
    _jump("day2_pre_cards"),
    _label("day2_cards_without_sl"),
    _bg("ext_dining_hall_near_sunset", [_spr("el", "smile", "pioneer", 0.25),
                                        _spr("mt", "sad", "pioneer", 0.5),
                                        _spr("sl", "normal", "pioneer", 0.75)]),
    _dlg("Семён", "Да я и один могу сходить…"),
    _bg("ext_dining_hall_near_sunset", [_spr("el", "smile", "pioneer", 0.25),
                                        _spr("mt", "normal", "pioneer", 0.5),
                                        _spr("sl", "normal", "pioneer", 0.75)]),
    _dlg("Ольга Дмитриевна", "Ладно. Возьмёшь у меня в домике, в ящике стола."),
    _narr("Направляюсь к домику вожатой."),
    _bg("ext_houses_sunset"),
    _narr("И зачем я вообще согласился? Хотя какие были варианты: ночью здесь делать нечего, а так хоть развлекусь. Правда, в голове крутится мысль, что сейчас не лучшее время для развлечений."),
    _narr("С другой стороны, если здесь есть лагерь и пионеры — значит, это кому-то надо. А ответы логичнее искать именно тут, а не в лесах и полях. И прямо сейчас «ответы» собираются играть в карты…"),
    _bg("int_house_of_mt_sunset"),
    _narr("Открываю дверь своим ключом и захожу. К моему удивлению, карт в ящике стола нет. Там нашлось всё что угодно: ножи, вилки, чашки, тарелки, клейкая лента, ножницы, садовые перчатки, моток верёвки, целлофановые пакеты, карандаш и пара сломанных ручек. Но только не карты."),
    _narr("Может, в шкафу? Там в основном одежда Ольги Дмитриевны, но внимание привлекает маленький ящичек с замочной скважиной. Тяну — не открывается. Интересно, что она там прячет? Взламывать — явно не лучшая идея, тем более не факт, что карты внутри."),
    _narr("Я уже собираюсь уходить, как в кармане что-то звенит. Ключи, которые вчера забыла Славя. А что, если… Некоторое время стою в раздумьях, потом подхожу к шкафу и прикидываю, какой ключ подойдёт к замку."),
    _narr("На успех рассчитывать не стоит: с какой стати у Слави ключ от личного ящика вожатой? Но, к моему удивлению, замок приветливо проворачивается. Я уже тянусь к ручке…"),
    _narr("…как вдруг сзади хлопает дверь. Подскакиваю, резко оборачиваюсь — в домике никого. Наверное, ветер. Выглядываю на улицу: ни единой живой души. Ничего страшного вроде не произошло, но не по себе."),
    _narr("Тщательно осмотрев соседние кусты, решаю закончить начатое и узнать все страшные секреты вожатой…"),
    _dlg("Славя", "Семён, что ты тут так долго?"),
    _bg("int_house_of_mt_sunset", [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Семён", "А… я… да…"),
    _narr("Трясущимися руками стараюсь побыстрее закрыть ящик и вынуть ключ. Славя подходит ближе."),
    _bg("int_house_of_mt_sunset", [_spr("sl", "smile", "pioneer", 0.5)]),
    _dlg("Славя", "Ой, мои ключи! А я их обыскалась! Где ты…"),
    _dlg("Семён", "Да вот по дороге… В кустах валялись…"),
    _narr("Слава богу, успел замести следы."),
    _dlg("Семён", "Пойдём?"),
    _narr("Больше всего сейчас хочется поскорее убраться отсюда и забыть о попытке вторжения в чужую личную жизнь."),
    _bg("ext_dining_hall_near_sunset", [_spr("sl", "normal", "pioneer", 0.25),
                                        _spr("mt", "normal", "pioneer", 0.75)]),
    _narr("Когда я возвращаюсь к столовой, Ольга Дмитриевна с невозмутимым видом сообщает:"),
    _dlg("Ольга Дмитриевна", "Ой, извини, а карты у Слави в домике были. Пока ты ходил, она сбегала."),
    _bg("ext_dining_hall_near_sunset", [_spr("sl", "smile2", "pioneer", 0.25),
                                        _spr("mt", "normal", "pioneer", 0.75)]),
    _narr("Смотрю на Славю — она виновато улыбается. Да ладно уж, не беспокойтесь обо мне…"),
    _jump("day2_pre_cards"),
    _label("day2_pre_cards"),
    _bg("ext_dining_hall_near_sunset"),
    _narr("Славя и Ольга Дмитриевна заходят внутрь. Я уже собираюсь за ними, как вдруг кто-то резко дёргает меня за руку."),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "normal", "pioneer", 0.5)]),
    _narr("Алиса. Она смотрит так, что мурашки бегут по спине."),
    _dlg("Семён", "Тебе что-то нужно?"),
    _narr("Спрашиваю осторожно."),
    _dlg("Алиса", "Что, тоже собираешься участвовать в этой дурацкой игре?"),
    _dlg("Семён", "Ну… да, а что такого?"),
    _dlg("Алиса", "Нет, ничего."),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "smile", "pioneer", 0.5)]),
    _narr("Она уже собирается уходить, но вдруг оборачивается и, улыбнувшись, внимательно смотрит на меня."),
    _dlg("Алиса", "А в карты-то играть умеешь?"),
    _dlg("Семён", "Умею немного."),
    _narr("Никак не пойму, что ей от меня нужно."),
    _dlg("Алиса", "В дурака, небось, и всё?"),
    _narr("Ты-то как будто звезда покера."),
    _dlg("Семён", "Ну, в принципе, да…"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "normal", "pioneer", 0.5)]),
    _dlg("Алиса", "Значит, шансов у тебя тут никаких."),
    _dlg("Семён", "Почему?"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "angry", "pioneer", 0.5)]),
    _dlg("Алиса", "По кочану!"),
    _dlg("Семён", "То есть ты правила знаешь?"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "smile", "pioneer", 0.5)]),
    _dlg("Алиса", "Конечно!"),
    _dlg("Семён", "Ну, значит, у тебя будет преимущество."),
    _narr("Смысла продолжать разговор не вижу и делаю несколько шагов к двери."),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "angry", "pioneer", 0.5)]),
    _dlg("Алиса", "Что ты всё уйти-то пытаешься?!"),
    _narr("А о чём, собственно, ещё говорить?"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "smile", "pioneer", 0.5)]),
    _dlg("Алиса", "Давай поспорим."),
    _dlg("Семён", "Ты про что?"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "normal", "pioneer", 0.5)]),
    _dlg("Алиса", "Какой же ты тупой! Про карты, про что же ещё!"),
    _dlg("Семён", "И каков предмет спора?"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "smile", "pioneer", 0.5)]),
    _dlg("Алиса", "Что я тебя обыграю!"),
    _dlg("Семён", "Ну, это самый вероятный исход."),
    _narr("Соглашаюсь спокойно."),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "normal", "pioneer", 0.5)]),
    _dlg("Алиса", "Значит, боишься?"),
    _dlg("Семён", "Не боюсь… Просто не привык спорить, когда не уверен."),
    _dlg("Алиса", "И рисковать ты тоже не привык."),
    _narr("Сама наблюдательность."),
    _dlg("Семён", "Ладно, тогда я…"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "angry", "pioneer", 0.5)]),
    _dlg("Алиса", "Нет уж!"),
    _dlg("Семён", "Ну что ещё?"),
    _narr("Обессиленно вздыхаю. Алиса начинает надоедать пустой болтовнёй о бессмысленном споре."),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "grin", "pioneer", 0.5)]),
    _dlg("Алиса", "Если не согласишься спорить, я всем расскажу, что ты ко мне приставал!"),
    _dlg("Семён", "Что?!"),
    _dlg("Алиса", "Что слышал!"),
    _narr("Да, пожалуй, она вполне может…"),
    _dlg("Семён", "Но это же глупо! Тебе никто не поверит: я здесь неполных два дня, да и вообще…"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "normal", "pioneer", 0.5)]),
    _dlg("Алиса", "Хочешь проверить?"),
    _dlg("Семён", "Ну, предположим… И что будет, если я выиграю?"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "smile", "pioneer", 0.5)]),
    _dlg("Алиса", "Я никому ничего не скажу."),
    _dlg("Семён", "А если проиграю?"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "normal", "pioneer", 0.5)]),
    _dlg("Алиса", "Какой же ты тупой! Расскажу, что приставал, говорила же уже."),
    _dlg("Семён", "То есть мне надо доказать, что я не делал того, чего и так не делал?"),
    _dlg("Алиса", "Считай как хочешь."),
    _narr("Выбор непростой. Соглашаться глупо: правил я не знаю, азартные игры — не мой конёк. Но она вполне может сильно осложнить мне жизнь в лагере. Хотя можно ли ей верить? Даже если выиграю, не выполнит ли она угрозу всё равно?"),
    _dlg("Алиса", "Так что решил?"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "normal", "pioneer", 0.5),
                                        _spr("un", "normal", "pioneer", 0.75)]),
    _narr("Я уже собираюсь ответить, как из-за спины бесшумно выныривает Лена."),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "angry", "pioneer", 0.5),
                                        _spr("un", "normal", "pioneer", 0.75)]),
    _dlg("Алиса", "Чего тебе?"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "angry", "pioneer", 0.5),
                                        _spr("un", "scared", "pioneer", 0.75)]),
    _dlg("Лена", "Ничего…"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "angry", "pioneer", 0.5)]),
    _narr("Лена спешно заходит в столовую."),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "normal", "pioneer", 0.5)]),
    _dlg("Алиса", "Ну?"),
    {"type": "route", "id": "day2_bet_choice"},
    _label("day2_dv_bet_yes"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "normal", "pioneer", 0.5)]),
    _narr("Возможно, я ещё сто раз пожалею об этом…"),
    _dlg("Семён", "Ладно, идёт!"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "smile", "pioneer", 0.5)]),
    _narr("Она улыбается."),
    _dlg("Семён", "Только если я выиграю…"),
    _dlg("Алиса", "Да-да, всё честно, без обмана!"),
    _bg("ext_dining_hall_near_sunset"),
    _narr("Алиса поднимается по лестнице и входит внутрь. И зачем я во всё это ввязался? Может, уверился, что она в любом случае найдёт способ испортить мне жизнь, раз уж решила…"),
    _jump("day2_cards"),
    _label("day2_dv_bet_no"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "normal", "pioneer", 0.5)]),
    _narr("Нет, ни в какие глупые авантюры я пускаться не намерен!"),
    _dlg("Семён", "Извини уж…"),
    _bg("ext_dining_hall_near_sunset", [_spr("dv", "angry", "pioneer", 0.5)]),
    _dlg("Алиса", "Слабак!"),
    _narr("Она фыркает, поднимается по ступенькам и у самой двери бросает:"),
    _dlg("Алиса", "Готовься к последствиям!"),
    _bg("ext_dining_hall_near_sunset"),
    _narr("Последствиям?.. Вдруг я поступил неправильно? Она ведь может до предела осложнить мою жизнь здесь. Но с другой стороны, права на опрометчивые шаги у меня просто нет."),
    _jump("day2_cards"),
    _label("day2_cards"),
    _bg("int_dining_hall_sunset"),
    _narr("Тяжело вздохнув, иду за ней в столовую. Внутри всё уже готово: пионеры толпятся и весело болтают, столы сдвинуты к стенам, чтобы освободить место игрокам и зрителям."),
    _narr("Осматриваюсь. В дальнем углу что-то происходит: подхожу ближе и вижу большой лист ватмана с какой-то схемой."),
    _bg("int_dining_hall_day"),
    _narr("В списке участников обнаруживается и моё имя."),
    _dlg("Семён", "Эй, и кто это всё придумал?"),
    _narr("Толкаю стоящего рядом Электроника."),
    _dlg("Электроник", "Конечно же, ваш покорный слуга!"),
    _narr("Он отвешивает поклон, от которого меня передёргивает."),
    _dlg("Семён", "Ну и зачем меня сюда включили?"),
    _narr("Спрашиваю разочарованно. Ещё пару секунд назад оставалась надежда, что участвовать не придётся и можно будет легально улизнуть от спора с Алисой — или не дать ей повода мстить за отказ. Теперь этой надежды нет."),
    _dlg("Электроник", "Так распорядился слепой жребий."),
    _narr("Хороший жребий: со всеми участниками я так или иначе уже познакомился, хотя пионеров тут ещё не один десяток. Меня охватывает тревога — то чувство, будто за тобой наблюдают в пустой закрытой комнате без окон."),
    _bg("int_dining_hall_sunset", [_spr("el", "normal", "pioneer", 0.5)]),
    _dlg("Семён", "А призы какие-нибудь будут?"),
    _narr("Спрашиваю лениво — может, просто хочется отвлечься бессмысленным разговором."),
    _bg("int_dining_hall_sunset", [_spr("us", "grin", "pioneer", 0.25),
                                   _spr("el", "normal", "pioneer", 0.5)]),
    _narr("Электроник только собирается ответить, как откуда ни возьмись появляется Ульянка и начинает прыгать вокруг него."),
    _dlg("Ульяна", "Призы-призы!"),
    _bg("int_dining_hall_sunset", [_spr("el", "normal", "pioneer", 0.5),
                                   _spr("us", "grin", "pioneer", 0.75)]),
    _dlg("Ульяна", "Я что-то слышала про призы!"),
    _dlg("Семён", "Знаешь, какой главный принцип Олимпийских игр?"),
    _bg("int_dining_hall_sunset", [_spr("el", "normal", "pioneer", 0.5),
                                   _spr("us", "laugh", "pioneer", 0.75)]),
    _dlg("Ульяна", "Нет, какой?"),
    _dlg("Семён", "Вот вырастешь — узнаешь!"),
    _bg("int_dining_hall_sunset", [_spr("us", "dontlike", "pioneer", 0.25),
                                   _spr("el", "normal", "pioneer", 0.5)]),
    _narr("Она надувает губы и тычет Электроника в бок."),
    _dlg("Ульяна", "Так призы будут?"),
    _bg("int_dining_hall_sunset", [_spr("us", "dontlike", "pioneer", 0.25),
                                   _spr("el", "surprise", "pioneer", 0.5)]),
    _dlg("Электроник", "Ну… Я не знаю. Это не от меня зависит."),
    _narr("Он обречённо разводит руками. А ведь правда: раз затеяли эту дурацкую игру, могли бы хоть шоколадными медалями озаботиться."),
    _bg("int_dining_hall_sunset", [_spr("el", "surprise", "pioneer", 0.5)]),
    _narr("Ульянка неожиданно срывается с места и куда-то убегает. Мне бы чуток её оптимизма…"),
    _dlg("Семён", "Ну так что, правила объяснишь?"),
    _bg("int_dining_hall_sunset", [_spr("el", "normal", "pioneer", 0.5)]),
    _dlg("Электроник", "Всему своё время! Ещё не все собрались."),
    _narr("Окидываю столовую взглядом: Алиса, Славя, Лена, Мику и Шурик на месте."),
    _dlg("Семён", "Вроде бы все…"),
    _bg("int_dining_hall_sunset", [_spr("el", "surprise", "pioneer", 0.5)]),
    _dlg("Электроник", "Как же! Жени нет!"),
    _narr("Мне кажется, он говорит это несколько взволнованно."),
    _dlg("Семён", "Ну нет и нет, что теперь? Поставь вместо неё кого-нибудь другого."),
    _dlg("Электроник", "Нельзя…"),
    _narr("Он тянет каждую букву. Уточнять, почему нельзя, я не стану."),
    _dlg("Семён", "Ну сходи тогда за ней, что ли."),
    _bg("int_dining_hall_sunset", [_spr("el", "normal", "pioneer", 0.5),
                                   _spr("mt", "normal", "pioneer", 0.75)]),
    _dlg("Ольга Дмитриевна", "Не надо ему никуда ходить: он организатор, ему не положено!"),
    _narr("Вожатая возникает рядом словно из-под земли."),
    _bg("int_dining_hall_sunset", [_spr("el", "upset", "pioneer", 0.5),
                                   _spr("mt", "normal", "pioneer", 0.75)]),
    _dlg("Электроник", "Но Ольга Дмитриевна!"),
    _narr("Взмолился Электроник."),
    _bg("int_dining_hall_sunset", [_spr("el", "upset", "pioneer", 0.5),
                                   _spr("mt", "smile", "pioneer", 0.75)]),
    _dlg("Ольга Дмитриевна", "Семён сходит. Так, Семён?"),
    _narr("Она смотрит на меня и улыбается. Конечно, всегда я…"),
    _dlg("Семён", "А где она?"),
    _bg("int_dining_hall_sunset", [_spr("el", "upset", "pioneer", 0.5),
                                   _spr("mt", "normal", "pioneer", 0.75)]),
    _dlg("Ольга Дмитриевна", "Наверное, в библиотеке."),
    _dlg("Семён", "Ладно…"),
    _narr("Протягиваю я и направляюсь к дверям."),
    _bg("int_dining_hall_sunset"),
    _dlg("Электроник", "Только быстрее!"),
    _narr("Донёсся вслед его крик."),
    _bg("ext_dining_hall_away_sunset"),
    _narr("Скоро уже ночь. Не спеша, стараясь убить как можно больше времени, иду в сторону библиотеки."),
    _jump("day2_cards_game"),
]

# День второй, часть 3: карточная игра (строки 1450-2016 day2.rpy).
# Структура, порядок сцен/фонов/CG и ветвления — как в скрипте;
# текст — близкий пересказ своими словами. Мини-игра упрощена до
# выбора исхода каждой партии (победа / поражение / ничья-переигровка),
# как в скрипте: Лена -> Ульяна -> реванш с Ульяной -> Алиса.
# day2_card_result: +1 за каждый пройденный тур (Лена, реванш с
# Ульяной, Алиса), итог 0..3, как day2_card_result в скрипте.
# Спрайта Жени (mz) в наборе нет — её реплики идут без спрайта.
DAY2_PART3_NODES = [
    _label("day2_cards_game"),
    _dlg("Электроник", "Только не задерживайся!"),
    _narr("Крик Электроника долетает уже мне в спину."),
    _bg("ext_dining_hall_away_sunset"),
    _narr("Вечер густеет, до ночи недалеко. Я нарочно не тороплюсь и тяну время по дороге к библиотеке."),
    _bg("ext_square_sunset"),
    _narr("Но Женя находится раньше: сидит на скамейке на площади и смотрит куда-то в сторону молчаливого Генды."),
    _dlg("Семён", "Ты чего здесь сидишь? Тебя все ищут!"),
    _dlg("Женя", "Сижу, сам видишь."),
    _narr("Она хмурится и явно не собирается никуда идти."),
    _dlg("Семён", "Пошли скорее, все ждут."),
    _dlg("Женя", "Не хочу."),
    _narr("Женя отворачивается. Я сажусь рядом."),
    _dlg("Семён", "Слушай, мне самому вся эта затея не по душе, но подводить всех как-то нехорошо."),
    _narr("Слова звучат так, будто их произносит кто-то другой. Ещё пару дней назад я бы такое не сказал."),
    _dlg("Женя", "То есть правда только меня и ждут?"),
    _dlg("Семён", "Да, именно тебя."),
    _dlg("Женя", "Всё равно не пойду!"),
    _narr("Она снова хмурится и отворачивается."),
    _dlg("Семён", "Но почему?"),
    _dlg("Женя", "Я в карты играть не умею..."),
    _dlg("Семён", "И что с того? Я правил тоже не знаю."),
    _dlg("Женя", "И как тогда играть?"),
    _dlg("Семён", "Ты умеешь только то, про что в книжках читала?"),
    _dlg("Женя", "Конечно."),
    _narr("Она смотрит на меня с искренним удивлением."),
    _dlg("Семён", "А если окажешься в Антарктиде и придётся охотиться на белых медведей?"),
    _dlg("Женя", "Белые медведи в Антарктиде не живут."),
    _narr("Женя наконец улыбается."),
    _dlg("Семён", "Ладно, это просто пример. В конце концов, играем не на корову."),
    _narr("Она задумывается."),
    _dlg("Женя", "Просто не хочу ребят подводить."),
    _dlg("Семён", "Ну да, конечно."),
    _dlg("Женя", "И не думай ничего такого!"),
    _narr("Что она имеет в виду, я так и не понимаю. У каждого, видимо, есть свои слабые места."),
    _bg("int_dining_hall_sunset"),
    _narr("Через минуту мы уже в столовой."),
    _bg("int_dining_hall_sunset", [_spr("el", "normal", "pioneer", 0.5)]),
    _narr("Все собравшиеся внимательно смотрят на Электроника."),
    _dlg("Электроник", "Итак. Каждый тур — одна партия. Ничья — переигровка."),
    _dlg("Электроник", "Проигравший выбывает, дальше следующий тур. Участников восемь, значит, туров будет три. Понятно?"),
    _narr("Пионеры весело шумят в ответ."),
    _bg("int_dining_hall_sunset", [_spr("el", "normal", "pioneer", 0.5),
                                   _spr("us", "laugh", "pioneer", 0.2)]),
    _dlg("Ульяна", "А призы-то какие, призы?"),
    _bg("int_dining_hall_sunset", [_spr("us", "laugh", "pioneer", 0.25),
                                   _spr("sl", "angry", "pioneer", 0.75)]),
    _dlg("Славя", "Ульяна, прекрати!"),
    _narr("Славя выскакивает вперёд и пытается поймать Ульянку, но та уворачивается и носится вокруг Электроника."),
    _dlg("Ульяна", "Пока приз не выиграю — не успокоюсь! Призы, призы!"),
    _dlg("Славя", "Хватит уже."),
    _bg("int_dining_hall_sunset", [_spr("el", "shocked", "pioneer", 0.5),
                                   _spr("us", "laugh", "pioneer", 0.8),
                                   _spr("sl", "angry", "pioneer", 0.2)]),
    _narr("У Электроника от этой беготни, похоже, уже кружится голова."),
    _dlg("Семён", "Давайте начинать. А то, Ульяна, никаких призов не получишь."),
    _narr("Аргумент срабатывает: Ульянка возвращается на место."),
    _bg("int_dining_hall_sunset", [_spr("sl", "smile", "pioneer", 0.25)]),
    _narr("Славя уходит следом, бросив мне благодарную улыбку."),
    _bg("int_dining_hall_sunset"),
    _narr("Пионеры наконец утихают. Я подхожу к столу, за которым сидит Лена."),
    _bg("int_dining_hall_sunset", [_spr("un", "normal", "pioneer", 0.5)]),
    _dlg("Семён", "Не возражаешь?"),
    _narr("Она поднимает глаза и краснеет."),
    _bg("int_dining_hall_sunset", [_spr("un", "shy", "pioneer", 0.5)]),
    _dlg("Семён", "Не волнуйся, я правил тоже не знаю."),
    _narr("И почему «тоже»? Я сажусь напротив."),
    _dlg("Семён", "Вот так вышло, что первый тур нам играть друг с другом."),
    _dlg("Лена", "Да."),
    _narr("Наконец Электроник начинает объяснять правила."),
    {"type": "route", "id": "day2_cards_tutorial"},
    _label("day2_cards_demo"),
    _bg("int_dining_hall_sunset", [_spr("el", "normal", "pioneer", 0.5)]),
    _dlg("Электроник", "Посмотрите на свои карты внимательно. Перед каждым ровно шесть."),
    _narr("Надеюсь, считать здесь все умеют."),
    _dlg("Электроник", "Теперь можете их открыть."),
    _narr("Когда все посмотрели карты, Электроник продолжает."),
    _dlg("Электроник", "Комбинации как в покере: старшая карта, пара, две пары, тройка и так далее."),
    _dlg("Электроник", "Первым ходом выбираете карту, которую хотите забрать у соперника."),
    _dlg("Электроник", "Соперник может дважды поменять свои карты местами, чтобы вас запутать. А может и не менять, если забирают ненужную."),
    _dlg("Электроник", "Только учтите: противник видит, какие карты вы перекладываете."),
    _dlg("Электроник", "Потом соперник забирает карту у вас. И так далее, всё понятно, думаю."),
    _narr("Мне совершенно ничего не понятно."),
    _dlg("Ульяна", "Эй, Эйнштейн недоделанный! Ничегошеньки не понятно!"),
    _narr("Голос Ульянки доносится с другого конца зала."),
    _dlg("Электроник", "По ходу разберёшься."),
    _bg("int_dining_hall_sunset", [_spr("un", "shy", "pioneer", 0.5)]),
    _narr("Электроник уходит к столу со схемой турнира, оставив Ульяну злиться в одиночестве."),
    _dlg("Семён", "Ходи первая."),
    _narr("Надеюсь, по ходу я быстро вникну. Лена, смутившись ещё сильнее обычного, тянется к моим картам — и её рука застывает над серединой стола."),
    _dlg("Лена", "Ты будешь..."),
    _narr("Точно! Я же должен защищать свою карту: можно дважды поменять карты местами, чтобы запутать соперника, а можно не менять и просто отдать выбранную. Лена при этом вправе изменить выбор."),
    _narr("Понемногу всё становится понятнее. Или хотя бы кажется, что становится."),
    _dlg("Семён", "Теперь моя очередь."),
    _narr("Я могу вернуть карту, которую она забрала, или взять любую другую. Лена попробует защитить свою, но если я был внимателен, всё равно возьму ту, что выбрал сначала."),
    _narr("Получилось!"),
    _jump("day2_cards_continue"),
    _label("day2_cards_continue"),
    _bg("int_dining_hall_sunset"),
    _narr("Электроник, до этого молча наблюдавший за игрой, удовлетворённо кивает. Похоже, мы действительно немного разобрались, что к чему."),
    _bg("int_dining_hall_sunset", [_spr("el", "normal", "pioneer", 0.5)]),
    _dlg("Электроник", "Итак, за партию противники три раза обмениваются картами, а потом вскрываются."),
    _narr("От слова «вскрываются» у меня вырывается смешок."),
    _bg("int_dining_hall_sunset", [_spr("el", "angry", "pioneer", 0.5)]),
    _dlg("Электроник", "Что смешного?"),
    _dlg("Семён", "Нет, ничего."),
    _narr("Он пристально смотрит на меня и продолжает."),
    _bg("int_dining_hall_sunset", [_spr("el", "normal", "pioneer", 0.5)]),
    _dlg("Электроник", "И смотрим, у кого карты лучше."),
    _bg("int_dining_hall_sunset", [_spr("un", "normal", "pioneer", 0.5)]),
    _narr("Электроник возвращается к своему ватману. Первый тур: напротив меня Лена."),
    _label("day2_cards_un_play"),
    {"type": "route", "id": "day2_cards_un"},
    _label("day2_cards_un_fail"),
    _bg("int_dining_hall_sunset", [_spr("un", "smile", "pioneer", 0.5)]),
    _narr("Вскрываемся — и у Лены комбинация лучше. Я вылетаю уже в первом туре, а она, кажется, сама не до конца верит, что выиграла."),
    _jump("day2_main3"),
    _label("day2_cards_un_draw"),
    _bg("int_dining_hall_sunset", [_spr("el", "normal", "pioneer", 0.5)]),
    _dlg("Электроник", "Ничья! Играйте ещё раз."),
    _bg("int_dining_hall_sunset", [_spr("un", "normal", "pioneer", 0.5)]),
    _narr("Карты перемешивают заново, и мы с Леной начинаем партию сначала."),
    _jump("day2_cards_un_play"),
    _label("day2_cards_un_win"),
    _bg("int_dining_hall_sunset", [_spr("un", "shy", "pioneer", 0.5)]),
    _narr("Я победил! Трудно играть в игру, придуманную только что и не тобой, но я выиграл."),
    _narr("Радость немного омрачает то, что проиграла именно Лена — она и без того не особо уверена в себе. Теперь даже неудобно смотреть на неё; может, стоило поддаться, чтобы поднять её самооценку."),
    _narr("Но у меня спор с Алисой, так что отступать некуда. Электроник тем временем с гордостью объявляет, что первый тур окончен."),
    _bg("int_dining_hall_day"),
    _narr("Через некоторое время на ватмане появляется схема второго тура. Полуфинальные пары: Алиса с Женей и Ульяна с..."),
    _narr("Со мной. У меня вырывается обречённый вздох."),
    _bg("int_dining_hall_sunset", [_spr("us", "grin", "pioneer", 0.5)]),
    _narr("И тут же напротив усаживается Ульяна."),
    _dlg("Ульяна", "Хы!"),
    _bg("int_dining_hall_sunset", [_spr("us", "laugh", "pioneer", 0.5)]),
    _narr("С улыбкой до ушей она уставляется на меня."),
    _dlg("Ульяна", "Как это ты Лену обыграл? Жульничал, наверное?"),
    _dlg("Семён", "Я же не ты. Просто умею играть в карты."),
    _narr("Пусть хотя бы так думает."),
    _dlg("Семён", "А ты Шурика как обыграла?"),
    _bg("int_dining_hall_sunset", [_spr("us", "grin", "pioneer", 0.5)]),
    _narr("Ульянка машет рукой, показывая, как это было просто."),
    _dlg("Ульяна", "Пригрозила, что вступлю в его клуб."),
    _bg("int_dining_hall_sunset", [_spr("us", "laugh", "pioneer", 0.5)]),
    _dlg("Ульяна", "Будешь мне поддаваться?"),
    _dlg("Семён", "И не надейся!"),
    _bg("int_dining_hall_sunset", [_spr("us", "dontlike", "pioneer", 0.5)]),
    _dlg("Ульяна", "Ну вот..."),
    _bg("int_dining_hall_sunset", [_spr("us", "laugh", "pioneer", 0.5)]),
    _dlg("Ульяна", "Тогда я сама буду выбирать, какую карту тебе отдать!"),
    _dlg("Семён", "Ты правила вообще слышала?"),
    _bg("int_dining_hall_sunset", [_spr("us", "laugh2", "pioneer", 0.5)]),
    _dlg("Ульяна", "Да плевать!"),
    _narr("Правила её, похоже, и правда мало волнуют."),
    _dlg("Семён", "Ладно, тогда и я буду отдавать тебе только те карты, что выберу сам."),
    _bg("int_dining_hall_sunset", [_spr("us", "laugh", "pioneer", 0.5)]),
    _dlg("Ульяна", "Договорились!"),
    _narr("Воодушевлённый победой в первом туре, я решаюсь на этот опасный шаг. Можно было спорить и звать Электроника, но я почему-то полностью уверен в исходе. Правила мы нарушаем, зато условия у нас равные."),
    _dlg("Электроник", "Время начинать второй тур!"),
    _narr("Я аккуратно открываю карты, стараясь не дать Ульянке в них заглянуть. Стоит мне начать перекладывать карты, как она возмущается, что это её путает."),
    _label("day2_cards_us_play"),
    {"type": "route", "id": "day2_cards_us"},
    _label("day2_cards_us_fail"),
    _bg("int_dining_hall_sunset", [_spr("us", "laugh", "pioneer", 0.5)]),
    _narr("Вскрываемся — у Ульяны лучше. Она торжествует, а мой турнир заканчивается в полуфинале."),
    _jump("day2_main3"),
    _label("day2_cards_us_draw"),
    _bg("int_dining_hall_sunset", [_spr("el", "normal", "pioneer", 0.5)]),
    _dlg("Электроник", "Ничья! Играйте ещё раз."),
    _bg("int_dining_hall_sunset", [_spr("us", "grin", "pioneer", 0.5)]),
    _narr("Ульянка только рада: партия с ней начинается заново."),
    _jump("day2_cards_us_play"),
    _label("day2_cards_us_win"),
    _bg("int_dining_hall_sunset", [_spr("us", "dontlike", "pioneer", 0.5)]),
    _dlg("Ульяна", "Эй! Так нечестно! Ты должен был поддаваться и проиграть!"),
    _narr("От недовольства она надувает щёки и становится похожа на колобка."),
    _dlg("Ульяна", "Давай переиграем, только теперь поддавайся, слышишь?!"),
    _narr("Её слышу не только я, а весь зал. И даже Электроник."),
    _dlg("Электроник", "Никаких переигровок!"),
    _narr("Ульяна не обращает на него ни малейшего внимания."),
    _bg("int_dining_hall_sunset", [_spr("us", "angry", "pioneer", 0.5)]),
    _dlg("Ульяна", "Ты должен проиграть!"),
    _dlg("Семён", "Я с тобой второй раз играть не собираюсь."),
    _dlg("Ульяна", "Ах, так?"),
    _dlg("Семён", "Да, так."),
    _bg("int_dining_hall_sunset", [_spr("us", "grin", "pioneer", 0.5)]),
    _dlg("Ульяна", "Тогда я всем расскажу, что ты к Алисе приставал."),
    _narr("Последнее она говорит шёпотом."),
    _dlg("Семён", "Чего?! Ты что, подслушивала?"),
    _narr("Я перегибаюсь через стол и грозно смотрю на неё."),
    _dlg("Ульяна", "Не подслушивала, а просто мимо проходила."),
    _narr("В конце концов, лишний раунд — куда лучше, чем... А ведь она правда может рассказать."),
    _dlg("Семён", "Переиграем, ничего страшного."),
    _dlg("Электроник", "Как знаете..."),
    _narr("Электроник пожимает плечами. Матч-реванш с Ульяной начинается."),
    _bg("int_dining_hall_sunset", [_spr("us", "grin", "pioneer", 0.5)]),
    _label("day2_cards_us2_play"),
    {"type": "route", "id": "day2_cards_us2"},
    _label("day2_cards_us2_fail"),
    _bg("int_dining_hall_sunset", [_spr("us", "laugh", "pioneer", 0.5)]),
    _narr("В реванше Ульяна всё-таки берёт верх и сияет от счастья. Дальше по турниру идёт она, а я выбываю в полуфинале."),
    _jump("day2_main3"),
    _label("day2_cards_us2_draw"),
    _bg("int_dining_hall_sunset", [_spr("el", "normal", "pioneer", 0.5)]),
    _dlg("Электроник", "Ничья! Играйте ещё раз."),
    _bg("int_dining_hall_sunset", [_spr("us", "grin", "pioneer", 0.5)]),
    _narr("Реванш затягивается: карты сдают заново."),
    _jump("day2_cards_us2_play"),
    _label("day2_cards_us2_win"),
    _bg("int_dining_hall_sunset", [_spr("us", "dontlike", "pioneer", 0.5)]),
    _dlg("Семён", "Проще простого."),
    _narr("Я вальяжно разваливаюсь на стуле."),
    _dlg("Ульяна", "Так нечестно!"),
    _narr("Только бы она не потребовала ещё одной переигровки."),
    _dlg("Семён", "Почему же нечестно?"),
    _dlg("Ульяна", "Ладно..."),
    _narr("Обиженная Ульяна встаёт из-за стола и уходит. Я внимательно смотрю на схему турнира, пытаясь понять, кто достался мне в финале."),
    _bg("int_dining_hall_sunset", [_spr("dv", "normal", "pioneer2", 0.5)]),
    _narr("В ту же секунду за мой стол садится Алиса. Я глупо и неестественно улыбаюсь, будто боюсь её."),
    _dlg("Семён", "Поздравляю с победой."),
    _bg("int_dining_hall_sunset", [_spr("dv", "angry", "pioneer2", 0.5)]),
    _narr("Алиса напоминает о нашем споре — и о том, что мне ещё предстоит пожалеть, если я струшу. Я уже жалею, что вообще ввязался в эту дурацкую игру."),
    _dlg("Алиса", "Рассчитываешь выиграть?"),
    _dlg("Семён", "Рассчитываю, что ты сдержишь обещание."),
    _bg("int_dining_hall_sunset", [_spr("dv", "smile", "pioneer2", 0.5)]),
    _dlg("Алиса", "Ладно, погнали!"),
    _narr("Финал турнира: напротив меня Алиса."),
    _label("day2_cards_dv_play"),
    {"type": "route", "id": "day2_cards_dv"},
    _label("day2_cards_dv_draw"),
    _bg("int_dining_hall_sunset", [_spr("el", "normal", "pioneer", 0.5)]),
    _dlg("Электроник", "Ничья! Играйте ещё раз."),
    _bg("int_dining_hall_sunset", [_spr("dv", "normal", "pioneer2", 0.5)]),
    _narr("Алиса только усмехается: финал начинается заново."),
    _jump("day2_cards_dv_play"),
    _label("day2_cards_dv_fail"),
    _bg("int_dining_hall_sunset", [_spr("dv", "smile", "pioneer2", 0.5)]),
    _narr("Вскрываемся — у Алисы комбинация сильнее. Финал за ней, а я остаюсь вторым в турнире, и спор, выходит, тоже проигран."),
    _jump("day2_main3"),
    _label("day2_cards_dv_win"),
    _bg("int_dining_hall_sunset", [_spr("dv", "angry", "pioneer2", 0.5)]),
    _narr("Вскрываемся — и мои карты лучше. Я выигрываю финал у Алисы и весь турнир, а вместе с ним и наш спор."),
    _jump("day2_main3"),
]

DAY2_PART3_ROUTES = {
    "day2_cards_tutorial": {
        "question": "<b>Электроник объясняет правила на примере партии с Леной.</b>",
        "options": {
            "Пройти обучение": {"jump": "day2_cards_demo", "effects": {}},
            "Пропустить обучение": {"jump": "day2_cards_continue", "effects": {}},
        },
    },
    "day2_cards_un": {
        "question": "<b>Первый тур: партия с Леной. Как она закончится?</b>",
        "options": {
            "Выиграть у Лены": {"jump": "day2_cards_un_win",
                                "effects": {"day2_card_result": 1}},
            "Проиграть Лене": {"jump": "day2_cards_un_fail", "effects": {}},
            "Ничья — переигровка": {"jump": "day2_cards_un_draw", "effects": {}},
        },
    },
    "day2_cards_us": {
        "question": "<b>Полуфинал: партия с Ульяной. Как она закончится?</b>",
        "options": {
            "Выиграть у Ульяны": {"jump": "day2_cards_us_win", "effects": {}},
            "Проиграть Ульяне": {"jump": "day2_cards_us_fail", "effects": {}},
            "Ничья — переигровка": {"jump": "day2_cards_us_draw", "effects": {}},
        },
    },
    "day2_cards_us2": {
        "question": "<b>Матч-реванш с Ульяной. Как он закончится?</b>",
        "options": {
            "Снова выиграть у Ульяны": {"jump": "day2_cards_us2_win",
                                        "effects": {"day2_card_result": 1}},
            "Проиграть Ульяне в реванше": {"jump": "day2_cards_us2_fail",
                                           "effects": {}},
            "Ничья — переигровка": {"jump": "day2_cards_us2_draw", "effects": {}},
        },
    },
    "day2_cards_dv": {
        "question": "<b>Финал: партия с Алисой. Как она закончится?</b>",
        "options": {
            "Выиграть у Алисы": {"jump": "day2_cards_dv_win",
                                 "effects": {"day2_card_result": 1}},
            "Проиграть Алисе": {"jump": "day2_cards_dv_fail", "effects": {}},
            "Ничья — переигровка": {"jump": "day2_cards_dv_draw", "effects": {}},
        },
    },
}

# -*- coding: utf-8 -*-
# День второй, часть 4: day2_main3, вечерняя прогулка, day2_dv/sl/un/us, day2_main4.
# Пересказ своими словами по структуре оригинала; помощники _bg/_cg/_spr/_narr/_dlg/_label/_jump
# определяются импортирующим модулем. _spr(код, эмоция+одежда), _dlg(код, текст), th — мысли.

DAY2_PART4_NODES = [
    _label("day2_main3"),
    _bg("int_dining_hall_sunset"),
    {"type": "route", "id": "day2_card_result"},
    _label("day2_main3_lose_lena"),
    _bg("int_dining_hall_day"),
    _narr("Проигрывать всё-таки досадно, особенно так, в самом начале."),
    _jump("day2_main3_walk"),
    _label("day2_main3_one_win"),
    _narr("Ну хоть один раунд остался за мной — уже не полный позор."),
    _jump("day2_main3_walk"),
    _label("day2_main3_lose_dv"),
    _narr("Двачевской я уступил, и это скверно: остаётся только гадать, что она выкинет завтра — опозорит при всех на линейке, нажалуется Ольге Дмитриевне или пустит по лагерю слухи."),
    _narr("Самое неприятное — поверят наверняка ей, а не мне. Почему я в этом так уверен, объяснить не мог, но сомнений не было."),
    _jump("day2_main3_walk"),
    _label("day2_main3_win_no_bet"),
    _narr("Спорить с Алисой я не стал, но главное — выиграл. А то с её характером завтра можно было ждать чего угодно: позора на линейке, жалобы вожатой или слухов по всему лагерю."),
    _narr("И поверили бы, конечно, ей, а не мне. Откуда такая уверенность — не знаю, но она была полной."),
    _jump("day2_main3_walk"),
    _label("day2_main3_walk"),
    _bg("ext_dining_hall_away_night"),
    _narr("Я вышел из столовой. Спать ещё рано, так что небольшая вечерняя прогулка казалась хорошей идеей."),
    _dlg("Мысли", "Куда бы направиться?"),
    {"type": "route", "id": "day2_evening_walk"},

    _label("day2_aidpost_eve"),
    _bg("ext_aidpost_night"),
    _narr("Я брёл, особо не разбирая дороги, и оказался у медпункта. Если помощь мне и требовалась, то скорее психологическая, а получать её у местной медсестры в планы не входило."),
    _narr("..."),
    _jump("day2_main4"),

    _label("day2_square_eve"),
    _bg("ext_square_night"),
    _narr("На площади я уселся на скамейку. Просто смотреть на памятник Генде сейчас казалось вполне достойным занятием."),
    _narr("..."),
    _jump("day2_main4"),

    _label("day2_beach_eve"),
    _bg("ext_beach_night"),
    _narr("Настроение было паршивым и купаться не тянуло, но я всё же подошёл к воде и опустил в неё руку. Вода оказалась тёплой — за день нагрелась и к вечеру ещё не остыла."),
    _dlg("Мысли", "Может, ещё зайду сюда искупаться…"),
    _narr("..."),
    _jump("day2_main4"),

    _label("day2_dock_eve"),
    _bg("ext_boathouse_night"),
    _narr("Я пошёл на пристань. Солнце ещё не село окончательно, и река вдалеке горела всеми оттенками красного и оранжевого, будто вода полыхала."),
    _narr("Чем дольше я стоял, тем слабее становился этот пожар, пока не погас совсем."),
    _narr("..."),
    _jump("day2_main4"),

    _label("day2_busstop_eve"),
    _bg("ext_square_night"),
    _narr("События дня всё ещё мелькали в голове: никому не нужный обходной лист, глупый карточный турнир… Делать ничего не хотелось, разговаривать — тоже, а разбираться в своей ситуации — тем более."),
    _narr("Я сел на лавочку у памятника Генде и уставился на него. Сколько так просидел — не знаю; вывело меня из раздумий назойливое стрекотание сверчков."),
    _bg("ext_no_bus_night"),
    _narr("Я встал и бездумно пошёл куда глаза глядят — и снова оказался у автобусной остановки. Второй вечер подряд, по какому-то странному стечению обстоятельств."),
    _dlg("Мысли", "Может, подсознательно надеюсь, что здесь меня ждёт автобус обратно в привычный мир? Вряд ли. Хотя чем чёрт не шутит…"),
    _narr("Уже стемнело. Я стоял и смотрел в ночное небо: астрономия меня никогда не увлекала так, как астронавтика, — рисунки далёких туманностей и галактик интереснее угловых скоростей и масс светил."),
    _narr("Большую Медведицу я бы нашёл, но заблудись я в тайге — выручил бы только мох с северной стороны дерева. Да и то не факт."),
    {"type": "route", "id": "day2_busstop_sl"},
    _label("day2_busstop_eve_end"),
    _narr("Постояв ещё пару минут, я направился обратно в лагерь."),
    _narr("..."),
    _jump("day2_main4"),

    _label("day2_stage_eve"),
    {"type": "route", "id": "day2_stage_us"},
    _label("day2_stage_eve_alone"),
    _scene("black", _ASSETS + "bg/int_bus_black.jpg"),
    _narr("Я решил пойти на север — по крайней мере туда, где он, по моим представлениям, находился."),
    _bg("ext_stage_big_night"),
    _narr("Через пару минут показалась концертная площадка: ряды деревянных скамеек и деревянная же эстрада. Я поднялся на сцену."),
    _bg("ext_stage_normal_night"),
    _narr("Там хватало музыкального оборудования: колонки, микрофонная стойка и даже пианино. Я представил толпу зрителей, крики приветствий и слепящий свет прожекторов."),
    _narr("Вообразив в руках гитару, я попытался изобразить длинное красивое соло. Со стороны это наверняка выглядело смешно: парень бегает по сцене, размахивает руками и корчит гримасы."),
    _dlg("Мысли", "Хорошо бы меня здесь никто не увидел!"),
    _narr("С этой мыслью я спрыгнул со сцены и поспешно зашагал прочь."),
    _narr("..."),
    _jump("day2_main4"),

    _label("day2_football_eve"),
    {"type": "route", "id": "day2_football_un"},
    _label("day2_football_eve_alone"),
    _bg("ext_playground_night"),
    _narr("Для футбола было поздно, поэтому ни на поле, ни на спортплощадке никого не оказалось. Постояв пару минут в тишине, я пошёл назад."),
    _narr("..."),
    _jump("day2_main4"),

    _label("day2_dv"),
    _bg("int_dining_hall_day"),
    _narr("Ура, я выиграл! Пусть теперь Алиса знает, что со мной лучше не связываться. Спорил с ней, выходит, не зря."),
    _narr("Оставалось надеяться, что от обиды она не начнёт распускать ложные слухи."),
    _bg("ext_beach_night"),
    _narr("Вдруг захотелось сделать себе подарок в честь победы и искупаться. Плавал я, честно говоря, так себе, но окунуться при луне было слишком заманчиво — тем более после вчерашнего дня в зимней одежде."),
    _narr("Вечером на пляже никого быть не должно, поэтому я разделся до трусов и вошёл в воду."),
    _dlg("Мысли", "Знал бы заранее — захватил бы из дома плавки."),
    _narr("Обычно мне хватало метров пятнадцати-двадцати, но эйфория от победы подтолкнула побить рекорд. Я плыл медленно и размеренно, следя за каждым движением и каждым вдохом."),
    _narr("И тут — бах! Удар по спине отправил меня под воду. Я начал захлёбываться, но взял себя в руки и вынырнул, ухватившись за буёк."),
    _cg("d2_water_dan"),
    _narr("Обернувшись, я увидел плывущую за мной Алису."),
    _dlg("Семён", "Ты что творишь?!"),
    _dlg("Алиса", "Как что? Приветствую победителя."),
    _dlg("Семён", "А если бы я утонул?!"),
    _dlg("Алиса", "Ну, я бы тебя спасла."),
    _dlg("Семён", "Ага, как же…"),
    _narr("Оставаться рядом было опасно — ещё утопит, — поэтому я вложил все силы в последний рывок и поплыл к берегу."),
    _bg("ext_beach_night"),
    _narr("Мокрый песок облепил меня с ног до головы, дыхание постепенно восстанавливалось."),
    _bg("ext_beach_night", [_spr("dv", "normal", "swim", 0.5)]),
    _narr("Через некоторое время из воды вышла и Алиса."),
    _dlg("Алиса", "А ты неплохо плаваешь!"),
    _dlg("Мысли", "Не сказал бы."),
    _dlg("Семён", "Ага, и ты тоже."),
    _bg("ext_beach_night", [_spr("dv", "smile", "swim", 0.5)]),
    _dlg("Алиса", "Ну, я-то понятно!"),
    _narr("Я промолчал."),
    _dlg("Алиса", "Ты сегодня у меня уже два раза выиграл. Значит, те два долга тебе прощаются."),
    _dlg("Мысли", "Какие ещё долги, о чём она?"),
    _narr("Воспринимала действительность Алиса, похоже, не совсем здраво."),
    _dlg("Семён", "Радушно благодарю…"),
    _narr("— съязвил я."),
    _dlg("Алиса", "Знаешь, а ты не такой уж и неудачник…"),
    _cg("d2_2ch_beach"),
    _narr("Купальник хорошо подчёркивал фигуру Алисы: при всех минусах её характера этот плюс у неё не отнимешь."),
    _dlg("Семён", "А с чего это я вдруг неудачник?"),
    _narr("Она хитро улыбнулась."),
    _dlg("Алиса", "А что, разве не так?"),
    _dlg("Семён", "Нет, конечно!"),
    _dlg("Алиса", "И чем докажешь?"),
    _dlg("Семён", "Не собираюсь я тебе ничего доказывать!"),
    _dlg("Алиса", "Ах, вот так, значит?"),
    _narr("— сказала она беззлобно."),
    _dlg("Семён", "Да, вот так..."),
    _narr("Наступило ожидаемое молчание. Тихий ночной ветерок лениво играл волнами, то накатывая их на берег, то забирая назад."),
    _narr("Алиса смотрела словно сквозь меня, будто забыв, что я всё ещё здесь."),
    _dlg("Семён", "Эй, Земля вызывает Алису!"),
    _narr("В её взгляд мгновенно вернулась осмысленность."),
    _dlg("Алиса", "Ладно, бывай."),
    _bg("ext_beach_night"),
    _narr("Она забрала лежащую рядом одежду и ушла."),
    _narr("..."),
    _narr("Было уже поздно, но я решил ещё немного полежать и посмотреть на звёзды — раньше такая возможность выпадала редко. Или я сам редко её себе создавал."),
    _bg("ext_beach_night"),
    _dlg("Мысли", "Свет далёких звёзд идёт до нас миллионы лет… Я вижу звезду такой, какой она была тогда, а сейчас она, возможно, уже взорвалась…"),
    _dlg("Мысли", "Стоп! Она же и мою одежду забрала!"),
    _bg("ext_beach_night"),
    _narr("Я вскочил и осмотрел пляж: действительно, Алиса унесла и мою пионерскую форму."),
    _dlg("Мысли", "Чёрт возьми! А я только начал думать, что она, может, не такая уж плохая… Надо срочно что-то придумать."),
    _dlg("Мысли", "Пожаловаться Ольге Дмитриевне? Но возвращаться к ней в одних мокрых трусах… В каком домике живёт Алиса, я не знаю, стучаться во все подряд — не вариант. Зайти к Славе? Ночью, в одних трусах — только розы в зубах не хватает!"),
    _narr("С какой стороны ни посмотри — я попал, и серьёзно. Но делать что-то надо, а времени прошло немного: я ещё успевал её догнать... бегом!"),
    _bg("ext_square_night"),
    _narr("В мгновение ока я оказался на площади."),
    _bg("ext_square_night", [_spr("dv", "normal", "pioneer2", 0.5)]),
    _narr("К моему огромному удивлению, Алиса сидела на лавочке и явно скучала. Она уже успела переодеться."),
    _dlg("Семён", "Отдай!"),
    _bg("ext_square_night", [_spr("dv", "guilty", "pioneer2", 0.5)]),
    _dlg("Алиса", "Да бери…"),
    _narr("Ответила она виноватым тоном и протянула мне форму."),
    _dlg("Семён", "…"),
    _bg("ext_square_night", [_spr("dv", "shy", "pioneer2", 0.5)]),
    _dlg("Алиса", "Только не думай, что я это специально тут тебя ждала и всё такое..."),
    _narr("Алиса развернулась и не спеша пошла к домикам, а я остался стоять как вкопанный. Такой финт был выше моего понимания."),
    _dlg("Мысли", "Может, у неё проснулась совесть… Хотя какое там. В любом случае с ней надо быть поосторожнее, и сегодняшний вечер ничего не меняет."),
    _narr("Я направился к домику Ольги Дмитриевны."),
    _jump("day2_main4"),

    _label("day2_sl"),
    _narr("Я уже собирался возвращаться в лагерь, как вдруг услышал шум за воротами."),
    _dlg("Мысли", "И кого ещё принесло?.."),
    _bg("ext_clubs_night"),
    _narr("Возле здания кружков мне почудилось, что кто-то идёт по тропинке, уходящей в лес. Было так темно, что кроме размытого силуэта ничего не разглядеть."),
    _narr("Стало интересно, кто ещё не спит ночью."),
    _dlg("Мысли", "Пионер, нарушающий режим? Ай-яй-яй!"),
    _narr("Быстро, но по возможности осторожно я направился за таинственной тенью."),
    _bg("ext_path_night"),
    _narr("Тропинки сменяли друг друга, и вскоре я оказался в чаще, окончательно потеряв незнакомца из виду."),
    _dlg("Мысли", "Может, стоило повернуть назад?"),
    _narr("Но тут деревья расступились, и передо мной открылся вид на небольшое лесное озеро."),
    _cg("d2_slavya_forest"),
    _narr("И я увидел Славю… Она шла по берегу вприпрыжку — даже не шла, а порхала, на ходу стягивая галстук и расправляя рубашку."),
    _narr("Зрелище казалось фантастичнее самого моего пребывания в этом лагере: Славя виделась духом леса, нимфой, настолько слившейся с природой, что становилась чем-то вроде древнего божества."),
    _narr("Вспомнились теологические теории: больше всего это походило на пантеизм — растворение Бога в природе, во всём сущем."),
    _dlg("Мысли", "Вдруг меня сюда закинули не инопланетяне и не провал во времени, а божественное провидение? Славя ведь говорила, что любит природу. Получается, и в ней скрыта какая-то загадка?"),
    _bg("ext_boathouse_day", [_spr("sl", "smile", "swim", 0.5)]),
    _narr("Славя зашла в воду. Подглядывать было стыдно, но отвести взгляд я просто не мог."),
    _narr("Лунный свет отражался от мокрой кожи, делая её похожей на древнегреческую статую — Венеру Милосскую, пожалуй. В этой красоте не оставалось места ничему мирскому, только возвышенное восхищение."),
    _narr("Я любовался Славей и забыл обо всём прочем. Возможно, это совсем не ад, а рай?.."),
    _narr("Под ногой предательски хрустнула ветка. Славя обернулась, но в ночи разглядеть меня было невозможно — по крайней мере, так казалось."),
    _bg("ext_path_night"),
    _narr("Она быстро вылезла из озера, наскоро оделась и скрылась в чаще. Я тихо последовал за ней."),
    _narr("Славя неслышно плыла между деревьев, выбирая удобные тропки и изящно обходя стволы, ямки и коряги. Мне стоило большого труда не отставать, а обнаруживать себя не хотелось: подглядывать нехорошо, да и неизвестно, что она тут делала."),
    _narr("Хотя почему-то казалось — ничего такого. Дело даже не в моём попадании в этот мир: просто ничего такого, за чем стоило бы следить."),
    _bg("ext_square_night"),
    _narr("Наконец мы вышли на площадь. Славя остановилась и обернулась в мою сторону."),
    _bg("ext_square_night", [_spr("sl", "normal", "pioneer", 0.5, far=True)]),
    _dlg("Славя", "Думаешь, я тебя не заметила?"),
    _narr("Я растерялся, но постарался сохранить видимость спокойствия."),
    _dlg("Семён", "И давно?"),
    _bg("ext_square_night", [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Славя", "Не знаю..."),
    _narr("Славя подошла ближе."),
    _bg("ext_square_night", [_spr("sl", "smile", "pioneer", 0.5)]),
    _dlg("Славя", "Может быть, минут пять."),
    _dlg("Семён", "То есть и там, на озере?.."),
    _bg("ext_square_night", [_spr("sl", "surprise", "pioneer", 0.5)]),
    _dlg("Славя", "На каком озере?"),
    _dlg("Семён", "Ну..."),
    _narr("Удивление её выглядело искренним, и я не мог понять: притворяется она, делая вид, что ничего не было, или..."),
    _dlg("Семён", "Ладно, проехали."),
    _narr("Я решил поступить галантно — насколько это вообще возможно в таких обстоятельствах — и промолчать."),
    _bg("ext_square_night", [_spr("sl", "happy", "pioneer", 0.5)]),
    _dlg("Славя", "Хорошо."),
    _narr("— неожиданно легко согласилась она."),
    _dlg("Славя", "Какая сегодня ночь замечательная!"),
    _narr("Славя села на скамейку и подняла глаза к небу."),
    _dlg("Семён", "Наверное, тут часто бывают такие ночи."),
    _bg("ext_square_night", [_spr("sl", "smile2", "pioneer", 0.5)]),
    _dlg("Славя", "Ну, наверное..."),
    _dlg("Семён", "Почему так неуверенно?"),
    _dlg("Славя", "Нет, просто задумалась."),
    _dlg("Семён", "О чём?"),
    _bg("ext_square_night", [_spr("sl", "normal", "pioneer", 0.5)]),
    _narr("Она внимательно посмотрела на меня, словно что-то искала на моём лице, но затем снова вернулась к звёздам."),
    _dlg("Славя", "Просто иногда по ночам такое настроение бывает… Днём вся в делах, отдохнуть некогда, а ночью тут так тихо. Если бы не сверчки и ночные птицы, казалось бы, что остался наедине с космосом."),
    _narr("Почему-то мне казалось, что Славя не из тех, кто рассуждает о подобных материях."),
    _dlg("Семён", "Для меня тут даже слишком спокойно."),
    _bg("ext_square_night", [_spr("sl", "serious", "pioneer", 0.5)]),
    _dlg("Славя", "Правда?"),
    _dlg("Семён", "Да, правда, а что такого?"),
    _bg("ext_square_night", [_spr("sl", "smile", "pioneer", 0.5)]),
    _dlg("Славя", "Ничего..."),
    _bg("ext_square_night", [_spr("sl", "normal", "pioneer", 0.5)]),
    _dlg("Славя", "Ладно!"),
    _narr("Она резким движением встала и поправила юбку."),
    _bg("ext_square_night", [_spr("sl", "smile", "pioneer", 0.5)]),
    _dlg("Славя", "Уже и спать пора!"),
    _dlg("Семён", "Спокойной ночи!"),
    _narr("Я проводил её взглядом. Разговор вроде бы ни о чём, но для меня он был наполнен особым, таинственным смыслом, который мог родиться только здесь и только вместе со Славей."),
    _narr("Выходит, даже в моём положении нужны такие минуты тишины и покоя, почти единения со Вселенной. Просто жизненно необходимы — особенно сейчас!"),
    _narr("..."),
    _narr("Не знаю, сколько я так сидел, но вскоре меня начало клонить в сон."),
    _jump("day2_main4"),

    _label("day2_un"),
    _bg("ext_playground_night"),
    _narr("Хотелось уйти подальше ото всех. Проиграть в первом же раунде!.. Нет, такого я сам себе простить не мог."),
    _narr("Самым подходящим местом уединения показалась спортивная площадка."),
    _dlg("Мысли", "И правда, кому вечером взбредёт в голову играть в футбол?"),
    _narr("Я присел на лавочку у поля и задумался о случившемся. Вдруг со стороны волейбольной площадки донеслись звуки, похожие то ли на скрип, то ли на свист."),
    _narr("Присмотревшись, я увидел, что кто-то отчаянно машет рукой."),
    _dlg("Мысли", "И кому он там семафорит?.."),
    _narr("К моему удивлению, это оказалась Лена: она подкидывала воланчик и пыталась попасть по нему ракеткой. Выходило, откровенно говоря, паршиво."),
    _narr("Некоторое время я просто смотрел, потом решился подойти — обойдя площадку так, чтобы она меня видела. Лена пугалась малейшего шороха, и повторять прошлые ошибки не стоило."),
    _bg("ext_playground_night", [_spr("un", "normal", "sport", 0.5)]),
    _dlg("Семён", "Привет!"),
    _narr("Она посмотрела на меня и тут же спрятала ракетку с воланчиком за спину."),
    _dlg("Семён", "Бадминтон любишь?"),
    _dlg("Лена", "Ну, не то чтобы…"),
    _dlg("Семён", "Вижу, не очень получается. Может, научить?"),
    _narr("По правде говоря, сам я толком не умел, но в детстве, как всем, пару раз играть приходилось."),
    _dlg("Семён", "Давай покажу."),
    _bg("ext_playground_night", [_spr("un", "shy", "sport", 0.5)]),
    _dlg("Лена", "Спасибо."),
    _narr("Она покраснела."),
    _dlg("Лена", "Хочу попасть в команду по бадминтону, но у меня не очень выходит… Я бы сегодня и не пришла, но…"),
    _bg("ext_playground_night", [_spr("un", "smile", "sport", 0.5)]),
    _narr("Она подняла на меня глаза."),
    _dlg("Лена", "Мне никогда в карты не везло, а сегодня выиграла — и подумала, может, и с этим получится…"),
    _narr("После таких слов поражение от Лены показалось вдвойне обидным."),
    _dlg("Семён", "Никогда бы не подумал, что ты увлекаешься спортом."),
    _bg("ext_playground_night", [_spr("un", "shy", "sport", 0.5)]),
    _narr("Она опять покраснела."),
    _dlg("Семён", "Ой, прости… Давай, сейчас покажу!"),
    _narr("Я взял ракетку, подбросил воланчик и…"),
    _bg("ext_playground_night", [_spr("un", "surprise", "sport", 0.5)]),
    _narr("Ударил с такой силой, что воланчик перелетел ограду и скрылся между деревьями."),
    _dlg("Семён", "Ой, прости!"),
    _narr("Такой силы я от себя не ожидал."),
    _bg("ext_playground_night", [_spr("un", "normal", "sport", 0.5)]),
    _dlg("Лена", "Ничего… Правда, это был последний…"),
    _dlg("Семён", "Последний? Пойдём тогда поищем его!"),
    _dlg("Лена", "Нет, не стоит… Там в лесу…"),
    _dlg("Семён", "Кто, леший?"),
    _narr("Я засмеялся."),
    _dlg("Лена", "Может быть…"),
    _narr("Я-то шутил, а она, похоже, нет."),
    _dlg("Семён", "Да никого там нет, не бойся, пойдём!"),
    _dlg("Лена", "Ну, если только с тобой…"),
    _bg("ext_path_night"),
    _narr("Мы вышли с площадки, и я начал осматривать деревья. Вдруг тишину ночи нарушило уханье совы."),
    _cg("d2_sovenok"),
    _narr("Лена так испугалась, что схватилась за меня, обвив руками. От таких крепких объятий я смутился: чувствовать так близко тепло девочки было непривычно."),
    _narr("Меня обуяла нежность — хотелось защищать её от всех, пусть даже от совы. И осталось одно желание: чтобы она не отпускала."),
    _narr("Впрочем, хорошее имеет свойство заканчиваться. Через некоторое время я понял, что ухает совёнок на ветке рядом с нами — и крепко держит наш воланчик."),
    _dlg("Семён", "Это вот его ты боялась?"),
    _dlg("Лена", "Угу…"),
    _dlg("Семён", "Посмотри, он совсем не страшный."),
    _narr("Лена выглянула у меня из-за спины."),
    _dlg("Лена", "Не страшный…"),
    _dlg("Семён", "Сейчас, подожди."),
    _bg("ext_path_night"),
    _bg("ext_path_night", [_spr("un", "shy", "sport", 0.5)]),
    _narr("Я мягко освободился из её объятий и подошёл к совёнку. Казалось, он испугается и улетит, выпустив воланчик, но птица и не думала двигаться."),
    _narr("Мне удалось аккуратно отобрать воланчик."),
    _dlg("Семён", "Смотри, он совсем ручной! Хочешь его погладить?"),
    _dlg("Лена", "Может, в другой раз?.."),
    _narr("Я протянул воланчик Лене."),
    _bg("ext_path_night", [_spr("un", "smile", "sport", 0.5)]),
    _dlg("Лена", "Спасибо тебе."),
    _narr("Она еле заметно улыбнулась."),
    _bg("ext_path_night", [_spr("un", "normal", "sport", 0.5)]),
    _dlg("Лена", "Мне пора."),
    _dlg("Семён", "Успехов в бадминтоне."),
    _bg("ext_path_night", [_spr("un", "smile", "sport", 0.5)]),
    _narr("Лена вновь улыбнулась и побежала в сторону лагеря."),
    _dlg("Мысли", "Какая она всё же милая!"),
    _narr("..."),
    _jump("day2_main4"),

    _label("day2_us"),
    _scene("black", _ASSETS + "bg/int_bus_black.jpg"),
    _narr("События дня всё ещё ярко мелькали в голове: чёртов никому не нужный обходной, глупый турнир. Делать больше ничего не хотелось, разговаривать — тоже, а разбираться в своей ситуации — и подавно."),
    _narr("Я пошёл на север — по крайней мере в ту сторону, где он, по моим прикидкам, был. Ходить на север — моя традиция с молодости: северную часть родного города я любил больше южных районов, а черноморские курорты меня никогда не прельщали — леса и поля куда милее пляжей."),
    _bg("ext_stage_big_night"),
    _narr("Спустя пару минут показалась концертная площадка: ряды деревянных скамеек и деревянная же эстрада. Я поднялся на сцену."),
    _bg("ext_stage_normal_night"),
    _narr("Музыкального оборудования там хватало: колонки, микрофонная стойка и даже пианино. Я представил толпу зрителей, приветственные крики и слепящий свет прожекторов."),
    _narr("Вообразив в руках гитару, я попытался исполнить длинное красивое соло. Со стороны это наверняка смотрелось смешно: парень размахивает руками, бегает по сцене и корчит гримасы."),
    _dlg("Мысли", "Хорошо бы меня здесь никто не увидел!"),
    _dlg("Ульяна", "Ого!"),
    _narr("— послышалось откуда-то сверху."),
    _bg("ext_stage_normal_night", [_spr("us", "laugh", "pioneer", 0.5)]),
    _narr("Подняв глаза, я увидел Ульянку, свесившуюся с балки под потолком сцены."),
    _dlg("Ульяна", "Что это мы тут делаем?"),
    _dlg("Семён", "Да я просто…"),
    _narr("Оправдываться было явно бесполезно."),
    _dlg("Семён", "Сама всё видела."),
    _narr("— расстроенно сказал я и отвернулся."),
    _bg("ext_stage_normal_night", [_spr("us", "laugh2", "pioneer", 0.5)]),
    _dlg("Ульяна", "В тебе, я погляжу, умирает талант великого гитариста."),
    _narr("Я ничего не ответил."),
    _bg("ext_stage_normal_night", [_spr("us", "smile", "pioneer", 0.5)]),
    _dlg("Ульяна", "Ну ладно тебе, не дуйся, смотрелось забавно!"),
    _narr("Она захихикала."),
    _dlg("Семён", "Забавно, говоришь?"),
    _narr("— фыркнул я."),
    _dlg("Ульяна", "Да."),
    _narr("— спокойно ответила Ульяна."),
    _bg("ext_stage_normal_night", [_spr("us", "grin", "pioneer", 0.5)]),
    _dlg("Ульяна", "Подойди-ка сюда."),
    _dlg("Семён", "Куда?"),
    _dlg("Ульяна", "Ко мне!"),
    _dlg("Семён", "Я туда лезть не собираюсь, не думай даже!"),
    _narr("Не то чтобы я боялся высоты, но какой смысл забираться на эту балку?"),
    _dlg("Ульяна", "Да нет! Просто сюда."),
    _narr("Я почувствовал что-то недоброе, но всё же медленно направился в её сторону. Когда я оказался точно под Ульянкой, она крикнула:"),
    _dlg("Ульяна", "Лови!"),
    _cg("d2_ussr_falling"),
    _narr("И прыгнула… За мгновение в голове пронеслись тысячи мыслей."),
    _dlg("Мысли", "Как я её поймаю? А надо ли вообще ловить? А если она разобьётся? А если мне что-нибудь сломает? Да и почему именно я?! Она сама виновата — нечего дурью маяться!"),
    _narr("Удивительно, сколько мыслей приходит и уходит за долю секунды, а иногда, чтобы родить хоть одну, уходят годы."),
    _narr("В конце концов логика и инстинкт самосохранения победили, и я отошёл в сторону."),
    _bg("ext_stage_normal_night"),
    _bg("ext_stage_normal_night", [_spr("us", "upset", "pioneer", 0.5)]),
    _bg("ext_stage_normal_night", [_spr("us", "sad", "pioneer", 0.5)]),
    _narr("Ульянка мягко приземлилась, перекувыркнулась, мгновенно вскочила и обиженно посмотрела на меня."),
    _dlg("Ульяна", "Почему не поймал?"),
    _dlg("Семён", "Ну ты же не разбилась..."),
    _narr("— ответил я, отведя взгляд."),
    _bg("ext_stage_normal_night", [_spr("us", "shy2", "pioneer", 0.5)]),
    _dlg("Ульяна", "А если бы разбилась?"),
    _dlg("Семён", "Не разбилась! Да и что это вообще такое? Дешёвых фильмов обсмотрелась?"),
    _bg("ext_stage_normal_night", [_spr("us", "grin", "pioneer", 0.5)]),
    _dlg("Ульяна", "А что, волнуешься за меня?"),
    _narr("Она ехидно ухмыльнулась."),
    _dlg("Семён", "В такой ситуации… Ну, естественно, волнуюсь."),
    _bg("ext_stage_normal_night", [_spr("us", "surp3", "pioneer", 0.5)]),
    _dlg("Ульяна", "Я польщена."),
    _dlg("Семён", "Эй, ты не думай…"),
    _bg("ext_stage_normal_night", [_spr("us", "laugh", "pioneer", 0.5)]),
    _dlg("Ульяна", "Ладно-ладно. Прощаю тебе карты."),
    _dlg("Семён", "А вот я тебе это прощать не…"),
    _narr("Закончить я не успел: Ульянка спрыгнула со сцены и скрылась в ночи."),
    _dlg("Мысли", "Очередная идиотская выходка этой глупой девчонки. Да, конечно, я испугался за неё. Да и будь любой другой на её месте…"),
    _narr("В очередной раз мысленно обругав Ульяну, я направился к своему домику."),
    _jump("day2_main4"),

    _label("day2_main4"),
    _bg("ext_house_of_mt_night_without_light"),
    _narr("Впервые за день меня накрыла дикая усталость. Свет в окне не горел — значит, Ольга Дмитриевна уже спала."),
    _dlg("Мысли", "Странно, вчера она меня дождалась."),
    _bg("int_house_of_mt_night2"),
    _narr("Я зашёл, тихо разделся и лёг на кровать."),
    _dlg("Мысли", "Если поразмыслить, моя ситуация за сегодня совершенно не прояснилась. Весь день я занимался бесполезными вещами — в реальном мире мне бы и в голову не пришло тратить на такое время."),
    _dlg("Мысли", "Хотя как раз там времени у меня было хоть отбавляй. А сколько его здесь — неизвестно: может, целая вечность, а может, всего несколько минут."),
    _narr("Думать о прошлом и о том, как я попал в этот лагерь, больше не хотелось. Впервые за долгое время я по-настоящему устал — эмоционально, физически и бог знает как ещё."),
    _narr("Хотелось лишь, чтобы все отстали — в первую очередь собственные мысли, — и всё разрешилось как-нибудь само собой. Ну или хотя бы без моего деятельного участия."),
    _dlg("Мысли", "А вдруг я тут навсегда? Тогда придётся привыкать... Вот так просто?.. Я... я не готов... Эх..."),
    _narr("Сознание улетало всё дальше, концентрироваться на чём-то конкретном становилось всё сложнее."),
    _dlg("Мысли", "Наверное, лучше отложить на завтра..."),
    _narr("Я перевернулся на другой бок и заснул."),
    _scene("black", _ASSETS + "bg/int_bus_black.jpg"),
    {"type": "chapter_end", "title": "День второй — конец"},
]

DAY2_PART4_ROUTES = {
    "day2_card_result": {"question": "<b>Итог карточного турнира?</b>", "options": {
        "Проиграл Лене": {"jump": "day2_main3_lose_lena", "effects": {}},
        "Одна победа": {"jump": "day2_main3_one_win", "effects": {}},
        "Проиграл Алисе": {"jump": "day2_main3_lose_dv", "effects": {}},
        "Выиграл у Алисы (спорил)": {"jump": "day2_dv", "effects": {"dv_points": 2}},
        "Выиграл у Алисы (без спора)": {"jump": "day2_main3_win_no_bet", "effects": {}}}},
    "day2_evening_walk": {"question": "<b>Куда направиться на вечернюю прогулку?</b>", "options": {
        "Медпункт": {"jump": "day2_aidpost_eve", "effects": {}},
        "Площадь": {"jump": "day2_square_eve", "effects": {}},
        "Пляж": {"jump": "day2_beach_eve", "effects": {}},
        "Пристань": {"jump": "day2_dock_eve", "effects": {}},
        "Остановка у ворот": {"jump": "day2_busstop_eve", "effects": {}},
        "Эстрада": {"jump": "day2_stage_eve", "effects": {}},
        "Спортивная площадка": {"jump": "day2_football_eve", "effects": {}}}},
    "day2_busstop_sl": {"question": "<b>У остановки кто-то есть…</b>", "options": {
        "Славя": {"jump": "day2_sl", "effects": {"sl_points": 1}},
        "Никого": {"jump": "day2_busstop_eve_end", "effects": {}}}},
    "day2_stage_us": {"question": "<b>У эстрады кто-то есть…</b>", "options": {
        "Ульяна": {"jump": "day2_us", "effects": {"us_points": 1}},
        "Никого": {"jump": "day2_stage_eve_alone", "effects": {}}}},
    "day2_football_un": {"question": "<b>На площадке кто-то есть…</b>", "options": {
        "Лена": {"jump": "day2_un", "effects": {"un_points": 1}},
        "Никого": {"jump": "day2_football_eve_alone", "effects": {}}}},
}

DAY2_NODES = DAY2_PART1_NODES + DAY2_PART2_NODES + DAY2_PART3_NODES + DAY2_PART4_NODES
DAY2_ROUTES = {**DAY2_PART1_ROUTES, **DAY2_PART2_ROUTES, **DAY2_PART3_ROUTES, **DAY2_PART4_ROUTES}

_UI = {
    "menu": "<b>Бесконечное лето</b>\nПролог · День первый · День второй",
    "disclaimer": (
        "Игра является плодом фантазии её разработчиков\n"
        "и не ставит перед собой цели затронуть или иным\n"
        "образом оскорбить кого-либо по религиозному,расовому,\n"
        "социальному, экономическому или видовому признаку.\n"
        "Также любое ущемление чувства прекрасного, активной\n"
        "гражданской позиции или иных высоких душевных порывов\n"
        "игроков разработчики оставляют на их совести.\n"
        "Совпадения героев с вашими реальными (и воображаемыми)\n"
        "знакомыми,соседями,коллегами, тульпами считать случайным.\n"
        "Все героини достигли восемнадцатилетнего возраста,\n"
        "и они дали письменное согласие на участие в игре\n"
        "(выписка из истории болезни сценариста предоставляется по требованию).\n"
        "При разработке не пострадало ни одного маскота, животного или человека. Приятной игры!"
    ),
    "bad": f"{EMOJI['error']} <b>Не удалось загрузить сценарий</b>",
    "end": "<b>{}</b>",
    "save_header": "<b>Сохранения</b>",
    "load_header": "<b>Загрузить игру</b>",
    "default_route_question": "<b>Что выберете?</b>",
    "or_game": "Игра",
    "or_character": "Персонаж",
    "cutscene_text": EMOJI["sparkle"],
    "opening_title": "<b>Опенинг</b>",
    "opening_next": "Пропустить опенинг",
    "saved": "игра сохранена в слот № {}",
    "loaded": "Сохранение № {} загружено",
    "empty": "Слот {} пуст",
    "rewrite": "Слот {} уже занят. Перезаписать?",
    "gallery_header": "<b>Галерея</b>\nОткрыто: {}/{}",
    "gallery_locked": "🔒 Ещё не открыто — пройди сцену в игре",
    "settings_header": "<b>Настройки</b>",
}


# ---------- Локальный Ren'Py-скрипт (day1.rpy / day2.rpy) ----------
# Модуль ничего не скачивает: если пользователь сам положил скрипты
# игры в локальную папку на телефоне, они парсятся здесь и играются
# вместо встроенного пересказа. Нет файлов — встроенный пересказ.
LOCAL_SCRIPT_DIR = "/sdcard/EverlastingSummer"
_CHAR_NAMES = {
    "me": "Семён", "th": "Мысли", "sl": "Славя", "dv": "Алиса",
    "us": "Ульяна", "un": "Лена", "mt": "Ольга Дмитриевна",
    "el": "Электроник", "mi": "Мику", "mz": "Женя", "cs": "Виола",
    "sh": "Шурик", "uv": "Юля", "pi": "Пионер", "narrator": "",
    "voice": "Голос", "all": "Все", "kids": "Пионеры",
}
_POS_X = {"farleft": 0.15, "left": 0.28, "cleft": 0.38, "center": 0.5,
          "cright": 0.62, "right": 0.72, "farright": 0.85,
          "fleft": 0.2, "fright": 0.8}
_CLOTHES = {"pioneer", "pioneer2", "swim", "dress", "casual", "sport",
            "uniform", "shirt", "tshirt", "jacket", "coat", "naked",
            "underwear", "pajama", "nightdress", "apron", "hat"}


def _eval_expr(expr, vars_data):
    """Безопасное вычисление условия из скрипта по переменным игры."""
    try:
        tree = ast.parse(str(expr), mode="eval")
    except SyntaxError:
        return False

    def ev(node):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in ("True", "False", "None"):
                return {"True": True, "False": False, "None": None}[node.id]
            return vars_data.get(node.id, 0)
        if isinstance(node, ast.Attribute):
            return vars_data.get(node.attr, 0)
        if isinstance(node, ast.BoolOp):
            vals = [ev(v) for v in node.values]
            return all(vals) if isinstance(node.op, ast.And) else any(vals)
        if isinstance(node, ast.UnaryOp):
            val = ev(node.operand)
            if isinstance(node.op, ast.Not):
                return not val
            if isinstance(node.op, ast.USub):
                return -val
            return val
        if isinstance(node, ast.BinOp):
            left, right = ev(node.left), ev(node.right)
            ops = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b,
                   ast.Mult: lambda a, b: a * b,
                   ast.Div: lambda a, b: a / b if b else 0,
                   ast.FloorDiv: lambda a, b: a // b if b else 0,
                   ast.Mod: lambda a, b: a % b if b else 0}
            fn = ops.get(type(node.op))
            return fn(left, right) if fn else 0
        if isinstance(node, ast.Compare):
            left = ev(node.left)
            for op, comp in zip(node.ops, node.comparators):
                right = ev(comp)
                ok = {ast.Eq: left == right, ast.NotEq: left != right,
                      ast.Lt: left < right, ast.LtE: left <= right,
                      ast.Gt: left > right, ast.GtE: left >= right,
                      ast.In: left in right if hasattr(right, "__contains__") else False,
                      ast.NotIn: left not in right if hasattr(right, "__contains__") else True,
                      ast.Is: left is right, ast.IsNot: left is not right,
                      }.get(type(op), False)
                if not ok:
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return ev(node.body) if ev(node.test) else ev(node.orelse)
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return [ev(e) for e in node.elts]
        if isinstance(node, ast.Subscript):
            try:
                return ev(node.value)[ev(node.slice)]
            except Exception:
                return 0
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == "len":
                try:
                    return len(ev(node.args[0]))
                except Exception:
                    return 0
            return 0
        return 0

    try:
        return ev(tree.body)
    except Exception:
        return False


def _exec_assign(expr, vars_data):
    """$ lp_sl += 1 / $ d1_keys = True и т.п. из скрипта."""
    try:
        tree = ast.parse(str(expr), mode="exec")
    except SyntaxError:
        return
    for stmt in tree.body:
        try:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                target = stmt.targets[0]
                name = target.id if isinstance(target, ast.Name) else \
                    target.attr if isinstance(target, ast.Attribute) else None
                if name:
                    vars_data[name] = _eval_expr(
                        ast.unparse(stmt.value), vars_data)
            elif isinstance(stmt, ast.AugAssign):
                target = stmt.target
                name = target.id if isinstance(target, ast.Name) else \
                    target.attr if isinstance(target, ast.Attribute) else None
                if name:
                    cur = vars_data.get(name, 0)
                    delta = _eval_expr(ast.unparse(stmt.value), vars_data)
                    if isinstance(stmt.op, ast.Add):
                        vars_data[name] = cur + delta
                    elif isinstance(stmt.op, ast.Sub):
                        vars_data[name] = cur - delta
                    elif isinstance(stmt.op, ast.Mult):
                        vars_data[name] = cur * delta
        except Exception:
            continue


def _clean_renpy_text(text):
    text = str(text)
    text = re.sub(r"\{w(?:=[^}]*)?\}", "{w}", text)
    text = re.sub(r"\{p(?:=[^}]*)?\}", "{w}", text)
    text = text.replace("{i}", "<i>").replace("{/i}", "</i>")
    text = text.replace("{b}", "<b>").replace("{/b}", "</b>")
    text = re.sub(r"\{/?(?:color|size|font|alpha|outlinecolor|k|alpha2)"
                  r"(?:=[^}]*)?\}", "", text)
    text = re.sub(r"\{(?:fast|nw|clear|done|noalt|alt|image|emoji)"
                  r"(?:=[^}]*)?\}", "", text)
    text = text.replace("[[", "\x00").replace("{{", "\x01")
    text = text.replace("\x00", "[").replace("\x01", "{")
    return text.strip()


def _asset_url(name):
    if name == "black":
        return _ASSETS + "bg/int_bus_black.jpg"
    if name.startswith("anim"):
        return _ASSETS + f"anim/{name}.jpg"
    if name.startswith(("ext_", "int_")):
        return _ASSETS + f"bg/{name}.jpg"
    return _ASSETS + f"cg/{name}.jpg"


def _local_sprite(code, emotion, clothes, x=0.5, far=False):
    if code in _POSE and emotion in _POSE[code]:
        return _spr(code, emotion, clothes, x, far)
    pose = _POSE.get(code, {}).get(emotion, 1)
    size = "far" if far else "normal"
    base = _ASSETS + f"sprites/{size}/{code}/{code}_{pose}_"
    return {"layers": [base + "body.png", base + clothes + ".png",
                       base + emotion + ".png"], "x": x}


def _strip_comment(line):
    quote = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#":
            return line[:i]
        i += 1
    return line


def _quoted(text, start=0):
    """Первый строковый литерал в тексте: (значение, конец) или None."""
    i = start
    while i < len(text) and text[i] not in "\"'":
        i += 1
    if i >= len(text):
        return None
    quote = text[i]
    if text.startswith(quote * 3, i):
        end = text.find(quote * 3, i + 3)
        if end < 0:
            return None
        raw = text[i:end + 3]
    else:
        j = i + 1
        while j < len(text):
            if text[j] == "\\":
                j += 1
            elif text[j] == quote:
                break
            j += 1
        if j >= len(text):
            return None
        raw = text[i:j + 1]
        end = j
    try:
        value = ast.literal_eval(raw)
    except Exception:
        value = raw.strip("\"'")
    return str(value), end + 1, i


class _RenpyParser:
    """Парсер Ren'Py-сценария в узлы движка модуля.

    Сцены/фоны, спрайты show/hide (спрайт появляется только в точке
    show из скрипта), диалоги, menu-выборы, if/elif/else, while,
    jump/call/return, $ присваивания. Музыка/звук пропускаются.
    """

    def __init__(self):
        self.routes = {}
        self.names = dict(_CHAR_NAMES)
        self.uid = 0
        self.lines = []
        self.pos = 0
        self.bg_name = None
        self.bg_url = None
        self.prev_bg = None
        self.sprites = {}
        self.end_label = "local_end"
        self.last_speaker = ""
        self.cg_names = []

    def _uid(self, prefix):
        self.uid += 1
        return f"local_{prefix}_{self.uid}"

    def parse(self, text, end_label):
        self.end_label = end_label
        self.lines = []
        for raw in str(text).replace("\t", "    ").splitlines():
            line = _strip_comment(raw).rstrip()
            if not line.strip():
                continue
            indent = len(line) - len(line.lstrip(" "))
            self.lines.append((indent, line.strip()))
        self.pos = 0
        self.bg_name = self.bg_url = self.prev_bg = None
        self.sprites = {}
        return self._block(-1)

    # --- блочная структура по отступам ---
    def _peek(self):
        return self.lines[self.pos] if self.pos < len(self.lines) else None

    def _block(self, parent_indent):
        nodes = []
        first = self._peek()
        if first is None or first[0] <= parent_indent:
            return nodes
        indent = first[0]
        while True:
            cur = self._peek()
            if cur is None or cur[0] < indent:
                break
            if cur[0] > indent:  # осиротевший отступ — пропустить строку
                self.pos += 1
                continue
            text = cur[1]
            if re.match(r"^(elif\b|else\s*:)", text):
                break
            self.pos += 1
            nodes.extend(self._statement(text, indent))
        return nodes

    def _child_block(self, indent):
        cur = self._peek()
        if cur is None or cur[0] <= indent:
            return []
        return self._block(indent)

    def _skip_block(self, indent):
        cur = self._peek()
        if cur is None or cur[0] <= indent:
            return
        child = cur[0]
        while True:
            cur = self._peek()
            if cur is None or cur[0] < child:
                return
            self.pos += 1

    # --- отдельные операторы ---
    def _statement(self, text, indent):
        m = re.match(r"^label\s+([\w.]+)\s*(?:\(.*\))?\s*:$", text)
        if m:
            return [_label(m.group(1))] + self._child_block(indent)
        if re.match(r"^(init\b.*|python\s*:|transform\b.*|screen\b.*|"
                    r"style\b.*|image\b.*|layeredimage\b.*|"
                    r"define\b.*|default\b.*|translate\b.*|"
                    r"rpy\b.*|testcase\b.*):?$", text) and text.endswith(":"):
            self._skip_block(indent)
            return []
        m = re.match(r"^define\s+(\w+)\s*=\s*Character\(\s*(.+)\)$", text)
        if m:
            q = _quoted(m.group(2))
            if q:
                self.names[m.group(1)] = q[0]
            return []
        if re.match(r"^(define|default|image|transform)\b", text):
            return []
        if text == "menu:" or re.match(r"^menu\s+[\w.]+\s*:$", text):
            return self._menu(indent)
        m = re.match(r"^if\s+(.+):$", text)
        if m:
            return self._if_chain(m.group(1), indent)
        m = re.match(r"^while\s+(.+):$", text)
        if m:
            start, after = self._uid("while"), self._uid("while_end")
            body = self._child_block(indent)
            return ([_label(start),
                     {"type": "cond_jump", "expr": f"not ({m.group(1)})",
                      "label": after}] + body +
                    [_jump(start), _label(after)])
        if re.match(r"^for\b.*:$", text):
            self._skip_block(indent)
            return []
        m = re.match(r"^jump\s+([\w.]+)", text)
        if m:
            return [_jump(m.group(1))]
        m = re.match(r"^call\s+([\w.]+)", text)
        if m:
            if m.group(1) in ("screen", "expression"):
                self._skip_block(indent)
                return []
            return [{"type": "call", "label": m.group(1)}]
        if text == "return" or text.startswith("return "):
            return [{"type": "return", "end": self.end_label}]
        if text.startswith("$"):
            code = text[1:].strip()
            pm = re.search(r"renpy\.pause\(\s*([\d.]+)", code)
            if pm:
                return [{"type": "pause", "duration": float(pm.group(1))}]
            if re.match(r"^[\w.]+\s*(\+|-|\*|/)?=[^=]", code):
                return [{"type": "set_var", "expr": code}]
            return []
        m = re.match(r"^pause(?:\s+([\d.]+))?\s*$", text)
        if m:
            return [{"type": "pause",
                     "duration": float(m.group(1) or 1.0)}]
        if text.startswith("scene") and (len(text) == 5 or text[5] == " "):
            return self._scene(text)
        if text.startswith("show "):
            return self._show(text)
        if text.startswith("hide "):
            return self._hide(text)
        if re.match(r"^(play|stop|queue|voice|window|with|camera|"
                    r"at\s|onlayer|zorder|behind|nvl|pass$)", text):
            if text.endswith(":"):
                self._skip_block(indent)
            return []
        # диалог: [кто [атрибуты]] "текст"
        q = _quoted(text)
        if q:
            value, _end, qstart = q
            head = text[:qstart]
            tokens = [t for t in re.split(r"\s+", head.strip().strip("\"'"))
                      if t and re.match(r"^[\w.]+$", t)]
            speaker = tokens[0] if tokens else ""
            if speaker == "extend":
                speaker = self.last_speaker
            clean = _clean_renpy_text(value)
            if not clean:
                return []
            if speaker and speaker != "narrator":
                self.last_speaker = speaker
                who = self.names.get(speaker, speaker)
                if speaker == "th":
                    return [_dlg("Мысли", f"<i>{clean}</i>")]
                return [_dlg(who, clean)]
            return [_narr(clean)]
        if text.endswith(":"):
            self._skip_block(indent)
        return []

    def _if_chain(self, first_cond, indent):
        branches = [(first_cond, self._child_block(indent))]
        while True:
            cur = self._peek()
            if cur is None or cur[0] != indent:
                break
            m = re.match(r"^elif\s+(.+):$", cur[1])
            if m:
                self.pos += 1
                branches.append((m.group(1), self._child_block(indent)))
                continue
            if re.match(r"^else\s*:$", cur[1]):
                self.pos += 1
                branches.append((None, self._child_block(indent)))
            break
        after = self._uid("if_end")
        nodes = []
        for cond, body in branches:
            if cond is None:
                nodes.extend(body)
                nodes.append(_jump(after))
            else:
                skip = self._uid("if_skip")
                nodes.append({"type": "cond_jump",
                              "expr": f"not ({cond})", "label": skip})
                nodes.extend(body)
                nodes.append(_jump(after))
                nodes.append(_label(skip))
        nodes.append(_label(after))
        return nodes

    def _menu(self, indent):
        caption = None
        options = []
        cur = self._peek()
        if cur is None or cur[0] <= indent:
            return []
        child = cur[0]
        while True:
            cur = self._peek()
            if cur is None or cur[0] < child:
                break
            if cur[0] > child:
                self.pos += 1
                continue
            text = cur[1]
            self.pos += 1
            if text.startswith("$"):
                continue
            q = _quoted(text)
            if not q:
                continue
            value, end, _qs = q
            rest = text[end:].strip()
            if rest.startswith(":") or rest.startswith("if "):
                cond = None
                cm = re.match(r"^if\s+(.+):$", rest)
                if cm:
                    cond = cm.group(1)
                body = self._child_block(child)
                options.append((_clean_renpy_text(value), cond, body))
            elif caption is None:
                caption = _clean_renpy_text(value)
        if not options:
            return [_narr(caption)] if caption else []
        route_id = self._uid("menu")
        after = self._uid("menu_end")
        route_options = {}
        nodes = [{"type": "route", "id": route_id}, _jump(after)]
        for title, cond, body in options:
            opt_label = self._uid("opt")
            opt = {"jump": opt_label, "effects": {}}
            if cond:
                opt["cond"] = cond
            # одинаковые подписи не должны затирать друг друга
            key = title
            n = 2
            while key in route_options:
                key = f"{title} ({n})"
                n += 1
            route_options[key] = opt
            nodes.append(_label(opt_label))
            nodes.extend(body)
            nodes.append(_jump(after))
        nodes.append(_label(after))
        self.routes[route_id] = {
            "question": f"<b>{html.escape(caption)}</b>" if caption
            else _UI["default_route_question"],
            "options": route_options,
        }
        return nodes

    # --- сцены и спрайты ---
    def _emit_scene(self, name=None):
        if not self.bg_url:
            return []
        sprites = list(self.sprites.values()) or None
        return [_scene(name or self.bg_name or "scene", self.bg_url,
                       copy.deepcopy(sprites))]

    def _image_name(self, tokens):
        toks = [t for t in tokens
                if t not in ("with", "at", "behind", "zorder", "onlayer",
                             "as")]
        if not toks:
            return None
        if toks[0] in ("bg", "cg", "anim") and len(toks) > 1:
            return toks[1]
        return toks[0]

    def _scene(self, text):
        rest = text[5:].strip()
        tokens = rest.split()
        # отрезать with/at/...
        cut = len(tokens)
        for i, tok in enumerate(tokens):
            if tok in ("with", "at", "behind", "zorder", "onlayer"):
                cut = i
                break
        name = self._image_name(tokens[:cut])
        self.sprites = {}
        if not name:
            self.bg_name = self.bg_url = None
            return []
        self.prev_bg = (self.bg_name, self.bg_url)
        if not name.startswith(("ext_", "int_", "anim", "black")) \
                and name not in self.cg_names:
            self.cg_names.append(name)
        self.bg_name = name
        self.bg_url = _asset_url(name)
        return self._emit_scene(name)

    def _show(self, text):
        tokens = text[5:].strip().split()
        if not tokens:
            return []
        if tokens[0] in ("bg", "cg", "anim") or \
                re.match(r"^(d\d_|anim|ext_|int_|epilogue)", tokens[0]) or "_" in tokens[0]:
            return self._scene("scene " + " ".join(tokens))
        code = tokens[0]
        attrs = []
        pos = "center"
        i = 1
        while i < len(tokens):
            tok = tokens[i]
            if tok == "at" and i + 1 < len(tokens):
                pos = tokens[i + 1]
                i += 2
                continue
            if tok in ("with", "behind", "zorder", "onlayer", "as"):
                break
            attrs.append(tok)
            i += 1
        far = "far" in attrs or pos.startswith("far")
        attrs = [a for a in attrs if a != "far"]
        clothes = next((a for a in attrs if a in _CLOTHES), None)
        emotion = next((a for a in attrs if a not in _CLOTHES), "normal")
        if clothes is None:
            clothes = "pioneer"
        x = _POS_X.get(pos, 0.5)
        self.sprites[code] = _local_sprite(code, emotion, clothes, x, far)
        return self._emit_scene()

    def _hide(self, text):
        tokens = text[5:].strip().split()
        if not tokens:
            return []
        code = tokens[0]
        if code in ("cg", "anim", "bg") or code == self.bg_name:
            if self.prev_bg and self.prev_bg[1]:
                self.bg_name, self.bg_url = self.prev_bg
                return self._emit_scene()
            return []
        if code in self.sprites:
            del self.sprites[code]
            return self._emit_scene()
        return []


class EverlastingSummer(ModuleBase):
    name = "EverlastingSummer"
    version = "1.8.2"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Бесконечное лето: пролог, день первый и день второй визуальной новеллы с сохранениями",
        "en": "Everlasting Summer: visual novel prologue, day one and day two with save slots",
    }

    config = ModuleConfig(
        ConfigValue(
            "script_dir", LOCAL_SCRIPT_DIR,
            description="Папка с локальными .rpy скриптами игры "
                        "(prologue.rpy, day1.rpy … day7.rpy, endings.rpy, "
                        "epilogue.rpy, epilogue_mi.rpy, epilogue_uv.rpy, "
                        "zhenya.rpy). Также ищется в Download/scenario/",
            validator=String(),
        ),
        ConfigValue(
            "cut_speed", "3",
            description="Длительность катсцены в секундах, если в сценарии не указана своя",
            validator=String(),
        ),
    )

    _ui_texts = {
        "ru": {"cmd_bl": "Запустить ваше бесконечное лето, пролог, первый и второй день в лагере"},
        "en": {"cmd_bl": "Start your Everlasting Summer, the prologue, the first and second day at camp"},
    }
    strings = _ui_texts  # MCUB descriptions; UI reads _ui_texts (self.strings is replaced by MCUB)

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.dialogs_url = PROLOGUE_DIALOGS_URL
        self.routes_url = ROUTES_URL
        self.menu_image = MENU_BACKGROUND_URL
        self.save_image = SAVE_BACKGROUND_URL
        self.dialogs_data: Optional[Dict[str, Any]] = None
        self.routes_data: Optional[Dict[str, Any]] = None
        self.label_index: Dict[str, Any] = {}
        self._state: Dict[str, Any] = self._default_state()
        self._slots: Dict[str, Any] = {}
        self._settings: Dict[str, Any] = dict(DEFAULT_SETTINGS)
        self._gallery_seen: List[str] = []
        self._local_found: List[str] = []
        self._local_sig = None
        self._gallery_extra: List[str] = []
        self._me_id: Any = None
        self._local_counts: Dict[str, int] = {}

    @staticmethod
    def _default_state() -> Dict[str, Any]:
        return {"mode": "menu", "chapter": "prologue", "idx": 0,
                "pending": None, "scene": {}, "vars": {}}

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        await self._ensure_me_id()
        state = await self._db_get_json("state", {})
        if isinstance(state, dict) and state:
            self._state = {**self._default_state(), **state}
        slots = await self._db_get_json("slots", {})
        self._slots = slots if isinstance(slots, dict) else {}
        settings = await self._db_get_json("settings", {})
        if isinstance(settings, dict):
            self._settings = {**DEFAULT_SETTINGS, **settings}
        seen = await self._db_get_json("gallery", [])
        self._gallery_seen = [x for x in seen if isinstance(x, str)] \
            if isinstance(seen, list) else []

    # ---------- MCUB adapter ----------
    async def _ensure_me_id(self):
        if self._me_id is not None:
            return self._me_id
        try:
            me = await self.client.get_me()
            self._me_id = getattr(me, "id", None)
        except Exception:
            self._me_id = None
        return self._me_id

    @staticmethod
    def _call_sender_id(call):
        seen = set()
        stack = [call]
        while stack:
            obj = stack.pop()
            if obj is None or id(obj) in seen:
                continue
            seen.add(id(obj))
            for attr in ("sender_id", "user_id"):
                val = getattr(obj, attr, None)
                if isinstance(val, int) and val:
                    return val
            for attr in ("from_id", "sender", "event", "original_update",
                         "query", "_event"):
                val = getattr(obj, attr, None)
                if val is not None and not isinstance(val, (str, int, float, bool)):
                    stack.append(val)
            val = getattr(obj, "id", None)
            # id самого sender-объекта; у call/message id — не пользователь,
            # поэтому берём его только у объектов с username/first_name.
            if isinstance(val, int) and val and (
                    hasattr(obj, "username") or hasattr(obj, "first_name")):
                return val
        return None

    async def _owner_only(self, call) -> bool:
        """Кнопки игры — только владелец аккаунта юзербота."""
        me_id = await self._ensure_me_id()
        sender_id = self._call_sender_id(call)
        if me_id is not None and sender_id is not None and int(sender_id) == int(me_id):
            return True
        await self._answer_call(
            call, "Это чужая игра — кнопки только для владельца.", alert=True)
        return False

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

    def _cfg_float(self, key: str, default: float) -> float:
        try:
            return float(str(self._cfg(key, str(default))).replace(",", "."))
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

    def _inline_button(self, btn: Dict[str, Any]):
        """Обычная inline-кнопка, как в оригинале (reply_markup).

        Style — только если задан явно в спеке (в оригинале это лишь
        success у занятых слотов сохранений). Авто-стилизация по подписи
        убрана: она давала style="link" кнопке «Назад», а у обычных
        inline-кнопок Telethon такого стиля нет (link есть только у
        rich-кнопок) — Button.inline падал с ValueError вне try в
        _edit_call, и MCUB показывал Critical error на дисклеймере.
        """
        label = re.sub(r"<[^>]+>", "", str(btn.get("text", ""))).strip() or " "
        kwargs = {"args": tuple(btn.get("args") or ()), "ttl": 86400,
                  "allow_user": self._me_id}
        if btn.get("style"):
            kwargs["style"] = btn["style"]
        try:
            return self.Button.inline(label, btn.get("callback"), **kwargs)
        except Exception:
            kwargs.pop("style", None)
            return self.Button.inline(label, btn.get("callback"), **kwargs)

    def _buttons(self, rows):
        if not rows:
            return None
        return [[self._inline_button(btn) if isinstance(btn, dict) else btn
                 for btn in row] for row in rows]

    @staticmethod
    def _scene_link_text(text: str, photo_url) -> str:
        if not photo_url:
            return text
        return (f'{EMOJI["link"]} <a href="'
                f'{html.escape(str(photo_url), quote=True)}">Сцена</a>\n{text}')

    @staticmethod
    def _media_type(photo_url) -> str:
        return "gif" if str(photo_url).lower().split("?")[0].endswith(".gif") else "photo"

    async def _send_form(self, event, text: str, rows=None,
                         ttl: int = 3600, photo=None) -> bool:
        """Обычная inline-форма с фото, как utils.answer в оригинале."""
        chat_id = getattr(event, "chat_id", None) or getattr(
            self._msg(event), "chat_id", None)
        form = getattr(self.subinline, "form", None)
        if form is not None and chat_id:
            attempts = []
            if photo:
                attempts.append({"media": photo,
                                 "media_type": self._media_type(photo)})
            attempts.append({})
            for extra in attempts:
                try:
                    success, _msg = await form(
                        chat_id,
                        text if extra else self._scene_link_text(text, photo),
                        buttons=self._buttons(rows), ttl=ttl,
                        parse_mode="html", **extra)
                    if success:
                        try:
                            await self._msg(event).delete()
                        except Exception:
                            pass
                        return True
                except Exception as e:
                    logger.warning("%s: inline form failed: %s", self.name, e)
        await self._answer(event, self._scene_link_text(text, photo))
        return False

    async def _edit_call(self, call, text: str, rows=None,
                         photo=None) -> bool:
        """Правка обычной inline-формы: подпись + кнопки + фото сцены."""
        buttons = self._buttons(rows)
        attempts: List[Dict[str, Any]] = []
        if photo and not str(photo).startswith("http"):
            attempts.append({"file": photo})
        elif photo:
            try:
                from telethon.tl.types import (
                    InputMediaDocumentExternal, InputMediaPhotoExternal)
                media_cls = (InputMediaDocumentExternal
                             if self._media_type(photo) == "gif"
                             else InputMediaPhotoExternal)
                attempts.append({"media": media_cls(url=str(photo))})
            except Exception:
                pass
            attempts.append({"file": photo})
        attempts.append({})
        targets = [call]
        try:
            from core.lib.types.inline_message import InlineMessage
            targets.append(InlineMessage.from_event(call, kernel=self.kernel))
        except Exception:
            pass
        for extra in attempts:
            for target in targets:
                try:
                    await target.edit(text, buttons=buttons,
                                      parse_mode="html", **extra)
                    return True
                except Exception as e:
                    if "MessageNotModified" in type(e).__name__:
                        return True
                    logger.warning("%s: form edit failed: %s", self.name, e)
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

    # ---------- scenario data ----------
    async def json_load(self, url: str):
        last_error = None
        for i in range(3):
            try:
                def run():
                    req = Request(url, headers={"User-Agent": "Mozilla/5.0 HSunMods"})
                    with urlopen(req, timeout=60) as x:
                        return json.loads(x.read().decode("utf-8"))
                return await asyncio.to_thread(run)
            except Exception as e:
                last_error = e
                if i < 2:
                    await asyncio.sleep(1.5 * (i + 1))
        raise last_error

    # ---------- локальные .rpy скрипты ----------
    _LOCAL_FILES = [
        ("prologue", ["prologue.rpy", "prolog.rpy"]),
        ("day1", ["day1.rpy"]), ("day2", ["day2.rpy"]),
        ("day3", ["day3.rpy"]), ("day4", ["day4.rpy"]),
        ("day5", ["day5.rpy"]), ("day6", ["day6.rpy"]),
        ("day7", ["day7.rpy"]),
        ("endings", ["endings.rpy", "ending.rpy"]),
        ("epilogue", ["epilogue.rpy"]),
        ("epilogue_mi", ["epilogue_mi.rpy"]),
        ("epilogue_uv", ["epilogue_uv.rpy"]),
        ("zhenya", ["zhenya.rpy"]),
    ]

    def _script_dirs(self):
        home = os.path.expanduser("~")
        dirs = [self._cfg("script_dir", LOCAL_SCRIPT_DIR),
                LOCAL_SCRIPT_DIR,
                "/storage/emulated/0/EverlastingSummer",
                "/sdcard/Download/scenario",
                "/storage/emulated/0/Download/scenario",
                "/sdcard/Downloads/scenario",
                "/storage/emulated/0/Downloads/scenario",
                "/sdcard/Download",
                "/storage/emulated/0/Download",
                os.path.join(home, "storage/downloads/scenario"),
                os.path.join(home, "storage/downloads"),
                os.path.join(home, "storage/shared/Download/scenario"),
                os.path.join(home, "storage/shared/Download"),
                os.path.join(home, "EverlastingSummer"),
                os.path.join(home, "scenario"),
                os.path.join(home, "Downloads/scenario"),
                os.path.join(home, "Download/scenario")]
        out = []
        for d in dirs:
            if d and d not in out:
                out.append(d)
        return out

    def _find_local_files(self):
        """Ищет .rpy широко: EverlastingSummer, Download(s)/scenario,
        сама папка загрузок, es-tmp/game/scenario и вложенные scenario.
        Имена без учёта регистра, допускается суффикс .txt от браузера."""
        wanted = {}
        for key, names in self._LOCAL_FILES:
            for name in names:
                wanted[name.lower()] = key
                wanted[(name + ".txt").lower()] = key
        found = {}
        visited = set()

        def scan(base, depth):
            if len(found) >= len(self._LOCAL_FILES) or depth < 0:
                return
            try:
                real = os.path.realpath(base)
            except OSError:
                return
            if real in visited:
                return
            visited.add(real)
            try:
                entries = list(os.scandir(base))
            except OSError:
                return
            subdirs = []
            for entry in entries:
                try:
                    if entry.is_file():
                        key = wanted.get(entry.name.lower())
                        if key and key not in found and entry.stat().st_size > 0:
                            found[key] = entry.path
                    elif entry.is_dir() and not entry.name.startswith("."):
                        subdirs.append(entry.path)
                except OSError:
                    continue
            if depth == 0:
                return
            # Сначала вероятные папки, потом остальные (es-tmp и т.п.).
            subdirs.sort(key=lambda d: (
                0 if os.path.basename(d).lower() in
                ("scenario", "game", "everlastingsummer") else 1,
                os.path.basename(d).lower()))
            for d in subdirs:
                scan(d, depth - 1)
                if len(found) >= len(self._LOCAL_FILES):
                    return

        for base in self._script_dirs():
            # В широкой папке загрузок глубина 3 ловит
            # Download/es-tmp/game/scenario/day1.rpy.
            scan(base, 3)
            if len(found) >= len(self._LOCAL_FILES):
                break
        return found

    def _local_signature(self):
        sig = []
        for key, p in sorted(self._find_local_files().items()):
            try:
                st = os.stat(p)
                sig.append((key, p, st.st_mtime_ns, st.st_size))
            except OSError:
                sig.append((key, p, 0, 0))
        return tuple(sig)

    def _load_local_scripts(self):
        """Читает .rpy с телефона и парсит в узлы. Без сети."""
        files = self._find_local_files()
        self._local_counts = {}
        if not files:
            return {}, {}, [], []
        parser = _RenpyParser()
        order = [k for k, _ in self._LOCAL_FILES]
        segments = {}
        for key in order:
            if key not in files:
                continue
            try:
                with open(files[key], "r", encoding="utf-8-sig",
                          errors="replace") as fh:
                    text = fh.read(8 * 1024 * 1024)
            except OSError as e:
                logger.warning("%s: local script %s unreadable: %s",
                               self.name, files[key], e)
                continue
            end_label = f"local_{key}_end"
            try:
                nodes = parser.parse(text, end_label)
            except Exception as e:
                logger.warning("%s: local script %s parse failed: %s",
                               self.name, files[key], e)
                continue
            # следующий сегмент по цепочке: пролог -> день1 -> ... ->
            # день7 -> концовки -> эпилоги -> Женя
            idx = order.index(key)
            nxt = None
            for later in order[idx + 1:]:
                if later in files:
                    nxt = f"local_{later}_start"
                    break
                if later == "day1":
                    nxt = "day1_start"
                    break
                if later == "day2":
                    nxt = "day2_main1"
                    break
            wrapper = [_label(f"local_{key}_start")]
            if key == "day1":
                wrapper.append(_label("day1_start"))
            if key == "day2":
                wrapper.append(_label("day2_main1"))
            tail = [_label(end_label)]
            if nxt:
                tail.append(_jump(nxt))
            else:
                tail.append({"type": "chapter_end", "title": "Конец"})
            segments[key] = wrapper + nodes + tail
            self._local_counts[key] = sum(
                1 for n in nodes if isinstance(n, dict)
                and n.get("type") in ("dialogue", "narration"))
            logger.info("%s: local script %s: %d nodes, %d text",
                        self.name, files[key], len(nodes),
                        self._local_counts[key])
        return segments, parser.routes, sorted(segments.keys(),
                                               key=order.index), \
            list(parser.cg_names)

    def _menu_text(self):
        text = _UI["menu"]
        if self._local_found:
            text += "\nЛокальный скрипт (текст из файлов): " + ", ".join(
                f"{k}.rpy ({self._local_counts.get(k, 0)})"
                for k in self._local_found)
        else:
            text += ("\nЛокальный скрипт не найден: положи .rpy в "
                     "/sdcard/EverlastingSummer/ или Download/scenario/")
        return text

    async def load_data(self, force: bool = False) -> bool:
        sig = self._local_signature()
        if (self.dialogs_data is not None and self.routes_data is not None
                and not force and sig == self._local_sig):
            return True
        segments, local_routes, found, cg_names = \
            await asyncio.to_thread(self._load_local_scripts)
        self._local_found = found
        self._local_sig = sig
        self._gallery_extra = [n for n in cg_names
                               if n not in GALLERY_NAMES]
        prologue_nodes = None
        routes = {}
        if segments:
            # Файлы на телефоне есть — диалоги и текст только из них.
            # Встроенный пересказ и JSON-пролог не подмешиваем вообще,
            # иначе начало/пропущенные дни шли бы не из файлов.
            all_nodes = []
            for key, _names in self._LOCAL_FILES:
                if key in segments:
                    all_nodes += segments[key]
        else:
            try:
                dialogs = await self.json_load(self.dialogs_url)
                routes = await self.json_load(self.routes_url)
                prologue_nodes = dialogs.get("prologue") \
                    if isinstance(dialogs, dict) else None
            except Exception:
                prologue_nodes = None
            if not isinstance(prologue_nodes, list):
                return False
            all_nodes = list(prologue_nodes)
            all_nodes += copy.deepcopy(DAY1_NODES)
            all_nodes += copy.deepcopy(DAY2_NODES)
        self.dialogs_data = {"prologue": all_nodes}
        self.routes_data = routes if isinstance(routes, dict) else {}
        if not segments:
            self.routes_data.update(copy.deepcopy(DAY1_ROUTES))
            self.routes_data.update(copy.deepcopy(DAY2_ROUTES))
        self.routes_data.update(local_routes)
        if segments:
            sig_key = repr(sig)
            if self._state.get("script_sig") != sig_key:
                # Позиция от встроенного пересказа/старых файлов в новом
                # локальном сценарии бессмысленна — сброс в меню, чтобы
                # текст не продолжался из пересказа по старому индексу.
                self._state = {**self._default_state(),
                               "script_sig": sig_key}
                await self._db_set_json("state", self._state)
        self.label_index = {}
        for node_index, node in enumerate(all_nodes):
            if isinstance(node, dict) and node.get("type") == "label":
                # первый лейбл с именем побеждает (обёртки сегментов)
                self.label_index.setdefault(
                    node.get("name"), ("prologue", node_index))
        return True

    # ---------- state ----------
    def state_get(self) -> Dict[str, Any]:
        return self._state

    async def state_set(self, state_data: Dict[str, Any]) -> None:
        self._state = state_data
        await self._db_set_json("state", state_data)

    def slots_get(self) -> Dict[str, Any]:
        return self._slots

    async def slots_set(self, slots_data: Dict[str, Any]) -> None:
        self._slots = slots_data
        await self._db_set_json("slots", slots_data)

    def _set(self, key: str):
        return self._settings.get(key, DEFAULT_SETTINGS.get(key))

    async def _settings_save(self) -> None:
        await self._db_set_json("settings", self._settings)

    def _gallery_items(self):
        return list(GALLERY_ITEMS) + [(n, n) for n in self._gallery_extra]

    async def _gallery_unlock(self, name) -> None:
        if (name in GALLERY_NAMES or name in self._gallery_extra) \
                and name not in self._gallery_seen:
            self._gallery_seen.append(name)
            await self._db_set_json("gallery", self._gallery_seen)

    # ---------- UI ----------
    async def ui(self, target, text, kb=None, photo=None, is_call=False):
        # Как в оригинале: обычное сообщение/inline-форма с фото и
        # inline-кнопками, текст — HTML-подпись. Без rich.
        if is_call:
            if await self._edit_call(target, text, kb, photo=photo):
                return
            await self._send_form(target, text, kb, ttl=86400, photo=photo)
        else:
            await self._send_form(target, text, kb, ttl=86400, photo=photo)

    def menu_kb(self):
        return [
            [{"text": "Начать пролог", "callback": self._cb_new_game}],
            [{"text": "Сохранения", "callback": self._cb_save_menu,
              "args": ("load",)}],
            [{"text": "Галерея", "callback": self._cb_gallery,
              "args": (0,)},
             {"text": "Настройки", "callback": self._cb_settings}],
            [{"text": "Дисклеймер", "callback": self._cb_disclaimer}],
        ]

    def start_kb(self):
        # Как в оригинале маленькая «➤», плюс та же стрелка назад «◄».
        return [
            [{"text": "◄", "callback": self._cb_prev_step},
             {"text": "➤", "callback": self._cb_next_step}],
            [{"text": "Сохранить", "callback": self._cb_save_menu,
              "args": ("save",)}],
            [{"text": "Меню", "callback": self._cb_menu}],
        ]

    def save_kb(self, mode: str):
        slots = self.slots_get()
        row = []
        for i in range(1, 6):
            btn = {"text": str(i), "callback": self._cb_save_action,
                   "args": (mode, i)}
            if str(i) in slots:
                btn["style"] = "success"
            row.append(btn)
        return [row, [{"text": "Назад",
                       "callback": self._cb_back_from_saves}]]

    def _route_items(self, route_id: str, state=None):
        opts = (self.routes_data or {}).get(route_id, {}).get("options", {})
        vars_data = (state or {}).get("vars", {}) if isinstance(state, dict) else {}
        return [(txt, data) for txt, data in opts.items()
                if not (data or {}).get("cond")
                or _eval_expr(data["cond"], vars_data)]

    def choice_kb(self, route_id: str, state=None):
        rows = [[{"text": txt, "callback": self._cb_pick_option,
                  "args": (route_id, i)}]
                for i, (txt, _data) in enumerate(
                    self._route_items(route_id, state))]
        rows.append([{"text": "◄", "callback": self._cb_prev_step}])
        rows.append([{"text": "Сохранить", "callback": self._cb_save_menu,
                      "args": ("save",)}])
        rows.append([{"text": "Меню", "callback": self._cb_menu}])
        return rows

    def opening_kb(self):
        return [[{"text": _UI["opening_next"],
                  "callback": self._cb_opening_done}]]

    @staticmethod
    def state_preservation(state_data):
        return {
            "chapter": state_data.get("chapter"),
            "idx": state_data.get("idx", 0),
            "part": state_data.get("part", 0),
            "pending": copy.deepcopy(state_data.get("pending")),
            "scene": copy.deepcopy(state_data.get("scene")),
            "vars": copy.deepcopy(state_data.get("vars", {})),
            "history": copy.deepcopy(state_data.get("history", [])),
            "call_stack": copy.deepcopy(state_data.get("call_stack", [])),
            "mode": "play",
        }

    @staticmethod
    def scene_photo(state_data):
        u = (state_data.get("scene") or {}).get("raw_url")
        return u if isinstance(u, str) else None

    async def _resolve_photo(self, state_data):
        """Фон + спрайты персонажей одним кадром, как в игре.

        Спрайты в ассетах послойные (тело/одежда/лицо), поэтому кадр
        собирается через PIL и кэшируется в temp; без PIL или при
        ошибке сети — просто фон по URL.
        """
        scene = state_data.get("scene") or {}
        url = scene.get("raw_url")
        sprites = scene.get("sprites") if self._set("sprites") else None
        if not url or not sprites:
            return url if isinstance(url, str) else None
        import hashlib
        import os
        key = hashlib.sha1(
            json.dumps([url, sprites], sort_keys=True).encode()).hexdigest()
        cache_dir = os.path.join(os.path.expanduser("~"), ".cache",
                                 "everlasting_summer")
        try:
            os.makedirs(cache_dir, exist_ok=True)
        except Exception:
            import tempfile
            cache_dir = tempfile.gettempdir()
        path = os.path.join(cache_dir, f"es_scene_{key}.jpg")
        if os.path.exists(path) and os.path.getsize(path) > 0:
            return path
        mem = getattr(self, "_scene_cache", None)
        if mem is None:
            mem = self._scene_cache = {}
        if key in mem:
            return mem[key]
        def build():
            import io
            from concurrent.futures import ThreadPoolExecutor
            from PIL import Image
            urls = [url] + [u for spr in sprites
                            for u in spr.get("layers", [])]
            def fetch(u):
                req = Request(u, headers={"User-Agent": "Mozilla/5.0"})
                with urlopen(req, timeout=30) as r:
                    data = r.read()
                im = Image.open(io.BytesIO(data))
                im.load()
                return im
            with ThreadPoolExecutor(max_workers=8) as pool:
                images = list(pool.map(fetch, urls))
            bg = images[0].convert("RGBA")
            if bg.width > 1280:
                bg = bg.resize((1280, int(bg.height * 1280 / bg.width)),
                               Image.LANCZOS)
            idx = 1
            for spr in sprites:
                layers = spr.get("layers", [])
                comp = None
                for _ in layers:
                    im = images[idx].convert("RGBA"); idx += 1
                    if comp is None:
                        comp = im
                    else:
                        comp.alpha_composite(im)
                if comp is None:
                    continue
                # спрайт в игре ~ во всю высоту кадра
                th = bg.height
                if comp.height != th:
                    comp = comp.resize(
                        (int(comp.width * th / comp.height), th),
                        Image.LANCZOS)
                x = int(bg.width * float(spr.get("x", 0.5))) - comp.width // 2
                bg.alpha_composite(comp, (x, bg.height - comp.height))
            bg.convert("RGB").save(path, quality=80, optimize=True)
            return path
        try:
            result = await asyncio.to_thread(build)
            mem[key] = result
            return result
        except Exception as e:
            logger.warning("%s: scene composite failed: %s", self.name, e)
            return url

    def _prefetch_next(self, state_data):
        """Фоновая предзагрузка следующего кадра со спрайтами."""
        try:
            nodes = (self.dialogs_data or {}).get("prologue", [])
            idx = state_data.get("idx", 0) + 1
            for node in nodes[idx:idx + 6]:
                if isinstance(node, dict) and node.get("type") == "scene" \
                        and node.get("sprites"):
                    fake = {"scene": {"raw_url": node.get("raw_url"),
                                      "sprites": node.get("sprites")}}
                    asyncio.ensure_future(self._resolve_photo(fake))
                    return
        except Exception:
            pass

    @staticmethod
    def wait_text(t: str):
        return [x.strip() for x in str(t).split("{w}") if x.strip()] or [str(t)]

    @staticmethod
    def _scenario_html(text: str) -> str:
        """Текст сценария содержит HTML (<i>Этот</i> сон...).

        В оригинале он уходит как есть и парсится (parse_mode=html).
        Экранируем всё, затем возвращаем разрешённые теги, чтобы
        <i>/<b> рендерились, а не показывались сырыми.
        """
        out = html.escape(str(text))
        out = re.sub(r"&lt;(/?(?:i|b|u|s|code|pre|blockquote))&gt;",
                     r"<\1>", out)
        out = out.replace("&lt;br/&gt;", "<br/>").replace("&lt;br&gt;", "<br/>")
        return out

    @staticmethod
    def _interpolate(text, state_data):
        vars_data = (state_data or {}).get("vars", {})

        def repl(m):
            name = m.group(1).strip()
            if name in vars_data:
                return str(vars_data[name])
            return {"player_name": "Семён"}.get(name, "")

        return re.sub(r"\[([\w.]+)\]", repl, str(text))

    def render_dialogs(self, state_data):
        pending = state_data.get("pending") or {}
        if pending.get("type") == "dialogue":
            who = (pending.get("character") or pending.get("char_id")
                   or _UI["or_character"]).strip()
            txt = self._interpolate(
                " ".join(pending.get("parts", [])[: pending.get("part", 1)]),
                state_data)
            return (f"<b>{html.escape(who)}:</b>\n"
                    f"<blockquote>{self._scenario_html(txt)}</blockquote>")
        if pending.get("type") == "narration":
            txt = self._interpolate(
                " ".join(pending.get("parts", [])[: pending.get("part", 1)]),
                state_data)
            return self._scenario_html(txt)
        return ""

    def is_ending_label(self, name: str):
        return name in (self.routes_data or {}).get("endings", {}).get("labels", [])

    async def go(self, call, state_data):
        try:
            cut_speed = float(self._set("cut_speed"))
        except (TypeError, ValueError):
            cut_speed = self._cfg_float("cut_speed", 3.0)
        steps = 0
        while True:
            steps += 1
            if steps > 20000:
                logger.warning("%s: scenario loop guard", self.name)
                state_data["mode"] = "menu"
                await self.state_set(state_data)
                await self.ui(call, self._menu_text(), self.menu_kb(),
                              self.menu_image, is_call=True)
                return
            chapter_nodes = (self.dialogs_data or {}).get("prologue", [])
            node_index = state_data.get("idx", 0)
            if node_index >= len(chapter_nodes):
                ending_name = (self.routes_data or {}).get(
                    "endings", {}).get("fallback", "main_bad_ending")
                state_data["mode"] = "ended"
                state_data["ending"] = ending_name
                await self.state_set(state_data)
                await self.ui(call, _UI["end"].format(html.escape(str(ending_name))),
                              self.menu_kb(), await self._resolve_photo(state_data),
                              is_call=True)
                return

            node = chapter_nodes[node_index]
            node_type = node.get("type") if isinstance(node, dict) else None

            if node_type == "chapter_end":
                state_data["mode"] = "ended"
                state_data["ending"] = node.get("title", "chapter_end")
                state_data["pending"] = None
                await self.state_set(state_data)
                await self.ui(
                    call,
                    _UI["end"].format(html.escape(str(node.get("title", "")))),
                    self.menu_kb(), await self._resolve_photo(state_data), is_call=True)
                return

            if node_type == "label" and node.get("kind") != "opening":
                if self.is_ending_label(node.get("name")):
                    state_data["mode"] = "ended"
                    state_data["ending"] = node.get("name")
                    await self.state_set(state_data)
                    await self.ui(
                        call, _UI["end"].format(html.escape(str(node.get("name")))),
                        self.menu_kb(), await self._resolve_photo(state_data), is_call=True)
                    return
                state_data["idx"] = node_index + 1
                continue

            if node_type == "set_var":
                vars_data = dict(state_data.get("vars") or {})
                _exec_assign(node.get("expr", ""), vars_data)
                state_data["vars"] = vars_data
                state_data["idx"] = node_index + 1
                continue

            if node_type == "cond_jump":
                if _eval_expr(node.get("expr", ""),
                              state_data.get("vars") or {}):
                    target = self.label_index.get(node.get("label"))
                    if target:
                        state_data["chapter"], state_data["idx"] = target
                        continue
                state_data["idx"] = node_index + 1
                continue

            if node_type == "call":
                target = self.label_index.get(node.get("label"))
                if target:
                    stack = list(state_data.get("call_stack") or [])
                    stack.append(node_index + 1)
                    state_data["call_stack"] = stack[-50:]
                    state_data["chapter"], state_data["idx"] = target
                else:
                    state_data["idx"] = node_index + 1
                continue

            if node_type == "return":
                stack = list(state_data.get("call_stack") or [])
                if stack:
                    state_data["idx"] = stack.pop()
                    state_data["call_stack"] = stack
                else:
                    target = self.label_index.get(node.get("end"))
                    if target:
                        state_data["chapter"], state_data["idx"] = target
                    else:
                        state_data["idx"] = node_index + 1
                continue

            if node_type == "pause":
                state_data["idx"] = node_index + 1
                if self._set("cutscenes"):
                    try:
                        delay = min(float(node.get("duration", 1.0)), 5.0)
                    except (TypeError, ValueError):
                        delay = 0.0
                    if delay > 0:
                        await asyncio.sleep(delay)
                continue

            if node_type == "jump":
                jump_target = self.label_index.get(node.get("label"))
                if jump_target:
                    state_data["chapter"], state_data["idx"] = jump_target
                else:
                    state_data["idx"] = node_index + 1
                continue

            if node_type == "scene":
                await self._gallery_unlock(node.get("name"))
                if (not self._set("gifs")
                        and str(node.get("raw_url", "")).lower()
                        .split("?")[0].endswith(".gif")):
                    # Гифки выключены в настройках — пропускаем кадр.
                    state_data["idx"] = node_index + 1
                    continue
                state_data["scene"] = {
                    "raw_url": node.get("raw_url"),
                    "location": node.get("location"),
                    "action": node.get("action"),
                    "kind": node.get("kind"),
                    "name": node.get("name"),
                    "sprites": node.get("sprites"),
                }
                state_data["idx"] = node_index + 1
                next_node = (chapter_nodes[state_data["idx"]]
                             if state_data["idx"] < len(chapter_nodes) else None)
                if (self._set("cutscenes")
                        and isinstance(next_node, dict)
                        and next_node.get("type") == "scene"):
                    duration = node.get("duration")
                    try:
                        delay = float(duration) if duration is not None else cut_speed
                    except (TypeError, ValueError):
                        delay = 0.0
                    delay = max(0.0, delay)
                    await self.state_set(state_data)
                    await self.ui(call, _UI["cutscene_text"], None,
                                  await self._resolve_photo(state_data), is_call=True)
                    if delay > 0:
                        await asyncio.sleep(delay)
                    continue
                continue

            if node_type in ("dialogue", "narration"):
                state_data["pending"] = {
                    "type": node_type,
                    "parts": self.wait_text(node.get("text", "")),
                    "part": 1,
                    "char_id": node.get("char_id"),
                    "character": node.get("character"),
                }
                state_data["mode"] = "play"
                await self.state_set(state_data)
                await self.ui(call, self.render_dialogs(state_data),
                              self.start_kb(), await self._resolve_photo(state_data),
                              is_call=True)
                self._prefetch_next(state_data)
                return

            if node_type == "route":
                route_id = node.get("id")
                question = ((self.routes_data or {}).get(route_id, {}).get("question")
                            or _UI["default_route_question"])
                state_data["pending"] = {"type": "route", "id": route_id}
                state_data["mode"] = "play"
                await self.state_set(state_data)
                await self.ui(call, self._scenario_html(question), self.choice_kb(route_id, state_data),
                              await self._resolve_photo(state_data), is_call=True)
                return

            if node_type == "opening" or (
                    node_type == "label" and node.get("kind") == "opening"):
                state_data["scene"] = {
                    "raw_url": node.get("raw_url"),
                    "location": node.get("location"),
                    "action": node.get("action"),
                    "kind": node.get("kind") or "opening",
                    "name": node.get("name") or "opening",
                }
                state_data["pending"] = {"type": "opening"}
                state_data["mode"] = "play"
                state_data["idx"] = node_index + 1
                await self.state_set(state_data)
                await self.ui(call, _UI["opening_title"], self.opening_kb(),
                              await self._resolve_photo(state_data), is_call=True)
                return

            state_data["idx"] = node_index + 1

    # ---------- history (кнопка «◄» назад) ----------
    @staticmethod
    def _snapshot(state):
        return {"idx": state.get("idx", 0),
                "pending": copy.deepcopy(state.get("pending")),
                "scene": copy.deepcopy(state.get("scene")),
                "vars": copy.deepcopy(state.get("vars", {})),
                "mode": state.get("mode", "play"),
                "chapter": state.get("chapter"),
                "call_stack": copy.deepcopy(state.get("call_stack", []))}

    def _push_history(self, state):
        hist = list(state.get("history") or [])
        snap = self._snapshot(state)
        if not hist or hist[-1] != snap:
            hist.append(snap)
        state["history"] = hist[-100:]

    async def _render_current(self, call, state):
        pending = state.get("pending") or {}
        if pending.get("type") == "route":
            route_id = pending.get("id")
            question = ((self.routes_data or {}).get(route_id, {})
                        .get("question") or _UI["default_route_question"])
            await self.ui(call, self._scenario_html(question),
                          self.choice_kb(route_id, state),
                          await self._resolve_photo(state), is_call=True)
            return
        if pending.get("type") in ("dialogue", "narration"):
            await self.ui(call, self.render_dialogs(state), self.start_kb(),
                          await self._resolve_photo(state), is_call=True)
            return
        await self.go(call, state)

    async def _cb_prev_step(self, call):
        if not await self._owner_only(call):
            return
        if not await self.load_data():
            await self._answer_call(call, "Не удалось загрузить сценарий", alert=True)
            return
        state = self.state_get()
        hist = list(state.get("history") or [])
        if not hist:
            await self._answer_call(call, "Назад некуда", alert=True)
            return
        snap = hist.pop()
        state.update(snap)
        state["history"] = hist
        state["mode"] = "play"
        await self.state_set(state)
        await self._render_current(call, state)

    # ---------- callbacks ----------
    async def _cb_menu(self, call):
        if not await self._owner_only(call):
            return
        state = self.state_get()
        state["mode"] = "menu"
        state["pending"] = None
        await self.state_set(state)
        await self.ui(call, self._menu_text(), self.menu_kb(), self.menu_image,
                      is_call=True)

    async def _cb_disclaimer(self, call):
        if not await self._owner_only(call):
            return
        await self.ui(call, _UI["disclaimer"],
                      [[{"text": "Назад", "callback": self._cb_menu}]],
                      self.menu_image, is_call=True)

    # ---------- галерея и настройки, как в игре ----------
    def gallery_kb(self, index: int):
        total = len(self._gallery_items())
        return [
            [{"text": "◄", "callback": self._cb_gallery,
              "args": ((index - 1) % total,)},
             {"text": f"{index + 1}/{total}", "callback": self._cb_gallery,
              "args": (index,)},
             {"text": "➤", "callback": self._cb_gallery,
              "args": ((index + 1) % total,)}],
            [{"text": "Назад", "callback": self._cb_menu}],
        ]

    async def _cb_gallery(self, call, index: int = 0):
        if not await self._owner_only(call):
            return
        items = self._gallery_items()
        total = len(items)
        index = int(index) % total
        name, title = items[index]
        unlocked = bool(self._set("gallery_all")) or name in self._gallery_seen
        opened = total if self._set("gallery_all") else len(
            [x for x in self._gallery_seen
             if x in GALLERY_NAMES or x in self._gallery_extra])
        header = _UI["gallery_header"].format(opened, total)
        if unlocked:
            text = f"{header}\n<b>{html.escape(title)}</b>"
            photo = _ASSETS + f"cg/{name}.jpg"
        else:
            text = f"{header}\n{_UI['gallery_locked']}"
            photo = GALLERY_LOCKED_URL
        await self.ui(call, text, self.gallery_kb(index), photo,
                      is_call=True)

    def settings_kb(self):
        def mark(key):
            return "✅" if self._set(key) else "❌"
        return [
            [{"text": f"Катсцены {mark('cutscenes')}",
              "callback": self._cb_setting_toggle, "args": ("cutscenes",)}],
            [{"text": f"Гифки {mark('gifs')}",
              "callback": self._cb_setting_toggle, "args": ("gifs",)}],
            [{"text": f"Спрайты персонажей {mark('sprites')}",
              "callback": self._cb_setting_toggle, "args": ("sprites",)}],
            [{"text": f"Пауза катсцены: {self._set('cut_speed')} с",
              "callback": self._cb_setting_speed}],
            [{"text": f"Галерея: все CG сразу {mark('gallery_all')}",
              "callback": self._cb_setting_toggle,
              "args": ("gallery_all",)}],
            [{"text": "Сбросить галерею",
              "callback": self._cb_gallery_reset}],
            [{"text": "Назад", "callback": self._cb_menu}],
        ]

    async def _cb_settings(self, call):
        if not await self._owner_only(call):
            return
        await self.ui(call, _UI["settings_header"], self.settings_kb(),
                      self.menu_image, is_call=True)

    async def _cb_setting_toggle(self, call, key: str):
        if not await self._owner_only(call):
            return
        if key not in DEFAULT_SETTINGS:
            return
        self._settings[key] = not bool(self._set(key))
        await self._settings_save()
        await self._cb_settings(call)

    async def _cb_setting_speed(self, call):
        if not await self._owner_only(call):
            return
        speeds = [0, 1, 2, 3, 5]
        try:
            current = float(self._set("cut_speed"))
        except (TypeError, ValueError):
            current = 3
        nxt = speeds[(speeds.index(current) + 1) % len(speeds)] \
            if current in speeds else 3
        self._settings["cut_speed"] = nxt
        await self._settings_save()
        await self._cb_settings(call)

    async def _cb_gallery_reset(self, call):
        if not await self._owner_only(call):
            return
        self._gallery_seen = []
        await self._db_set_json("gallery", [])
        await self._answer_call(call, "Галерея сброшена", alert=True)
        await self._cb_settings(call)

    async def _cb_new_game(self, call):
        if not await self._owner_only(call):
            return
        if not await self.load_data():
            await self._answer_call(
                call, "Не удалось загрузить сценарий", alert=True)
            return
        state = self.state_get()
        state.update({"chapter": "prologue", "idx": 0, "part": 0,
                      "pending": None, "scene": {}, "vars": {},
                      "history": [], "mode": "play",
                      "script_sig": repr(self._local_sig)})
        await self.state_set(state)
        await self.go(call, state)

    async def _cb_next_step(self, call):
        if not await self._owner_only(call):
            return
        if not await self.load_data():
            await self._answer_call(
                call, "Не удалось загрузить сценарий", alert=True)
            return
        state = self.state_get()
        self._push_history(state)
        pending = state.get("pending") or {}
        if pending.get("type") == "opening":
            await self._cb_opening_done(call)
            return
        if pending.get("type") in ("dialogue", "narration"):
            if pending.get("part", 1) < len(pending.get("parts", [])):
                pending["part"] += 1
                state["pending"] = pending
                await self.state_set(state)
                await self.ui(call, self.render_dialogs(state), self.start_kb(),
                              await self._resolve_photo(state), is_call=True)
                return
            state["idx"] = state.get("idx", 0) + 1
            state["pending"] = None
            await self.state_set(state)
            await self.go(call, state)
            return
        await self.go(call, state)

    async def _cb_opening_done(self, call):
        if not await self._owner_only(call):
            return
        # После опенинга сюжет продолжается: день первый (автобус, лагерь).
        if not await self.load_data():
            await self._answer_call(
                call, "Не удалось загрузить сценарий", alert=True)
            return
        state = self.state_get()
        state["pending"] = None
        state["mode"] = "play"
        await self.state_set(state)
        await self.go(call, state)

    async def _cb_pick_option(self, call, route_id: str, option_index: int):
        if not await self._owner_only(call):
            return
        if not await self.load_data():
            await self._answer_call(
                call, "Не удалось загрузить сценарий", alert=True)
            return
        state = self.state_get()
        self._push_history(state)
        items = self._route_items(route_id, state)
        if option_index < 0 or option_index >= len(items):
            return
        _, option_data = items[option_index]
        effects = (option_data or {}).get("effects") or {}
        if isinstance(effects, dict) and effects:
            vars_data = dict(state.get("vars") or {})
            for key, delta in effects.items():
                try:
                    vars_data[key] = vars_data.get(key, 0) + delta
                except TypeError:
                    vars_data[key] = delta
            state["vars"] = vars_data
        jump_label = (option_data or {}).get("jump")
        if jump_label and jump_label in self.label_index:
            state["chapter"], state["idx"] = self.label_index[jump_label]
        else:
            state["idx"] = state.get("idx", 0) + 1
        state["pending"] = None
        await self.state_set(state)
        await self.go(call, state)

    async def _cb_save_menu(self, call, mode: str):
        if not await self._owner_only(call):
            return
        state = self.state_get()
        state["slots_from_menu"] = state.get("mode") == "menu"
        state["mode"] = "slots"
        await self.state_set(state)
        title = _UI["save_header"] if mode == "save" else _UI["load_header"]
        await self.ui(call, title, self.save_kb(mode), self.save_image,
                      is_call=True)

    async def _cb_back_from_saves(self, call):
        if not await self._owner_only(call):
            return
        state = self.state_get()
        if state.get("slots_from_menu"):
            state["slots_from_menu"] = False
            state["mode"] = "menu"
            state["pending"] = None
            await self.state_set(state)
            await self._cb_menu(call)
            return
        if state.get("chapter") and state.get("mode") != "menu":
            if not await self.load_data():
                await self._answer_call(
                    call, "Не удалось загрузить сценарий", alert=True)
                return
            state["mode"] = "play"
            await self.state_set(state)
            pending = state.get("pending") or {}
            if pending.get("type") == "route":
                route_id = pending.get("id")
                question = ((self.routes_data or {}).get(route_id, {})
                            .get("question") or _UI["default_route_question"])
                await self.ui(call, self._scenario_html(question), self.choice_kb(route_id, state),
                              await self._resolve_photo(state), is_call=True)
                return
            await self.ui(call, self.render_dialogs(state) or _UI["or_game"],
                          self.start_kb(), await self._resolve_photo(state), is_call=True)
            return
        await self._cb_menu(call)

    async def _cb_save_action(self, call, mode: str, n: int):
        if not await self._owner_only(call):
            return
        slots = self.slots_get()
        state = self.state_get()
        slot_key = str(n)
        if mode == "save":
            if slot_key in slots:
                state["mode"] = "ask_rewrite"
                await self.state_set(state)
                kb = [
                    [{"text": "Да", "callback": self._cb_rewrite_true,
                      "args": (n,)},
                     {"text": "Нет", "callback": self._cb_save_menu,
                      "args": ("save",)}],
                    [{"text": "Назад",
                      "callback": self._cb_back_from_saves}],
                ]
                await self.ui(call, _UI["rewrite"].format(n), kb,
                              self.save_image, is_call=True)
                return
            slots[slot_key] = self.state_preservation(state)
            await self.slots_set(slots)
            await self._answer_call(call, _UI["saved"].format(n), alert=True)
            await self._cb_save_menu(call, "save")
            return
        if slot_key not in slots:
            await self._answer_call(call, _UI["empty"].format(n), alert=True)
            return
        if not await self.load_data():
            await self._answer_call(
                call, "Не удалось загрузить сценарий", alert=True)
            return
        loaded_state = copy.deepcopy(slots[slot_key])
        await self.state_set(loaded_state)
        await self._answer_call(call, _UI["loaded"].format(n), alert=True)
        await self.go(call, loaded_state)

    async def _cb_rewrite_true(self, call, n: int):
        if not await self._owner_only(call):
            return
        slots = self.slots_get()
        state = self.state_get()
        slots[str(n)] = self.state_preservation(state)
        await self.slots_set(slots)
        await self._answer_call(call, _UI["saved"].format(n), alert=True)
        await self._cb_save_menu(call, "save")

    # ---------- commands ----------
    @command("bl",
             doc_ru="Запустить ваше бесконечное лето, пролог, первый и второй день в лагере",
             doc_en="Start your Everlasting Summer, the prologue, the first and second day at camp")
    async def cmd_bl(self, message):
        """Start your Everlasting Summer, the prologue, the first and second day at camp"""
        message = self._msg(message)
        await self._ensure_me_id()
        if not await self.load_data():
            await self._answer(message, _UI["bad"])
            return
        await self.ui(message, self._menu_text(), self.menu_kb(), self.menu_image)
