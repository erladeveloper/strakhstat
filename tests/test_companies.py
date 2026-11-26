"""Тесты справочника синонимов компаний."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from companies import build_mapping, company_key  # noqa: E402


def test_spelling_variants_share_key():
    # реальные варианты из файлов НБРК
    variants = [
        'АО "КСЖ "Европейская Страховая Компания"',
        'АО КСЖ "Европейская Страховая Компания"',
        'АО"КСЖ "Европейская Страховая Компания"',
        'АО "КСЖ"Европейская Страховая Компания"',
        'АО Компания по Страхованию Жизни "Европейская Страховая Компания"',
    ]
    assert len({company_key(v) for v in variants}) == 1
    assert company_key('АО "КСЖ "Коммеск - Өмiр"') == company_key('АО «КСЖ «Коммеск – Өмiр»')
    assert company_key('АО "CК "Jusan Garant"') == company_key('АО "СК "Jusan Garant"')  # латинская C
    assert company_key('АО "СК "Basel"') == company_key('АО СК "Basel"')


def test_different_companies_not_merged():
    assert company_key('АО "СК "Евразия"') != company_key('АО "КСЖ "Евразия"')
    assert company_key('АО "СК "Freedom Finance Insurance"') != company_key('АО "КСЖ "Freedom Life"')


def test_mapping_picks_latest_spelling_and_aliases():
    names = {
        'АО "СК "Basel"': ("2024-01-01", 10),
        'АО СК "Basel"': ("2026-10-01", 500),
        'АО "CК "Jusan Garant"': ("2025-07-01", 300),
        'АО "CК "Alatau City Garant"': ("2026-10-01", 200),
        'АО "СК "Евразия"': ("2026-10-01", 900),
    }
    aliases = [{"canonical": 'АО "СК "Alatau City Garant"',
                "names": ['АО "СК "Jusan Garant"', 'АО "СК "Alatau City Garant"']}]
    m = build_mapping(names, aliases)
    assert m['АО "СК "Basel"'] == 'АО СК "Basel"'                       # самое свежее написание
    assert m['АО "CК "Jusan Garant"'] == 'АО "CК "Alatau City Garant"'   # переименование, написание как в данных
    assert m['АО "СК "Евразия"'] == 'АО "СК "Евразия"'
