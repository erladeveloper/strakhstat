"""Разбор Excel-файлов НБРК в «длинные» записи (одна строка = одно значение).

Правила разбора — PRD, раздел 10:
1. Шапка ищется по ячейке «№» / «Наименование…», конец шапки — по строке
   нумерации «1 | 2 | 3…».
2. Значения объединённых ячеек шапки распространяются на весь диапазон;
   «в том числе:» и повторы отбрасываются.
3. Данные — строки после нумерации до сноски «*»; пустые ячейки и прочерки
   не сохраняются.
4. Обзор рынка: иерархия по кодам (4 → 4.1 → 4.1.1), родительские строки
   помечаются is_aux.

Разбор идёт по тексту шапки, а не по номерам столбцов, поэтому переживает
добавление новых классов страхования и сдвиги столбцов.
"""
import io
import math
import re
from collections import Counter
from datetime import date, datetime

from config import (MARKET_COMPANY, SECTIONS, SEGMENT_ALL, SEGMENT_GENERAL,
                    SEGMENT_LIFE)

MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6,
    "июля": 7, "августа": 8, "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}

AUX_RE = re.compile(r"(итого|всего|справочно|в том числе)", re.I)
INCL_RE = re.compile(r"[,\s]*в\s+том\s+числе\s*:?\s*$", re.I)
TOTAL_COL_RE = re.compile(r"^(итого|всего|справочно)", re.I)
TOTAL_ROW_RE = re.compile(r"^\s*(итого|всего)", re.I)
SKIP_HEADER_RE = re.compile(r"^(в\s+том\s+числе|в\s*т\.\s*ч\.?|из\s+них)\s*:?\s*$", re.I)
STOP_ROW_RE = re.compile(r"^(\*|примечани|источник:)", re.I)
EMPTY_MARKS = {"", "-", "–", "—", "x", "х", "X", "Х", "...", "…"}


class UnsupportedFormat(Exception):
    pass


class SheetSkip(Exception):
    pass


class Sheet:
    def __init__(self, name, rows, merged):
        self.name = name
        width = max((len(r) for r in rows), default=0)
        self.rows = [list(r) + [None] * (width - len(r)) for r in rows]
        self.width = width
        self.merged = merged  # [(r1, c1, r2, c2)] включительно, с 0


# ---------------------------------------------------------------- утилиты

def norm_text(v):
    if v is None:
        return ""
    if isinstance(v, (datetime, date)):
        return v.strftime("%d.%m.%Y")
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\s+", " ", str(v).replace("\xa0", " ")).strip()


