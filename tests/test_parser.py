"""Тесты разбора на синтетических книгах того же формата, что у НБРК.

    python -m pytest -q
"""
import io
import os
import sys

import openpyxl
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nbrk_parser import parse_date_any, parse_workbook, segment_from_text, to_number  # noqa: E402


def _bytes(wb):
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def premiums_book():
    """Премии: многоуровневая шапка с объединёнными ячейками, нумерация, сноска."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "01.10.26"
    ws["A1"] = "Поступление страховых премий по отраслям и классам страхования"
    ws["A2"] = "по состоянию на 01.10.2026 года"
    ws["A4"], ws["B4"], ws["C4"] = "№", "Наименование страховой организации", "Всего"
    ws["D4"] = "Общее страхование"
    ws["D5"] = "Обязательное страхование"
    ws["D6"], ws["E6"], ws["F6"] = "ГПО владельцев транспортных средств", "Страхование работника", "Итого"
    ws["G5"] = "Добровольное имущественное страхование"
    ws["G6"] = "Страхование имущества"
    ws.merge_cells("A4:A6")
    ws.merge_cells("B4:B6")
    ws.merge_cells("C4:C6")
    ws.merge_cells("D4:G4")
    ws.merge_cells("D5:F5")
    for i, c in enumerate("ABCDEFG", start=1):
        ws[f"{c}7"] = i
    rows = [
        (1, 'АО "СК "Альфа"', 300, 100, 50, 150, 150),
        (2, 'АО "СК "Бета"', 200, 80, "-", 80, 120),
        (None, "Итого по СО", 500, 180, 50, 230, 270),
    ]
    for r, row in enumerate(rows, start=8):
        for c, v in enumerate(row, start=1):
            ws.cell(r, c, v)
    ws["A12"] = "* суммы в тыс. тенге"
    ws["B13"] = "не должно попасть в данные"
    ws["C13"] = 999
    return _bytes(wb)


def test_premiums_parsed():
    records, warnings, sheets = parse_workbook("premiums", premiums_book(), "Премии по общему страхованию", "test.xlsx")
    assert sheets == 1, warnings
    assert all(r["date"] == "2026-10-01" for r in records)
    assert all(r["segment"] == "Общее страхование" for r in records)
    companies = {r["company"] for r in records}
    assert companies == {'АО "СК "Альфа"', 'АО "СК "Бета"', "Итого по СО"}

    alfa = {r["indicator"]: r for r in records if r["company"] == 'АО "СК "Альфа"'}
    gpo = alfa["ГПО владельцев транспортных средств"]
    assert gpo["l1"] == "Общее страхование"
    assert gpo["l2"] == "Обязательное страхование"
    assert gpo["value"] == 100
    assert gpo["code"] == "4"
    assert alfa["Всего"]["is_aux"] == 1
    assert alfa["Итого"]["is_aux"] == 1
    assert alfa["Страхование имущества"]["l2"] == "Добровольное имущественное страхование"

    # прочерк не сохраняется
    beta = {r["indicator"] for r in records if r["company"] == 'АО "СК "Бета"'}
    assert "Страхование работника" not in beta
    # строки после сноски «*» не попадают
    assert not any(r["value"] == 999 for r in records)
    # итоговая строка помечена
    assert all(r["is_total_row"] == 1 for r in records if r["company"] == "Итого по СО")


def test_sum_matches_total_row():
    records, _, _ = parse_workbook("premiums", premiums_book(), "", "t.xlsx")
    for ind in {r["indicator"] for r in records}:
        s = sum(r["value"] for r in records if r["indicator"] == ind and not r["is_total_row"])
        t = [r["value"] for r in records if r["indicator"] == ind and r["is_total_row"]]
        assert t and s == t[0], ind


def test_classes_sum_to_total_column():
    records, _, _ = parse_workbook("premiums", premiums_book(), "", "t.xlsx")
    alfa = [r for r in records if r["company"] == 'АО "СК "Альфа"']
    classes = sum(r["value"] for r in alfa if not r["is_aux"])
    total = next(r["value"] for r in alfa if r["indicator"] == "Всего")
    assert classes == total


def market_book():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Лист1"
    ws["A1"] = "Основные финансовые показатели страхового рынка"
    ws["A3"], ws["B3"] = "№", "Наименование показателя"
    ws["C3"], ws["F3"] = "01.07.2026", "01.10.2026"
    ws.merge_cells("C3:E3")
    ws.merge_cells("F3:H3")
    for col, txt in zip("CDEFGH", ["всего", "по страхованию жизни", "по общему страхованию"] * 2):
        ws[f"{col}4"] = txt
    ws.merge_cells("A3:A4")
    ws.merge_cells("B3:B4")
    data = [
        ("1", "Активы", 4500, 3000, 1500, 4758.8, 3200, 1558.8),
        ("4", "Страховые премии", 1100, 700, 400, 1795.8, 1154.5, 641.3),
        ("4.1", "по обязательному страхованию", 200, 50, 150, 303.8, 80, 223.8),
        ("4.1.1", "ГПО ВТС", 100, None, 100, 150, None, 150),
    ]
    for r, row in enumerate(data, start=5):
        for c, v in enumerate(row, start=1):
            ws.cell(r, c, v)
    ws["A10"] = "* примечание"
    return _bytes(wb)


def test_market_parsed():
    records, warnings, sheets = parse_workbook("market", market_book(), "Основные показатели", "m.xlsx")
    assert sheets == 1, warnings
    v = {(r["code"], r["date"], r["segment"]): r for r in records}
    assert v[("1", "2026-10-01", "Все СО")]["value"] == 4758.8
    assert v[("4", "2026-10-01", "Страхование жизни")]["value"] == 1154.5
    assert v[("4", "2026-07-01", "Общее страхование")]["value"] == 400
    assert v[("4", "2026-10-01", "Все СО")]["is_aux"] == 1          # есть дочерние 4.1
    assert v[("4.1", "2026-10-01", "Все СО")]["is_aux"] == 1
    child = v[("4.1.1", "2026-10-01", "Все СО")]
    assert child["is_aux"] == 0
    assert child["l1"] == "Страховые премии"
    assert child["l2"] == "по обязательному страхованию"
    assert ("4.1.1", "2026-10-01", "Страхование жизни") not in v   # пустая ячейка не сохраняется


def test_helpers():
    assert parse_date_any("01.01.26") == "2026-01-01"
    assert parse_date_any("по состоянию на 1 октября 2026 года") == "2026-10-01"
    assert segment_from_text("Сведения по общему страхованию") == "Общее страхование"
    assert segment_from_text("Сведения по страхованию жизни") == "Страхование жизни"
    assert segment_from_text("Сведения по страховым организациям") == "Все СО"
    assert to_number("1 234,5") == (1234.5, None)
    assert to_number("(10)") == (-10.0, None)
    assert to_number("—") == (None, None)
    assert to_number("выполнен") == (None, "выполнен")


def test_including_column_counts_parent_not_child():
    """«болезни, в том числе:» — класс; следующий столбец — его часть (как у НБРК)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "01.10.26"
    ws["A1"], ws["B1"] = "№", "Наименование"
    ws["C1"] = "Общее страхование"
    ws.merge_cells("C1:E1")
    ws["C2"], ws["D2"], ws["E2"] = "страхование на случай болезни, в том числе:", "выезжающие за рубеж", "имущества"
    ws["F1"] = "Всего"
    for i, c in enumerate("ABCDEF", start=1):
        ws[f"{c}3"] = i
    for c, v in zip("ABCDEF", [1, "АО СК", 100, 30, 50, 150]):
        ws[f"{c}4"] = v
    records, _, _ = parse_workbook("premiums", _bytes(wb), "", "t.xlsx")
    by = {r["indicator"]: r for r in records}
    assert by["страхование на случай болезни"]["is_aux"] == 0
    assert by["выезжающие за рубеж"]["is_aux"] == 1
    assert sum(r["value"] for r in records if not r["is_aux"]) == by["Всего"]["value"]


def test_bad_sheet_does_not_stop_others():
    wb = openpyxl.load_workbook(io.BytesIO(premiums_book()))
    junk = wb.create_sheet("Справка")
    junk["A1"] = "просто текст"
    records, warnings, sheets = parse_workbook("premiums", _bytes(wb), "", "t.xlsx")
    assert sheets == 1 and records
    assert any("Справка" in w for w in warnings)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
