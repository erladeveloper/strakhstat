"""Настройки СтрахСтат РК.

Адреса разделов НБРК вынесены сюда, чтобы при изменении сайта
правка была в одном месте (см. PRD, раздел 13 «Риски»).
"""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("STRAKHSTAT_DB", os.path.join(BASE_DIR, "data", "strakhstat.db"))

NBRK_BASE = "https://nationalbank.kz"
NBRK_SOURCE_PAGE = NBRK_BASE + "/ru/news/finansovye-pokazateli-str-sektor"

# Ключ раздела -> название и адрес страницы раздела на сайте НБРК
SECTIONS = {
    "companies": {
        "title": "Сведения по страховым организациям",
        "short": "Компании",
        "url": NBRK_BASE + "/ru/news/svedeniya-po-strahovym-perestrahovochnym-organizaciyam",
        "kind": "rows",          # строки = компании, столбцы = показатели
        "periodicity": "ежеквартально",
    },
    "premiums": {
        "title": "Поступление страховых премий по отраслям и классам",
        "short": "Премии",
        "url": NBRK_BASE + "/ru/news/postuplenie-strahovyh-premiy",
        "kind": "rows",
        "periodicity": "ежемесячно",
    },
    "payouts": {
        "title": "Страховые выплаты по отраслям и классам",
        "short": "Выплаты",
        "url": NBRK_BASE + "/ru/news/strahovye-vyplaty-po-otraslyam",
        "kind": "rows",
        "periodicity": "ежемесячно",
    },
    "market": {
        "title": "Основные финансовые показатели страхового рынка",
        "short": "Обзор рынка",
        "url": NBRK_BASE + "/ru/news/osnovnye-finansovye-pokazateli-strahovogo-rynka",
        "kind": "market",        # строки = показатели с кодами, столбцы = даты × сегмент
        "periodicity": "ежеквартально",
    },
    "prudential": {
        "title": "Выполнение пруденциальных нормативов",
        "short": "Нормативы",
        "url": NBRK_BASE + "/ru/news/svedeniya-o-vypolnenii-strahovymi-perestrahovochnymi",
        "kind": "rows",
        "periodicity": "ежемесячно",
    },
}

SEGMENT_ALL = "Все СО"
SEGMENT_GENERAL = "Общее страхование"
SEGMENT_LIFE = "Страхование жизни"
SEGMENTS = [SEGMENT_ALL, SEGMENT_GENERAL, SEGMENT_LIFE]

MARKET_COMPANY = "Рынок в целом"

# Сетевые настройки загрузчика
HTTP_TIMEOUT = int(os.environ.get("STRAKHSTAT_TIMEOUT", "60"))
HTTP_RETRIES = 3
HTTP_RETRY_PAUSE = 3  # секунды
HTTP_PAUSE_BETWEEN_FILES = float(os.environ.get("STRAKHSTAT_PAUSE", "0.5"))
VERIFY_SSL = os.environ.get("STRAKHSTAT_VERIFY_SSL", "1") != "0"
USER_AGENT = "Mozilla/5.0 (compatible; StrakhStat/1.0; +analytics)"

FIRST_YEAR = 2015
DEFAULT_YEARS = 3