def parse_date_any(v):
    """Возвращает дату в формате ГГГГ-ММ-ДД или None."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).lower()
    m = re.search(r"(?<!\d)(\d{1,2})[.\-/](\d{1,2})[.\-/](\d{4}|\d{2})(?!\d)", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            pass
    m = re.search(r"(\d{1,2})\s+(%s)\s+(\d{4})" % "|".join(MONTHS), s)
    if m:
        try:
            return date(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1))).isoformat()
        except ValueError:
            pass
    return None


def to_number(v):
    """(число, текст). Пустые ячейки и прочерки -> (None, None)."""
    if v is None or isinstance(v, bool):
        return None, None
    if isinstance(v, (int, float)):
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            return None, None
        return float(v), None
    if isinstance(v, (datetime, date)):
        return None, norm_text(v)
    s = norm_text(v)
    if s in EMPTY_MARKS:
        return None, None
    t = s.replace(" ", "").replace(",", ".")
    neg = False
    if t.startswith("(") and t.endswith(")"):
        neg, t = True, t[1:-1]
    t = t.replace("−", "-").replace("–", "-")
    try:
        n = float(t)
        return (-n if neg else n), None
    except ValueError:
        return None, s


def segment_from_text(text):
    low = (text or "").lower()
    if re.search(r"общ\w*\s+страхован", low):
        return SEGMENT_GENERAL
    if re.search(r"страхован\w*\s+жизни", low):
        return SEGMENT_LIFE
    return SEGMENT_ALL


def normalize_code(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = norm_text(v).rstrip(".").strip()
    return s if re.fullmatch(r"\d+(\.\d+)*", s) else ""


# ---------------------------------------------------------------- чтение книги

def load_sheets(content):
    """Читает .xlsx (openpyxl) или .xls (xlrd, если установлен)."""
    if content[:2] == b"PK":
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
        sheets = []
        for ws in wb.worksheets:
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            while rows and all(c is None or norm_text(c) == "" for c in rows[-1]):
                rows.pop()
            merged = [(m.min_row - 1, m.min_col - 1, m.max_row - 1, m.max_col - 1)
                      for m in ws.merged_cells.ranges]
            sheets.append(Sheet(ws.title, rows, merged))
        return sheets
    if content[:4] == b"\xd0\xcf\x11\xe0":
        try:
            import xlrd
        except ImportError:
            raise UnsupportedFormat("формат .xls: установите пакет xlrd")
        book = xlrd.open_workbook(file_contents=content, formatting_info=True)
        sheets = []
        for sh in book.sheets():
            rows = []
            for r in range(sh.nrows):
                row = []
                for c in range(sh.ncols):
                    cell = sh.cell(r, c)
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        try:
                            row.append(xlrd.xldate.xldate_as_datetime(cell.value, book.datemode))
                        except Exception:
                            row.append(cell.value)
                    elif cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                        row.append(None)
                    else:
                        row.append(cell.value)
                rows.append(row)
            merged = [(rlo, clo, rhi - 1, chi - 1) for rlo, rhi, clo, chi in sh.merged_cells]
            sheets.append(Sheet(sh.name, rows, merged))
        return sheets
    raise UnsupportedFormat("файл не является книгой Excel")


# ---------------------------------------------------------------- шапка

def find_header_start(rows):
    for r, row in enumerate(rows[:60]):
        for cell in row:
            t = norm_text(cell).lower()
            if t.startswith("№") or t in ("n", "n п/п") or "наименование" in t:
                return r
    return None


def _as_int(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return int(v) if float(v).is_integer() else None
    s = norm_text(v)
    return int(s) if re.fullmatch(r"\d{1,3}", s) else None


def is_numbering_row(row):
    vals = [v for v in row if norm_text(v) != ""]
    ints = [i for i in (_as_int(v) for v in vals) if i is not None]
    other = len(vals) - len(ints)
    return len(ints) >= 3 and other <= 2 and {1, 2, 3} <= set(ints)


def find_numbering_row(rows, hs):
    for r in range(hs + 1, min(hs + 15, len(rows))):
        if is_numbering_row(rows[r]):
            return r
    return None


def first_data_row(rows, hs, name_col):
    """Запасной вариант, если строки нумерации нет."""
    for r in range(hs + 1, len(rows)):
        row = rows[r]
        name = norm_text(row[name_col]) if name_col < len(row) else ""
        nums = [c for c in row[name_col + 1:] if to_number(c)[0] is not None]
        if name and nums and not parse_date_any(name):
            return r
    return None


def header_grid(sheet, h0, h1):
    grid = [list(sheet.rows[r]) for r in range(h0, h1 + 1)]
    for r1, c1, r2, c2 in sheet.merged:
        if r2 < h0 or r1 > h1:
            continue
        v = sheet.rows[r1][c1] if r1 < len(sheet.rows) and c1 < sheet.width else None
        for r in range(max(r1, h0), min(r2, h1) + 1):
            for c in range(c1, min(c2, sheet.width - 1) + 1):
                grid[r - h0][c] = v
    return grid


def column_paths(grid, width):
    paths = []
    for c in range(width):
        parts = []
        for row in grid:
            t = norm_text(row[c]) if c < len(row) else ""
            if not t or SKIP_HEADER_RE.match(t):
                continue
            if parts and parts[-1] == t:
                continue
            parts.append(t)
        paths.append(parts)
    return paths


def find_columns(grid, width):
    num_col = name_col = None
    for c in range(width):
        for row in grid:
            t = norm_text(row[c]).lower()
            if name_col is None and "наименование" in t:
                name_col = c
            if num_col is None and (t.startswith("№") or t in ("n", "n п/п", "код")):
                num_col = c
    if name_col is None:
        name_col = (num_col + 1) if num_col is not None else (1 if width > 1 else 0)
    return num_col, name_col


def sheet_date(sheet):
    d = parse_date_any(sheet.name)
    if d:
        return d
    for row in sheet.rows[:15]:
        for cell in row:
            t = norm_text(cell).lower()
            if "состоянию" in t or t.startswith("на "):
                d = parse_date_any(t)
                if d:
                    return d
    return None


def sheet_top_text(sheet, upto):
    return " ".join(norm_text(c) for row in sheet.rows[:upto] for c in row if norm_text(c))


def split_path(path, unique_leaf):
    levels, leaf = path[:-1], path[-1]
    indicator = leaf
    if not unique_leaf and levels:
        indicator = "%s — %s" % (levels[-1], leaf)
    if len(levels) > 3:
        levels = levels[:2] + [" / ".join(levels[2:])]
    levels = levels + [None] * (3 - len(levels))
    return levels[0], levels[1], levels[2], indicator


# ---------------------------------------------------------------- листы «компании × показатели»

def parse_rows_sheet(dataset, sheet, file_segment, source):
    d = sheet_date(sheet)
    if not d:
        raise SheetSkip("не найдена отчётная дата")
    hs = find_header_start(sheet.rows)
    if hs is None:
        raise SheetSkip("не найдена шапка таблицы («№» / «Наименование»)")
    nr = find_numbering_row(sheet.rows, hs)
    pre_grid = header_grid(sheet, hs, min(hs + 8, len(sheet.rows) - 1))
    num_col, name_col = find_columns(pre_grid, sheet.width)
    if nr is not None:
        h_end, data_start = nr - 1, nr + 1
        numbering = sheet.rows[nr]
    else:
        data_start = first_data_row(sheet.rows, hs, name_col)
        if data_start is None:
            raise SheetSkip("не найдены строки данных")
        h_end, numbering = data_start - 1, [None] * sheet.width

    grid = header_grid(sheet, hs, h_end)
    paths = column_paths(grid, sheet.width)
    segment = file_segment
    if segment == SEGMENT_ALL:
        segment = segment_from_text(sheet_top_text(sheet, hs))

    cols = [c for c in range(name_col + 1, sheet.width) if paths[c] and c != num_col]
    leaf_counts = Counter(paths[c][-1] for c in cols)
    col_info = {}
    for c in cols:
        l1, l2, l3, ind = split_path(paths[c], leaf_counts[paths[c][-1]] == 1)
        n = _as_int(numbering[c]) if c < len(numbering) else None
        is_aux = 1 if AUX_RE.search(paths[c][-1]) else 0
        col_info[c] = [l1, l2, l3, ind, str(n) if n is not None else str(c + 1), n if n is not None else c + 1, is_aux]

    # «класс X, в том числе:» — сам класс входит в «Всего», а следующий за ним
    # столбец («выезжающие за рубеж») — его часть: помечаем её is_aux,
    # иначе сумма классов разойдётся с «Всего» (проверено на файлах НБРК).
    for i, c in enumerate(cols):
        if INCL_RE.search(paths[c][-1]):
            info = col_info[c]
            info[3] = INCL_RE.sub("", info[3]).strip() or info[3]
            info[6] = 1 if TOTAL_COL_RE.match(info[3]) else 0
            if i + 1 < len(cols) and paths[cols[i + 1]][:-1] == paths[c][:-1]:
                col_info[cols[i + 1]][6] = 1

    records = []
    for r in range(data_start, len(sheet.rows)):
        row = sheet.rows[r]
        first = next((norm_text(v) for v in row if norm_text(v)), "")
        if not first:
            continue
        if STOP_ROW_RE.match(first):
            break
        company = norm_text(row[name_col])
        if not company or re.fullmatch(r"[\d.\s]+", company):
            continue
        is_total = 1 if (TOTAL_ROW_RE.match(company) or "итого по" in company.lower()) else 0
        for c, (l1, l2, l3, ind, code, order, is_aux) in col_info.items():
            num, text = to_number(row[c])
            if num is None and not text:
                continue
            records.append({
                "dataset": dataset, "segment": segment, "date": d, "company": company,
                "is_total_row": is_total, "l1": l1, "l2": l2, "l3": l3, "indicator": ind,
                "code": code, "col_order": order, "is_aux": is_aux,
                "value": num, "value_text": text, "source": source,
            })
    if not records:
        raise SheetSkip("в листе нет значений")
    return records


# ---------------------------------------------------------------- обзор рынка

def column_segment(parts):
    low = " ".join(parts).lower()
    if "жизн" in low:
        return SEGMENT_LIFE
    if "общ" in low:
        return SEGMENT_GENERAL
    return SEGMENT_ALL


def parse_market_sheet(dataset, sheet, source):
    hs = find_header_start(sheet.rows)
    if hs is None:
        raise SheetSkip("не найдена шапка таблицы")
    pre_grid = header_grid(sheet, hs, min(hs + 8, len(sheet.rows) - 1))
    num_col, name_col = find_columns(pre_grid, sheet.width)
    code_col = num_col if num_col is not None else (0 if name_col > 0 else None)
    nr = find_numbering_row(sheet.rows, hs)
    if nr is not None:
        h_end, data_start = nr - 1, nr + 1
    else:
        data_start = first_data_row(sheet.rows, hs, name_col)
        if data_start is None:
            raise SheetSkip("не найдены строки данных")
        h_end = data_start - 1
    paths = column_paths(header_grid(sheet, hs, h_end), sheet.width)
    fallback_date = sheet_date(sheet)

    columns = []  # (c, date, segment)
    seen = set()
    for c in range(name_col + 1, sheet.width):
        parts = paths[c]
        if not parts:
            continue
        d = next((parse_date_any(p) for p in parts if parse_date_any(p)), None) or fallback_date
        if not d:
            continue
        rest = [p for p in parts if not parse_date_any(p)]
        seg = column_segment(rest)
        if (d, seg) in seen:      # производные столбцы (изменение, %) пропускаем
            continue
        seen.add((d, seg))
        columns.append((c, d, seg))
    if not columns:
        raise SheetSkip("в шапке не найдены даты")

    rows = []
    for r in range(data_start, len(sheet.rows)):
        row = sheet.rows[r]
        first = next((norm_text(v) for v in row if norm_text(v)), "")
        if not first:
            continue
        if STOP_ROW_RE.match(first):
            break
        name = norm_text(row[name_col])
        if not name:
            continue
        code = normalize_code(row[code_col]) if code_col is not None else ""
        rows.append((r, code, name))

    names_by_code = {code: name for _, code, name in rows if code}
    codes = set(names_by_code)
    name_counts = Counter(name for _, _, name in rows)

    records = []
    for order, (r, code, name) in enumerate(rows, start=1):
        parts = code.split(".") if code else []
        l1 = names_by_code.get(parts[0]) if parts else None
        l2 = names_by_code.get(".".join(parts[:2])) if len(parts) >= 2 else None
        has_children = bool(code) and any(k.startswith(code + ".") for k in codes)
        is_aux = 1 if (has_children or AUX_RE.match(name)) else 0
        indicator = name if name_counts[name] == 1 or not code else "%s [%s]" % (name, code)
        for c, d, seg in columns:
            num, text = to_number(sheet.rows[r][c])
            if num is None and not text:
                continue
            records.append({
                "dataset": dataset, "segment": seg, "date": d, "company": MARKET_COMPANY,
                "is_total_row": 0, "l1": l1, "l2": l2, "l3": None, "indicator": indicator,
                "code": code or str(order), "col_order": order, "is_aux": is_aux,
                "value": num, "value_text": text, "source": source,
            })
    if not records:
        raise SheetSkip("в листе нет значений")
    return records


# ---------------------------------------------------------------- книга целиком

def parse_workbook(dataset, content, title, source):
    """Разбирает книгу. Возвращает (записи, предупреждения, число_листов_с_данными).

    Ошибка в одном листе не останавливает разбор остальных (FR-4).
    """
    sheets = load_sheets(content)
    kind = SECTIONS[dataset]["kind"]
    file_segment = segment_from_text(title)
    records, warnings, ok = [], [], 0
    for sheet in sheets:
        if not sheet.rows:
            continue
        try:
            if kind == "market":
                recs = parse_market_sheet(dataset, sheet, source)
            else:
                recs = parse_rows_sheet(dataset, sheet, file_segment, source)
            records.extend(recs)
            ok += 1
        except SheetSkip as e:
            warnings.append("лист «%s»: %s" % (sheet.name, e))
        except Exception as e:  # noqa: BLE001 — любой сбой листа логируем и идём дальше
            warnings.append("лист «%s»: ошибка разбора: %s" % (sheet.name, e))
    return records, warnings, ok
