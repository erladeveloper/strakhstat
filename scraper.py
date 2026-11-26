"""Загрузчик статистики с сайта НБРК.

Схема: страница раздела → ссылки на годы → файлы /file/download/<id> →
разбор (parser.py) → SQLite (db.py). Работает в фоновом потоке, прогресс
доступен через get_status() (FR-1…FR-4).

Запуск из консоли без веб-сервера:
    python scraper.py            # 3 последних года
    python scraper.py --years 5
    python scraper.py --years all
"""
import argparse
import copy
import re
import threading
import time
import traceback
from datetime import date
from urllib.parse import unquote, urljoin

import db
from config import (DEFAULT_YEARS, FIRST_YEAR, HTTP_PAUSE_BETWEEN_FILES,
                    HTTP_RETRIES, HTTP_RETRY_PAUSE, HTTP_TIMEOUT, SECTIONS,
                    USER_AGENT, VERIFY_SSL)
from companies import normalize_companies
from nbrk_parser import UnsupportedFormat, parse_workbook, segment_from_text

_lock = threading.Lock()
_state = {
    "running": False,
    "phase": "idle",          # idle / discover / download / done / error
    "started_at": None,
    "finished_at": None,
    "years": None,
    "total": 0,
    "done": 0,
    "current": "",
    "files_ok": 0,
    "files_err": 0,
    "records": 0,
    "errors": [],             # [{"file": ..., "error": ...}]
    "message": "",
}


def get_status():
    with _lock:
        return copy.deepcopy(_state)


def _update(**kw):
    with _lock:
        _state.update(kw)


def _add_error(file, error):
    with _lock:
        _state["errors"].append({"file": file, "error": str(error)[:500]})


# ---------------------------------------------------------------- HTTP

def _session():
    import requests
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "ru"})
    s.verify = VERIFY_SSL
    return s


def _get(session, url):
    """GET с повтором 3 раза и паузой (PRD, раздел 12 «Надёжность»)."""
    import requests
    last = None
    for attempt in range(HTTP_RETRIES):
        try:
            r = session.get(url, timeout=HTTP_TIMEOUT)
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            last = e
            if attempt < HTTP_RETRIES - 1:
                time.sleep(HTTP_RETRY_PAUSE)
    raise last


def _filename(resp):
    cd = resp.headers.get("Content-Disposition", "")
    m = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)", cd)
    if m:
        return unquote(m.group(1)).strip('"')
    m = re.search(r'filename\s*=\s*"?([^";]+)"?', cd)
    if m:
        name = m.group(1)
        try:
            name = name.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
        return unquote(name)
    return ""


# ---------------------------------------------------------------- поиск файлов

NEXT_PUB_RE = re.compile(r"Дата\s+следующей\s+публикации\s*:?\s*(\d{2}\.\d{2}\.\d{4})", re.I)


def _soup(html):
    from bs4 import BeautifulSoup
    return BeautifulSoup(html, "html.parser")


def _collect_files(soup, base_url):
    files, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/file/download/" not in href:
            continue
        url = urljoin(base_url, href)
        if url in seen:
            continue
        seen.add(url)
        title = a.get_text(" ", strip=True) or a.get("title", "")
        if len(title) < 15 and a.parent is not None:  # «Скачать», «xlsx» и т.п.
            title = a.parent.get_text(" ", strip=True) or title
        files.append({"url": url, "title": re.sub(r"\s+", " ", title)})
    return files


def _year_from_text(text):
    years = re.findall(r"(?<!\d)(20\d{2})(?!\d)", text or "")
    return int(years[-1]) if years else None


