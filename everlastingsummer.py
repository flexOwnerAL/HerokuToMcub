# meta developer: @H_SunMods && ported to mcub by @rootslop
# requires: pillow
# meta banner: https://i.ibb.co/LdN9FXjc/logo.webp

# name: EverlastingSummer
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.6.0
# description: Бесконечное лето: пролог и день первый визуальной новеллы с сохранениями (нативный порт под MCUB)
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

import asyncio
import copy
import html
import json
import logging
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
           "upset": 2, "cry": 3, "shy": 3, "surp1": 3, "surp2": 3,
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
    {"type": "chapter_end", "title": "День первый — конец"},
]


_UI = {
    "menu": "<b>Пролог</b>",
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


class EverlastingSummer(ModuleBase):
    name = "EverlastingSummer"
    version = "1.6.0"
    author = "@H_SunMods && ported to mcub by @rootslop"
    description = {
        "ru": "Бесконечное лето: пролог и день первый визуальной новеллы с сохранениями",
        "en": "Everlasting Summer: visual novel prologue and day one with save slots",
    }

    config = ModuleConfig(
        ConfigValue(
            "cut_speed", "3",
            description="Длительность катсцены в секундах, если в сценарии не указана своя",
            validator=String(),
        ),
    )

    strings = {
        "ru": {"cmd_bl": "Запустить ваше бесконечное лето, пролог и первый день в лагере"},
        "en": {"cmd_bl": "Start your Everlasting Summer, the prologue and the first day at camp"},
    }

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

    @staticmethod
    def _default_state() -> Dict[str, Any]:
        return {"mode": "menu", "chapter": "prologue", "idx": 0,
                "pending": None, "scene": {}, "vars": {}}

    async def on_load(self) -> None:
        await super().on_load()
        self._store_config_schema()
        state = await self._db_get_json("state", {})
        if isinstance(state, dict) and state:
            self._state = {**self._default_state(), **state}
        slots = await self._db_get_json("slots", {})
        self._slots = slots if isinstance(slots, dict) else {}
        settings = await self._db_get_json("settings", {})
        if isinstance(settings, dict):
            self._settings = {**DEFAULT_SETTINGS, **settings}
        seen = await self._db_get_json("gallery", [])
        self._gallery_seen = [x for x in seen if x in GALLERY_NAMES] \
            if isinstance(seen, list) else []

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
        table = self.strings.get(lang) or {}
        if key in table:
            return table[key]
        for fallback in ("ru", "en"):
            table = self.strings.get(fallback) or {}
            if key in table:
                return table[key]
        return key

    @staticmethod
    def _msg(event):
        return getattr(event, "message", event)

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
                  "allow_user": "all"}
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

    async def load_data(self, force: bool = False) -> bool:
        if self.dialogs_data is not None and self.routes_data is not None and not force:
            return True
        try:
            dialogs = await self.json_load(self.dialogs_url)
            routes = await self.json_load(self.routes_url)
        except Exception:
            return False
        prologue_nodes = dialogs.get("prologue") if isinstance(dialogs, dict) else None
        if not isinstance(prologue_nodes, list):
            return False
        all_nodes = list(prologue_nodes) + copy.deepcopy(DAY1_NODES)
        self.dialogs_data = {"prologue": all_nodes}
        self.routes_data = routes if isinstance(routes, dict) else {}
        self.routes_data.update(copy.deepcopy(DAY1_ROUTES))
        self.label_index = {}
        for node_index, node in enumerate(all_nodes):
            if isinstance(node, dict) and node.get("type") == "label":
                self.label_index[node.get("name")] = ("prologue", node_index)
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

    async def _gallery_unlock(self, name) -> None:
        if name in GALLERY_NAMES and name not in self._gallery_seen:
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
              "args": (0,)}],
            [{"text": "Настройки", "callback": self._cb_settings}],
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

    def choice_kb(self, route_id: str):
        opts = (self.routes_data or {}).get(route_id, {}).get("options", {})
        rows = [[{"text": txt, "callback": self._cb_pick_option,
                  "args": (route_id, i)}]
                for i, txt in enumerate(opts.keys())]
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
        import tempfile
        key = hashlib.sha1(
            json.dumps([url, sprites], sort_keys=True).encode()).hexdigest()
        path = os.path.join(tempfile.gettempdir(), f"es_scene_{key}.jpg")
        if os.path.exists(path):
            return path
        def build():
            import io
            from PIL import Image
            def fetch(u):
                req = Request(u, headers={"User-Agent": "Mozilla/5.0"})
                with urlopen(req, timeout=60) as r:
                    return Image.open(io.BytesIO(r.read()))
            bg = fetch(url).convert("RGBA")
            for spr in sprites:
                for layer_url in spr.get("layers", []):
                    im = fetch(layer_url).convert("RGBA")
                    x = int(bg.width * float(spr.get("x", 0.5))) - im.width // 2
                    layer = Image.new("RGBA", bg.size, (0, 0, 0, 0))
                    layer.alpha_composite(im, (x, bg.height - im.height))
                    bg.alpha_composite(layer)
            bg.convert("RGB").save(path, quality=88)
            return path
        try:
            return await asyncio.to_thread(build)
        except Exception as e:
            logger.warning("%s: scene composite failed: %s", self.name, e)
            return url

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

    def render_dialogs(self, state_data):
        pending = state_data.get("pending") or {}
        if pending.get("type") == "dialogue":
            who = (pending.get("character") or pending.get("char_id")
                   or _UI["or_character"]).strip()
            txt = " ".join(pending.get("parts", [])[: pending.get("part", 1)])
            return (f"<b>{html.escape(who)}:</b>\n"
                    f"<blockquote>{self._scenario_html(txt)}</blockquote>")
        if pending.get("type") == "narration":
            txt = " ".join(pending.get("parts", [])[: pending.get("part", 1)])
            return self._scenario_html(txt)
        return ""

    def is_ending_label(self, name: str):
        return name in (self.routes_data or {}).get("endings", {}).get("labels", [])

    async def go(self, call, state_data):
        try:
            cut_speed = float(self._set("cut_speed"))
        except (TypeError, ValueError):
            cut_speed = self._cfg_float("cut_speed", 3.0)
        while True:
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
                return

            if node_type == "route":
                route_id = node.get("id")
                question = ((self.routes_data or {}).get(route_id, {}).get("question")
                            or _UI["default_route_question"])
                state_data["pending"] = {"type": "route", "id": route_id}
                state_data["mode"] = "play"
                await self.state_set(state_data)
                await self.ui(call, self._scenario_html(question), self.choice_kb(route_id),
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
                "chapter": state.get("chapter")}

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
                          self.choice_kb(route_id),
                          await self._resolve_photo(state), is_call=True)
            return
        if pending.get("type") in ("dialogue", "narration"):
            await self.ui(call, self.render_dialogs(state), self.start_kb(),
                          await self._resolve_photo(state), is_call=True)
            return
        await self.go(call, state)

    async def _cb_prev_step(self, call):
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
        state = self.state_get()
        state["mode"] = "menu"
        state["pending"] = None
        await self.state_set(state)
        await self.ui(call, _UI["menu"], self.menu_kb(), self.menu_image,
                      is_call=True)

    async def _cb_disclaimer(self, call):
        await self.ui(call, _UI["disclaimer"],
                      [[{"text": "Назад", "callback": self._cb_menu}]],
                      self.menu_image, is_call=True)

    # ---------- галерея и настройки, как в игре ----------
    def gallery_kb(self, index: int):
        total = len(GALLERY_ITEMS)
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
        total = len(GALLERY_ITEMS)
        index = int(index) % total
        name, title = GALLERY_ITEMS[index]
        unlocked = bool(self._set("gallery_all")) or name in self._gallery_seen
        opened = total if self._set("gallery_all") else len(self._gallery_seen)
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
        await self.ui(call, _UI["settings_header"], self.settings_kb(),
                      self.menu_image, is_call=True)

    async def _cb_setting_toggle(self, call, key: str):
        if key not in DEFAULT_SETTINGS:
            return
        self._settings[key] = not bool(self._set(key))
        await self._settings_save()
        await self._cb_settings(call)

    async def _cb_setting_speed(self, call):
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
        self._gallery_seen = []
        await self._db_set_json("gallery", [])
        await self._answer_call(call, "Галерея сброшена", alert=True)
        await self._cb_settings(call)

    async def _cb_new_game(self, call):
        if not await self.load_data():
            await self._answer_call(
                call, "Не удалось загрузить сценарий", alert=True)
            return
        state = self.state_get()
        state.update({"chapter": "prologue", "idx": 0, "part": 0,
                      "pending": None, "scene": {}, "vars": {},
                      "history": [], "mode": "play"})
        await self.state_set(state)
        await self.go(call, state)

    async def _cb_next_step(self, call):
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
        if not await self.load_data():
            await self._answer_call(
                call, "Не удалось загрузить сценарий", alert=True)
            return
        state = self.state_get()
        self._push_history(state)
        items = list(((self.routes_data or {}).get(route_id, {})
                      .get("options") or {}).items())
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
        state = self.state_get()
        state["slots_from_menu"] = state.get("mode") == "menu"
        state["mode"] = "slots"
        await self.state_set(state)
        title = _UI["save_header"] if mode == "save" else _UI["load_header"]
        await self.ui(call, title, self.save_kb(mode), self.save_image,
                      is_call=True)

    async def _cb_back_from_saves(self, call):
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
                await self.ui(call, self._scenario_html(question), self.choice_kb(route_id),
                              await self._resolve_photo(state), is_call=True)
                return
            await self.ui(call, self.render_dialogs(state) or _UI["or_game"],
                          self.start_kb(), await self._resolve_photo(state), is_call=True)
            return
        await self._cb_menu(call)

    async def _cb_save_action(self, call, mode: str, n: int):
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
        slots = self.slots_get()
        state = self.state_get()
        slots[str(n)] = self.state_preservation(state)
        await self.slots_set(slots)
        await self._answer_call(call, _UI["saved"].format(n), alert=True)
        await self._cb_save_menu(call, "save")

    # ---------- commands ----------
    @command("bl",
             doc_ru="Запустить ваше бесконечное лето, пролог и первый день в лагере",
             doc_en="Start your Everlasting Summer, the prologue and the first day at camp")
    async def cmd_bl(self, message):
        """Start your Everlasting Summer, the prologue and the first day at camp"""
        message = self._msg(message)
        if not await self.load_data():
            await self._answer(message, _UI["bad"])
            return
        await self.ui(message, _UI["menu"], self.menu_kb(), self.menu_image)
