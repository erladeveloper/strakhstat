"""Справочник синонимов страховых компаний (PRD 10.6, риск «переименования рвут динамику»).

НБРК в разные годы и в разных формах пишет одну компанию по-разному:
кавычки «» и "", латинская C вместо кириллической С, «-» и «–»,
«КСЖ» и «Компания по страхованию жизни». Такие варианты склеиваются
автоматически по нормализованному ключу. Переименования (Jusan Garant →
Alatau City Garant) задаются вручную в company_aliases.json.

Исходное написание сохраняется в records.company_raw — для прослеживаемости.
"""
import json
import os
import re

from config import BASE_DIR, MARKET_COMPANY

ALIASES_PATH = os.environ.get("STRAKHSTAT_ALIASES", os.path.join(BASE_DIR, "company_aliases.json"))

# латинские буквы, похожие на кириллические, — к кириллице (только для ключа)
_HOMOGLYPHS = str.maketrans({
    "a": "а", "c": "с", "e": "е", "o": "о", "p": "р", "x": "х", "y": "у",
    "k": "к", "m": "м", "t": "т", "b": "в", "h": "н", "i": "і", "ё": "е",
})
_EXPANSIONS = [
    (re.compile(r"компани[яи]\s+по\s+страхованию\s+жизни"), "ксж"),
    (re.compile(r"\bкомпания\s+по\s+страхованию\s+жизни\b"), "ксж"),
]


def company_key(name):
    """Ключ сравнения: без регистра, кавычек, пробелов, тире и с единым алфавитом."""
    s = (name or "").lower()
    for rx, repl in _EXPANSIONS:
        s = rx.sub(repl, s)
    s = s.translate(_HOMOGLYPHS)
    return re.sub(r"[\W_]+", "", s)


def load_aliases(path=ALIASES_PATH):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("groups", [])


def build_mapping(names, aliases=None):
    """names: {исходное написание: (последняя дата, число записей)} → {написание: каноническое}.

    Каноническое — canonical из справочника, иначе самое свежее написание
    (при равенстве дат — самое частое).
    """
    aliases = load_aliases() if aliases is None else aliases
    parent = {}

    def find(k):
        parent.setdefault(k, k)
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for n in names:
        find(company_key(n))
    forced = {}
    for g in aliases:
        keys = [company_key(n) for n in g.get("names", [])]
        if g.get("canonical"):
            keys.append(company_key(g["canonical"]))
        for k in keys[1:]:
            union(keys[0], k)
        if g.get("canonical"):
            forced[keys[0]] = g["canonical"]

    groups = {}
    for n in names:
        groups.setdefault(find(company_key(n)), []).append(n)
    forced_by_root = {find(k): v for k, v in forced.items()}

    mapping = {}
    for root, members in groups.items():
        if root in forced_by_root:
            target = forced_by_root[root]
            # если такое написание встречается в данных — берём его точно как в данных
            same = [m for m in members if company_key(m) == company_key(target)]
            canonical = max(same, key=lambda m: names[m]) if same else target
        else:
            canonical = max(members, key=lambda m: names[m])
        for m in members:
            mapping[m] = canonical
    return mapping


def normalize_companies(conn):
    """Приводит records.company к каноническим названиям. Возвращает число склеенных написаний."""
    rows = conn.execute(
        "SELECT company_raw n, MAX(date) d, COUNT(*) c FROM records "
        "WHERE is_total_row = 0 AND company_raw IS NOT NULL AND company_raw != ? GROUP BY company_raw",
        (MARKET_COMPANY,),
    ).fetchall()
    names = {r["n"]: (r["d"], r["c"]) for r in rows}
    mapping = build_mapping(names)
    # сначала возвращаем исходные написания (справочник мог измениться), затем склеиваем
    conn.execute("UPDATE records SET company = company_raw WHERE company_raw IS NOT NULL AND company != company_raw")
    merged = 0
    for raw, canonical in mapping.items():
        if raw != canonical:
            conn.execute("UPDATE records SET company = ? WHERE company_raw = ?", (canonical, raw))
            merged += 1
    return merged


def mapping_report(conn):
    """Для вкладки «Источники»: какие написания в какое название склеены."""
    rows = conn.execute(
        "SELECT company, company_raw, MIN(date) d1, MAX(date) d2, COUNT(*) n FROM records "
        "WHERE is_total_row = 0 AND company_raw IS NOT NULL AND company != ? "
        "GROUP BY company, company_raw ORDER BY company, d1", (MARKET_COMPANY,)).fetchall()
    groups = {}
    for r in rows:
        groups.setdefault(r["company"], []).append(
            {"raw": r["company_raw"], "from": r["d1"], "to": r["d2"], "records": r["n"]})
    notes = {}
    for g in load_aliases():
        for n in g.get("names", []) + [g.get("canonical") or ""]:
            notes[company_key(n)] = g.get("note")
    return [{"company": c, "variants": v, "note": notes.get(company_key(c))}
            for c, v in groups.items() if len(v) > 1]