def discover(session, key, years_wanted):
    """Возвращает (список файлов раздела, дата следующей публикации)."""
    section = SECTIONS[key]
    page = _get(session, section["url"])
    soup = _soup(page.text)
    m = NEXT_PUB_RE.search(soup.get_text(" "))
    next_pub = m.group(1) if m else None

    year_links = {}
    for a in soup.find_all("a", href=True):
        t = a.get_text(" ", strip=True)
        ym = re.fullmatch(r"(20\d{2})(\s*(год|г\.?))?", t)
        if ym:
            year_links[int(ym.group(1))] = urljoin(section["url"], a["href"])

    files = []
    if year_links:
        chosen = _choose_years(sorted(year_links), years_wanted)
        for y in chosen:
            try:
                ysoup = _soup(_get(session, year_links[y]).text)
            except Exception as e:  # noqa: BLE001
                _add_error("%s, %s год" % (section["short"], y), "страница года недоступна: %s" % e)
                continue
            for f in _collect_files(ysoup, year_links[y]):
                f["year"] = y
                files.append(f)
            time.sleep(HTTP_PAUSE_BETWEEN_FILES)
    else:
        # годовых рубрик нет — берём файлы прямо со страницы раздела
        page_files = _collect_files(soup, section["url"])
        for f in page_files:
            f["year"] = _year_from_text(f["title"]) or date.today().year
        all_years = sorted({f["year"] for f in page_files})
        chosen = set(_choose_years(all_years, years_wanted))
        files = [f for f in page_files if f["year"] in chosen]

    for f in files:
        f["dataset"] = key
    return files, next_pub


def _choose_years(available, years_wanted):
    if not available:
        return []
    if years_wanted == "all":
        return [y for y in available if y >= FIRST_YEAR]
    n = int(years_wanted)
    latest = max(available)
    return [y for y in available if y > latest - n]


# ---------------------------------------------------------------- загрузка

def _process_file(session, conn, f):
    file_id = db.upsert_file(conn, f["dataset"], f["year"], f["title"], f["url"],
                             segment_from_text(f["title"]))
    conn.commit()
    resp = _get(session, f["url"])
    content = resp.content
    fname = _filename(resp)
    if content[:15].lstrip().lower().startswith((b"<!doctype", b"<html")):
        raise UnsupportedFormat("вместо файла получена HTML-страница")
    title = " ".join(x for x in (f["title"], fname) if x)
    source = fname or f["title"]
    records, warnings, sheets = parse_workbook(f["dataset"], content, title, source)
    n = db.replace_records(conn, records, file_id)
    status = "ok" if n else "error"
    err = "; ".join(warnings[:5]) if warnings else None
    if not n:
        err = err or "нет записей"
    conn.execute("UPDATE files SET segment=?, title=? WHERE id=?",
                 (segment_from_text(title), f["title"] or fname, file_id))
    db.finish_file(conn, file_id, status, n, sheets, err)
    conn.commit()
    return n, err if not n else None


