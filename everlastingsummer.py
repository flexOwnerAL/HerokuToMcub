# meta developer: @H_SunMods && ported to mcub by @rootslop
# requires: pillow
# meta banner: https://i.ibb.co/LdN9FXjc/logo.webp

# name: EverlastingSummer
# author: @H_SunMods && ported to mcub by @rootslop
# version: 1.3.0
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
MENU_BACKGROUND_URL = "https://raw.githubusercontent.com/SunnexGB/Heroku-Modules/main/Assets/Everlasting_Summer/images/1920/in_telegram_images/Start_Menu.jpg"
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


def _spr(code, pose, clothes, face, x=0.5):
    """Спрайт персонажа поверх фона, как в игре: тело+одежда+лицо."""
    base = _ASSETS + f"sprites/normal/{code}/{code}_{pose}_"
    return {"layers": [base + "body.png", base + clothes + ".png",
                       base + face + ".png"], "x": x}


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
            "Ответить": {"jump": "day1_gate_answer", "effects": {"sl_points": 1}},
            "Промолчать": {"jump": "day1_gate_silent", "effects": {}},
        },
    },
    "day1_electronic": {
        "question": "<b>Алиса гонится за Электроником. Что делать?</b>",
        "options": {
            "Побежать за ними": {"jump": "day1_electronic_run", "effects": {"us_points": 1}},
            "Ничего не делать": {"jump": "day1_electronic_stay", "effects": {"dv_points": 1}},
        },
    },
    "day1_cutlet": {
        "question": "<b>Ульяна стащила котлету. Что делать?</b>",
        "options": {
            "Попытаться отнять": {"jump": "day1_cutlet_take", "effects": {"us_points": 1}},
            "Ничего не делать": {"jump": "day1_cutlet_leave", "effects": {}},
        },
    },
    "day1_keys": {
        "question": "<b>На полу лежат ключи от столовой.</b>",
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

# Полный день первый: все каноничные события по порядку, текст —
# подробный пересказ своими словами, без дословных реплик игры.
DAY1_NODES = [
    _label("day1_start"),
    _scene("day1_wake_gif", _WAKE_GIF),
    _narr("<i>День первый.</i>"),
    _scene("int_bus", _ASSETS + "bg/int_bus.jpg"),
    _narr("Прихожу в себя в автобусе. Тот же маршрут, то же сиденье у окна — но за стеклом не снег и не серый город, а яркое лето: зелень, пыль, солнце."),
    _narr("Автобус другой. Вместо привычного городского — старый междугородний Икарус, пустой и гулкий. Пассажиров нет, водителя не видно."),
    _narr("Первая мысль — проспал остановку. Вторая — что-то куда хуже: телефон показывает полное отсутствие сети, а время будто остановилось."),
    _narr("Выхожу наружу и оглядываюсь. Дорога, поля, опоры линий электропередач и ни одного знакомого ориентира. Паника подступает волной: куда я вообще попал?"),
    _scene("ext_bus", _ASSETS + "bg/ext_bus.jpg"),
    _narr("Делаю короткую пробежку вдоль дороги, будто от этого что-то изменится. Не меняется ничего: лето, тишина и автобус, который уже не кажется обычным транспортом."),
    _narr("Строю теории одну глупее другой: сон, розыгрыш, съёмки фильма, параллельный мир. Ни одна не объясняет, почему на мне зимняя одежда, а вокруг — июль."),
    _scene("ext_camp_entrance_day", _ASSETS + "bg/ext_camp_entrance_day.jpg",
           [_spr("sl", 1, "pioneer", "smile", 0.5)]),
    _narr("Автобус высадил меня у ворот лагеря. Над входом — название «Совёнок», по бокам статуи пионеров. Место выглядит как картинка из чужого детства."),
    _narr("Из ворот выходит светловолосая девушка в пионерской форме: белая рубашка, галстук, две длинные косы. Она смотрит на меня без удивления, будто ждала."),
    _dlg("Девушка", "Привет. Ты только что приехал?"),
    {"type": "route", "id": "day1_gate"},
    _label("day1_gate_answer"),
    _dlg("Семён", "Да… кажется, только что. А где я вообще?"),
    _dlg("Девушка", "В лагере. Тебе сначала нужно отметиться у вожатой, Ольги Дмитриевны."),
    _jump("day1_gate_after"),
    _label("day1_gate_silent"),
    _narr("Я молчу, не зная, что сказать. Девушка не обижается и сама продолжает разговор."),
    _dlg("Девушка", "Ты, наверное, новенький. Иди к вожатой, Ольге Дмитриевне, она всё оформит."),
    _label("day1_gate_after"),
    _narr("Она объясняет дорогу и уходит по своим делам. Я остаюсь с мыслью, что здесь, похоже, устраивают историческую реконструкцию — слишком уж всё настоящее."),
    _scene("ext_clubs_day", _ASSETS + "bg/ext_clubs_day.jpg",
           [_spr("un", 1, "pioneer", "shy", 0.5)]),
    _narr("Иду внутрь лагеря. Возле здания кружков замечаю девушку с фиолетовыми волосами. Увидев меня, она заметно смущается и отводит взгляд."),
    _scene("d1_grasshopper", _ASSETS + "cg/d1_grasshopper.jpg"),
    _narr("Тут же подбегает маленькая рыжая девочка в красной футболке с надписью «СССР» — и суёт фиолетоволосой прямо под нос живого кузнечика."),
    _narr("Та вскрикивает и убегает. Рыжая довольна собой, подмигивает мне и тоже исчезает, будто ничего не произошло."),
    _scene("ext_houses_day", _ASSETS + "bg/ext_houses_day.jpg",
           [_spr("dv", 2, "pioneer2", "grin", 0.5)]),
    _narr("Иду дальше мимо жилых домиков. Лагерь живёт обычной жизнью: смех, разговоры, кто-то куда-то спешит. Только я здесь лишний."),
    _narr("Вдруг — хлопок по плечу. Оборачиваюсь: рыжеволосая девушка, форма повязана на свой лад, взгляд с вызовом. От удивления я просто открываю рот."),
    _dlg("Рыжая", "Эй, новенький. Рот закрой, муха залетит. Мы ещё увидимся."),
    _narr("Она уходит, не дожидаясь ответа. Кажется, здесь меня уже все знают — кроме меня самого."),
    _scene("ext_square_day", _ASSETS + "bg/ext_square_day.jpg"),
    _narr("Выхожу на площадь. В центре — памятник человеку в очках. На табличке фамилия: Генда. Такого деятеля я не помню, а ведь должен был бы."),
    _narr("Площадь, флагшток, домики по кругу. Всё как в советском пионерлагере из учебников — только я почему-то внутри этой картинки."),
    _scene("ext_boathouse_day", _ASSETS + "bg/ext_boathouse_day.jpg",
           [_spr("sl", 1, "swim", "smile", 0.5)]),
    _narr("Сворачиваю с площади направо и попадаю на пристань. У воды — та самая светловолосая девушка с ворот, теперь в купальнике."),
    _dlg("Девушка", "Ты свернул не туда. Домик вожатой в другой стороне."),
    _narr("Она переодевается в форму и решает проводить меня сама. По дороге представляется: Славяна, но просит называть просто Славей."),
    _dlg("Славя", "Я помощница вожатой, так что если что — обращайся. Лагерь у нас хороший, освоишься."),
    _scene("ext_path_day", _ASSETS + "bg/ext_path_day.jpg",
           [_spr("sl", 1, "pioneer", "serious", 0.35),
            _spr("us", 1, "sport", "grin", 0.68)]),
    _narr("Идём обратно через площадь и мимо домиков. Славя рассказывает о лагере спокойно и буднично, будто взрослый человек в зимней одежде — норма."),
    _narr("По дороге видим погоню: рыжая девушка гонится за девочкой в футболке «СССР». Славя останавливает младшую и строго отчитывает."),
    _dlg("Славя", "Ульяна, опять ты за своё? Ольга Дмитриевна узнает — мало не покажется."),
    _narr("Так я узнаю имя маленькой рыжей: Ульяна. Она ничуть не раскаивается и убегает дальше."),
    _scene("ext_house_of_mt_day", _ASSETS + "bg/ext_house_of_mt_day.jpg",
           [_spr("un", 2, "pioneer", "sad", 0.5)]),
    _narr("Домик вожатой окружён сиренью, у входа гамак. Изнутри слышно, как Ольга Дмитриевна отчитывает Ульяну за издевательства над Леной."),
    _narr("Имя я ослышиваюсь и на секунду принимаю Лену за Рену — героиню одного аниме. От этого становится ещё тревожнее."),
    _scene("d1_rena_sunset", _ASSETS + "cg/d1_rena_sunset.jpg"),
    _narr("На мгновение перед глазами — тёмный силуэт с чем-то в руке. Моргаю, и видение пропадает. Наверное, жара и нервы."),
    _narr("Из домика выходит Лена — та самая фиолетоволосая. Славя пытается её успокоить, но, заметив меня, Лена снова убегает."),
    _scene("int_house_of_mt_day", _ASSETS + "bg/int_house_of_mt_day.jpg",
           [_spr("mt", 1, "pioneer", "smile", 0.5)]),
    _narr("Заходим внутрь. Вожатая Ольга Дмитриевна встречает меня так, будто ждала опоздавшего пионера, а не человека из другого времени."),
    _dlg("Ольга Дмитриевна", "Заходи, Семён. Ты на неделю опоздал к заезду, но ничего, наверстаешь."),
    _dlg("Семён", "А когда будет следующий автобус? Мне нужно обратно."),
    _narr("Прямого ответа нет. Вожатая переводит разговор на оформление, будто вопрос об автобусе вообще не прозвучал."),
    _dlg("Семён", "Хотя бы скажите, где мы находимся. Родителям письмо написать."),
    _dlg("Ольга Дмитриевна", "С твоими родителями я полчаса назад по телефону разговаривала, в райцентре. Тебе туда нельзя, а письмо потом напишешь."),
    _narr("Родители, райцентр, телефон — всё звучит уверенно и совершенно не сходится с моей жизнью. Спорить бесполезно: мне выдают летнюю форму."),
    _narr("Зимнюю одежду и пальто оставляю в домике вожатой. Переодевшись, выхожу прогуляться по лагерю и подумать."),
    _scene("ext_houses_day_again", _ASSETS + "bg/ext_houses_day.jpg",
           [_spr("el", 1, "pioneer", "smile", 0.5)]),
    _narr("У домиков меня окликает пионер в очках. Представляется Электроником, фамилия — Сыроежкин, и сразу берётся показывать лагерь."),
    _dlg("Электроник", "Ты новенький? Пошли, всё покажу. Тут не заблудишься, если знать места."),
    _scene("ext_square_day_2", _ASSETS + "bg/ext_square_day.jpg",
           [_spr("el", 1, "pioneer", "normal", 0.35),
            _spr("un", 1, "pioneer", "shy", 0.68)]),
    _narr("На площади Электроник представляет меня Лене. Она читает книгу и при разговоре снова смущается, но хотя бы не убегает."),
    _scene("ext_dining_hall_near_day", _ASSETS + "bg/ext_dining_hall_near_day.jpg",
           [_spr("dv", 2, "pioneer2", "grin", 0.5)]),
    _narr("Дальше — столовая. Электроник показывает здание и заодно предупреждает о местной рыжей грозе."),
    _dlg("Электроник", "А это Алиса Двачевская. Только не вздумай называть её ДваЧе, она этого терпеть не может."),
    _narr("Разумеется, Алиса всё слышит. Та самая рыжая с хлопком по плечу. Она бросается за Электроником, и тот срывается с места."),
    {"type": "route", "id": "day1_electronic"},
    _label("day1_electronic_run"),
    _narr("Бегу следом, сам не понимая зачем. Погоня быстро уводит нас от столовой к спортивной площадке."),
    _jump("day1_playground"),
    _label("day1_electronic_stay"),
    _narr("Остаюсь на месте. Алиса на секунду задерживает на мне взгляд — кажется, она оценила, что я не стал вмешиваться."),
    _label("day1_playground"),
    _scene("ext_playground_day", _ASSETS + "bg/ext_playground_day.jpg",
           [_spr("us", 1, "sport", "laugh", 0.5)]),
    _narr("В любом случае дорога приводит на футбольное поле. Там Ульяна гоняет мяч и тут же предлагает мне сыграть."),
    _dlg("Ульяна", "Новенький, давай с нами! Нам как раз игрока не хватает."),
    _dlg("Семён", "Не могу, у меня формы подходящей нет."),
    _narr("Отказываюсь. Ульяна пожимает плечами и возвращается к игре, а я иду обратно к площади."),
    _scene("ext_square_sunset", _ASSETS + "bg/ext_square_sunset.jpg"),
    _narr("День клонится к вечеру. Сижу на площади и пытаюсь собрать в голове всё увиденное: лагерь, пионеры, Генда, райцентр. Картина не складывается."),
    _narr("Из динамика звучит сигнал к ужину. Ольга Дмитриевна ведёт меня в столовую и по дороге приказывает Алисе привести форму в порядок."),
    _scene("int_dining_hall_people_day", _ASSETS + "bg/int_dining_hall_people_day.jpg",
           [_spr("us", 1, "pioneer", "grin", 0.5)]),
    _narr("В столовой шумно и пахнет едой. Меня сажают за стол рядом с Ульяной — и это, как выясняется, было ошибкой."),
    _narr("Пока я отвлекаюсь, Ульяна незаметно стаскивает с моей тарелки котлету. Смотрит невинно, будто так и было."),
    {"type": "route", "id": "day1_cutlet"},
    _label("day1_cutlet_take"),
    _dlg("Семён", "Эй, это была моя котлета! Верни."),
    _narr("Ульяна смеётся и уворачивается. Отнять не получается, но она явно довольна, что я не остался равнодушным."),
    _jump("day1_skolop"),
    _label("day1_cutlet_leave"),
    _narr("Делаю вид, что ничего не заметил. Ульяна всё равно смотрит с хитрым ожиданием — сюрприз ещё впереди."),
    _label("day1_skolop"),
    _scene("d1_food_normal", _ASSETS + "cg/d1_food_normal.jpg"),
    _narr("Ульяна приносит мне добавку с котлетой и смотрит слишком внимательно для человека с чистой совестью."),
    _scene("d1_food_skolop", _ASSETS + "cg/d1_food_skolop.jpg"),
    _narr("Поднимаю котлету — а под котлетой лежит сколопендра. Ужин испорчен окончательно."),
    _dlg("Семён", "Ульяна!"),
    _scene("ext_path_sunset", _ASSETS + "bg/ext_path_sunset.jpg"),
    _narr("Бросаюсь за ней. Погоня идёт через весь лагерь: площадь, домики, тропинки. Ульяна быстрее и знает все ходы."),
    _scene("ext_road_sunset", _ASSETS + "bg/ext_road_sunset.jpg"),
    _narr("Теряю её и сам теряюсь. Лес, дорога, сумерки — и ни одного указателя. В лагерь возвращаюсь уже к вечеру, голодный и злой."),
    _scene("bus_stop", _ASSETS + "bg/bus_stop.jpg"),
    _narr("Выхожу к автобусной остановке. Автобуса нет и, похоже, не будет. Сижу и смотрю на пустую дорогу до самой темноты."),
    _scene("ext_no_bus_sunset", _ASSETS + "bg/ext_no_bus_sunset.jpg"),
    _narr("Мысли крутятся по кругу: автобус 410, зима, лето, лагерь из снов. Ответов нет, а ночь уже близко."),
    _scene("ext_square_night", _ASSETS + "bg/ext_square_night.jpg",
           [_spr("sl", 1, "pioneer", "smile", 0.5)]),
    _narr("Ночью на площади меня находит Славя. Она знает про испорченный ужин и предлагает поесть вместе: как помощница вожатой, у неё есть ключи от столовой."),
    _dlg("Славя", "Пошли, я тебя накормлю. Не спать же голодным в первый день."),
    _scene("ext_dining_hall_away_night", _ASSETS + "bg/ext_dining_hall_away_night.jpg",
           [_spr("dv", 2, "pioneer2", "grin", 0.5)]),
    _narr("У запертой столовой встречаем Алису: она пытается вскрыть дверь, чтобы стащить булок с кефиром."),
    _dlg("Семён", "Сюда Славя идёт, с ключами."),
    _narr("Алиса мгновенно исчезает в темноте. Славе о попытке взлома я ничего не рассказываю."),
    _scene("int_dining_hall_night", _ASSETS + "bg/int_dining_hall_night.jpg"),
    _narr("Славя открывает столовую, и мы ужинаем булками с кефиром в пустом зале. После всего дня это кажется почти домашним."),
    _scene("d1_sl_dinner", _ASSETS + "cg/d1_sl_dinner.jpg"),
    _dlg("Славя", "Ну как тебе первый день в лагере?"),
    _dlg("Семён", "Странно. Но, наверное, удовлетворительно. Люди тут… нормальные."),
    _narr("Ловлю себя на мысли, что обитатели лагеря и правда обычные люди, а не часть какого-то заговора. От этого и легче, и страшнее."),
    _dlg("Славя", "Как-нибудь сходим вместе на пляж. А теперь пора по домикам, поздно уже."),
    _scene("d1_sl_dinner_0", _ASSETS + "cg/d1_sl_dinner_0.jpg"),
    _narr("Собираемся уходить. На полу замечаю оставленные ключи от столовой. Славя уже у двери и ничего не заметила."),
    {"type": "route", "id": "day1_keys"},
    _label("day1_keys_take"),
    _narr("Поднимаю ключи и прячу в карман. Зачем — сам не знаю. Может, пригодятся. А может, это плохая идея."),
    _jump("day1_after_keys"),
    _label("day1_keys_leave"),
    _narr("Не трогаю ключи. Чужие вещи и чужие проблемы мне сегодня уже хватило."),
    _label("day1_after_keys"),
    _scene("ext_square_night_2", _ASSETS + "bg/ext_square_night.jpg",
           [_spr("un", 1, "pioneer", "normal", 0.5)]),
    _narr("Посидев немного на ночной площади, собираюсь идти в домик вожатой. И тут замечаю Лену с книгой — роман «Унесённые ветром»."),
    {"type": "route", "id": "day1_book"},
    _label("day1_book_praise"),
    _dlg("Семён", "Хорошая книга. Классика."),
    _narr("Лена смущается, отвечает что-то короткое, и разговор всё равно не клеится. Но она хотя бы улыбнулась."),
    _jump("day1_sleep"),
    _label("day1_book_silent"),
    _narr("Прохожу мимо, ничего не сказав. Лена остаётся со своей книгой, а я — со своими вопросами."),
    _label("day1_sleep"),
    _scene("ext_house_of_mt_night", _ASSETS + "bg/ext_house_of_mt_night.jpg"),
    _narr("Возвращаюсь в домик вожатой поздно. Ольга Дмитриевна отмечает мой поздний визит и сообщает новость: жить я буду здесь, с ней."),
    _scene("int_house_of_mt_night", _ASSETS + "bg/int_house_of_mt_night.jpg",
           [_spr("mt", 2, "pioneer", "angry", 0.5)]),
    _dlg("Семён", "Жить с тобой? А ты сама не против?"),
    _narr("Зря я сказал «ты». Вожатая устраивает скандал: пионеры должны уважать старших и обращаться на «вы»."),
    _narr("Мы с ней почти одного возраста, но здесь я — пионер, а она — вожатая. Принимаю условия и ложусь спать."),
    _scene("int_bus_night", _ASSETS + "bg/int_bus_night.jpg"),
    _narr("Во сне снова автобус 410. Потом — Ульяна в столовой, Славя на пристани, Лена на площади и Алиса на тропинке между домиками."),
    _scene("ext_square_night_dream", _ASSETS + "bg/ext_square_night.jpg",
           [_spr("un", 1, "pioneer", "normal", 0.5)]),
    _narr("Лица и места первого дня кружатся, будто лагерь уже успел стать частью моей жизни. Или я — частью его."),
    _narr("<i>Так заканчивается первый день. Завтра начнётся второй.</i>"),
    _scene("day1_end_gif", _WAKE_GIF),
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
}


class EverlastingSummer(ModuleBase):
    name = "EverlastingSummer"
    version = "1.3.0"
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
            [{"text": "Дисклеймер", "callback": self._cb_disclaimer}],
        ]

    def start_kb(self):
        # Точно как в оригинале SunnexGB, включая маленькую «➤».
        return [
            [{"text": "➤", "callback": self._cb_next_step}],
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
        sprites = scene.get("sprites")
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
                if isinstance(next_node, dict) and next_node.get("type") == "scene":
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

    async def _cb_new_game(self, call):
        if not await self.load_data():
            await self._answer_call(
                call, "Не удалось загрузить сценарий", alert=True)
            return
        state = self.state_get()
        state.update({"chapter": "prologue", "idx": 0, "part": 0,
                      "pending": None, "scene": {}, "vars": {},
                      "mode": "play"})
        await self.state_set(state)
        await self.go(call, state)

    async def _cb_next_step(self, call):
        if not await self.load_data():
            await self._answer_call(
                call, "Не удалось загрузить сценарий", alert=True)
            return
        state = self.state_get()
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