def run_refresh(years_wanted=DEFAULT_YEARS):
    _update(running=True, phase="discover", started_at=db.now_iso(), finished_at=None,
            years=years_wanted, total=0, done=0, current="Поиск файлов на сайте НБРК…",
            files_ok=0, files_err=0, records=0, errors=[], message="")
    db.init_db()
    conn = db.connect()
    try:
        session = _session()
        all_files = []
        for i, key in enumerate(SECTIONS, start=1):
            _update(current="[%d/%d] Поиск файлов: %s" % (i, len(SECTIONS), SECTIONS[key]["title"]))
            try:
                files, next_pub = discover(session, key, years_wanted)
                all_files.extend(files)
                if next_pub:
                    db.set_meta(conn, "next_pub:" + key, next_pub)
                    conn.commit()
                if not files:
                    _add_error(SECTIONS[key]["title"], "на странице раздела не найдены файлы")
            except Exception as e:  # noqa: BLE001
                _add_error(SECTIONS[key]["title"], "страница раздела недоступна: %s" % e)

        # от старых лет к новым: более новый файл перезапишет совпадающие даты
        all_files.sort(key=lambda f: (f["year"] or 0, f["dataset"]))
        _update(phase="download", total=len(all_files))
        demo_removed = False
        for i, f in enumerate(all_files, start=1):
            label = f["title"] or f["url"]
            _update(done=i - 1, current="[%d/%d] %s" % (i, len(all_files), label))
            try:
                n, err = _process_file(session, conn, f)
                if n:
                    if not demo_removed and db.get_meta(conn, "demo") == "1":
                        # реальные данные получены — убираем демонстрационные
                        db.remove_demo(conn)
                        conn.commit()
                        demo_removed = True
                    with _lock:
                        _state["files_ok"] += 1
                        _state["records"] += n
                else:
                    with _lock:
                        _state["files_err"] += 1
                    _add_error(label, err)
            except Exception as e:  # noqa: BLE001 — FR-4: ошибка файла не останавливает загрузку
                conn.rollback()
                with _lock:
                    _state["files_err"] += 1
                _add_error(label, e)
                row = conn.execute("SELECT id FROM files WHERE url=?", (f["url"],)).fetchone()
                if row:
                    db.finish_file(conn, row["id"], "error", 0, 0, str(e)[:500])
                    conn.commit()
            time.sleep(HTTP_PAUSE_BETWEEN_FILES)

        _update(current="Справочник компаний: склейка написаний…")
        merged = normalize_companies(conn)
        conn.commit()
        st = get_status()
        if st["files_ok"]:
            db.set_meta(conn, "last_update", db.now_iso())
        msg = "Загружено файлов: %d, записей: %d, ошибок: %d, склеено написаний компаний: %d" % (
            st["files_ok"], st["records"], st["files_err"] + (0 if all_files else 1), merged)
        if not all_files:
            msg = "Не удалось получить список файлов НБРК. Показаны ранее загруженные данные."
        db.set_meta(conn, "last_refresh_result", msg)
        conn.commit()
        _update(phase="done" if st["files_ok"] else "error", done=len(all_files), current="", message=msg)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        _add_error("загрузка", e)
        _update(phase="error", message="Обновление прервано: %s" % e)
    finally:
        conn.close()
        _update(running=False, finished_at=db.now_iso())


def start_refresh(years_wanted=DEFAULT_YEARS):
    """Запускает загрузку в фоне. False — если загрузка уже идёт (FR-2)."""
    with _lock:
        if _state["running"]:
            return False
        _state["running"] = True
    threading.Thread(target=run_refresh, args=(years_wanted,), daemon=True).start()
    return True


def import_upload(dataset, filename, content):
    """Ручная загрузка .xlsx через интерфейс (резерв на случай блокировки НБРК)."""
    db.init_db()
    conn = db.connect()
    try:
        url = "upload://%s/%s" % (dataset, filename)
        year = _year_from_text(filename)
        file_id = db.upsert_file(conn, dataset, year, filename, url, segment_from_text(filename))
        records, warnings, sheets = parse_workbook(dataset, content, filename, filename)
        if records and db.get_meta(conn, "demo") == "1":
            db.remove_demo(conn)
        n = db.replace_records(conn, records, file_id)
        db.finish_file(conn, file_id, "ok" if n else "error", n, sheets,
                       "; ".join(warnings[:5]) or (None if n else "нет записей"))
        if n:
            db.set_meta(conn, "last_update", db.now_iso())
            normalize_companies(conn)
        conn.commit()
        return {"records": n, "sheets": sheets, "warnings": warnings}
    finally:
        conn.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Загрузка статистики страхового сектора с сайта НБРК")
    ap.add_argument("--years", default=str(DEFAULT_YEARS), help="3, 5 или all")
    args = ap.parse_args()
    yw = args.years if args.years == "all" else int(args.years)
    t0 = time.time()
    th = threading.Thread(target=run_refresh, args=(yw,))
    th.start()
    last = ""
    while th.is_alive():
        st = get_status()
        if st["current"] != last:
            print(st["current"], flush=True)
            last = st["current"]
        time.sleep(0.5)
    st = get_status()
    print(st["message"])
    for e in st["errors"]:
        print("  ! %s: %s" % (e["file"], e["error"]))
    print("Время: %.0f с" % (time.time() - t0))
