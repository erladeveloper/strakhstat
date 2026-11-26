"""СтрахСтат РК — веб-сервер (Flask) и JSON API.

    python app.py            → http://127.0.0.1:5000

Агрегация и сводные считаются на сервере — в браузер уходят только нужные
строки. Сортировка и группировка — только по белому списку полей,
произвольный SQL API не принимает (PRD, раздел 12).
"""
import csv
import io
import os
from contextlib import contextmanager

from flask import Flask, Response, abort, jsonify, request, send_from_directory

import companies
import db
import scraper
from config import (DEFAULT_YEARS, MARKET_COMPANY, NBRK_SOURCE_PAGE, SECTIONS,
                    SEGMENTS)

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.json.ensure_ascii = False

GROUP_FIELDS = {"company", "date", "segment", "l1", "l2", "l3", "indicator", "code"}
SORT_FIELDS = GROUP_FIELDS | {"value", "col_order", "source", "company_raw"}
RECORD_COLUMNS = ("dataset", "segment", "date", "company", "company_raw", "is_total_row", "l1", "l2", "l3",
                  "indicator", "code", "col_order", "is_aux", "value", "value_text", "source")


def get_conn():
    conn = db.connect()
    conn.create_function("ulower", 1, lambda s: s.lower() if isinstance(s, str) else s)
    return conn


@contextmanager
def conn_ctx():
    conn = get_conn()
    try:
        yield conn
    finally:
        conn.close()


def bad_request(msg):
    resp = jsonify({"error": msg})
    resp.status_code = 400
    abort(resp)


# ---------------------------------------------------------------- фильтры

def build_where(args, ignore=()):
    """Общие фильтры для всех GET-запросов (PRD, раздел 11)."""
    dataset = args.get("dataset")
    if dataset not in SECTIONS:
        bad_request("неизвестный раздел: %s" % dataset)
    where, params = ["dataset = ?"], [dataset]

    def eq(field):
        v = args.get(field)
        if v and field not in ignore:
            where.append("%s = ?" % field)
            params.append(v)

    for f in ("segment", "date", "l1", "l2", "l3"):
        eq(f)
    if args.get("date_from") and "date_from" not in ignore:
        where.append("date >= ?")
        params.append(args["date_from"])
    if args.get("date_to") and "date_to" not in ignore:
        where.append("date <= ?")
        params.append(args["date_to"])
    for field in ("company", "indicator"):
        values = [v for v in args.getlist(field) if v]
        if values and field not in ignore:
            where.append("%s IN (%s)" % (field, ",".join("?" * len(values))))
            params.extend(values)
    q = (args.get("q") or "").strip().lower()
    if q and "q" not in ignore:
        where.append("(ulower(company) LIKE ? OR ulower(coalesce(company_raw,'')) LIKE ? OR ulower(indicator) LIKE ? OR ulower(coalesce(l1,'')) LIKE ?"
                     " OR ulower(coalesce(l2,'')) LIKE ?)")
        params.extend(["%" + q + "%"] * 5)
    if args.get("totals") != "1" and "totals" not in ignore:
        where.append("is_total_row = 0")
    if args.get("aux") == "0" and "aux" not in ignore:
        where.append("is_aux = 0")
    return " AND ".join(where), params


def field_arg(args, name, default=None, allowed=GROUP_FIELDS):
    v = args.get(name, default)
    if v is None or v == "":
        return None
    if v not in allowed:
        bad_request("недопустимое поле %s: %s" % (name, v))
    return v


# ---------------------------------------------------------------- страницы

@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


# ---------------------------------------------------------------- API

@app.get("/api/meta")
def api_meta():
    with conn_ctx() as conn:
        meta = db.all_meta(conn)
        datasets = {}
        for key, s in SECTIONS.items():
            datasets[key] = {
                "key": key, "title": s["title"], "short": s["short"], "url": s["url"],
                "kind": s["kind"], "periodicity": s["periodicity"],
                "next_pub": meta.get("next_pub:" + key),
                "dates": [], "segments": [], "companies": [], "records": 0,
            }
        for r in conn.execute("SELECT dataset, date, count(*) n FROM records GROUP BY dataset, date ORDER BY date"):
            if r["dataset"] in datasets:
                d = datasets[r["dataset"]]
                d["dates"].append(r["date"])
                d["records"] += r["n"]
        for r in conn.execute("SELECT DISTINCT dataset, segment FROM records"):
            if r["dataset"] in datasets:
                datasets[r["dataset"]]["segments"].append(r["segment"])
        for r in conn.execute("SELECT DISTINCT dataset, company FROM records WHERE is_total_row = 0 "
                              "ORDER BY company"):
            if r["dataset"] in datasets and r["company"] != MARKET_COMPANY:
                datasets[r["dataset"]]["companies"].append(r["company"])
        all_companies = sorted({c for d in datasets.values() for c in d["companies"]})
        for d in datasets.values():
            d["segments"] = [s for s in SEGMENTS if s in d["segments"]]
            d["last_date"] = d["dates"][-1] if d["dates"] else None
        dates = [d["last_date"] for d in datasets.values() if d["last_date"]]
        next_pubs = [d["next_pub"] for d in datasets.values() if d["next_pub"]]
    return jsonify({
        "datasets": datasets,
        "all_companies": all_companies,
        "segments": SEGMENTS,
        "last_update": meta.get("last_update"),
        "last_refresh_result": meta.get("last_refresh_result"),
        "last_date": max(dates) if dates else None,
        "next_pub": min(next_pubs, key=lambda s: s[6:] + s[3:5] + s[:2]) if next_pubs else None,
        "demo": meta.get("demo") == "1",
        "source_page": NBRK_SOURCE_PAGE,
        "default_years": DEFAULT_YEARS,
    })


@app.get("/api/options")
def api_options():
    """Значения каскадных фильтров: уровни и показатели (FR-7)."""
    args = request.args
    with conn_ctx() as conn:
        base_where, base_params = build_where(args, ignore=("l1", "l2", "l3", "indicator", "company", "q",
                                                            "date", "totals", "aux"))

        def levels(field, extra_where="", extra_params=()):
            sql = ("SELECT %s v, MIN(col_order) o FROM records WHERE %s AND %s IS NOT NULL %s "
                   "GROUP BY %s ORDER BY o, v" % (field, base_where, field, extra_where, field))
            return [r["v"] for r in conn.execute(sql, list(base_params) + list(extra_params))]

        l1 = args.get("l1")

        res = {"l1": levels("l1")}
        res["l2"] = levels("l2", "AND l1 = ?", [l1]) if l1 else levels("l2")
        extra, extra_p = "", []
        for f in ("l1", "l2", "l3"):
            if args.get(f):
                extra += " AND %s = ?" % f
                extra_p.append(args[f])
        sql = ("SELECT indicator, MIN(col_order) o, MIN(code) code, MAX(is_aux) aux, MIN(l1) l1, MIN(l2) l2, "
               "SUM(value IS NOT NULL) n_num, SUM(value_text IS NOT NULL) n_text "
               "FROM records WHERE %s %s GROUP BY indicator ORDER BY o, indicator" % (base_where, extra))
        res["indicators"] = [
            {"name": r["indicator"], "code": r["code"], "is_aux": r["aux"], "l1": r["l1"], "l2": r["l2"],
             "numeric": r["n_num"] > 0, "text": r["n_text"] > 0 and r["n_num"] == 0}
            for r in conn.execute(sql, base_params + extra_p)
        ]
    return jsonify(res)


@app.get("/api/records")
def api_records():
    args = request.args
    sort = field_arg(args, "sort", "date", SORT_FIELDS)
    order = "ASC" if args.get("order", "desc").lower() == "asc" else "DESC"
    page = max(1, int(args.get("page", 1)))
    size = min(1000, max(1, int(args.get("page_size", 50))))
    where, params = build_where(args)
    with conn_ctx() as conn:
        total = conn.execute("SELECT count(*) FROM records WHERE " + where, params).fetchone()[0]
        rows = conn.execute(
            "SELECT %s FROM records WHERE %s ORDER BY %s %s, company, col_order LIMIT ? OFFSET ?"
            % (",".join(RECORD_COLUMNS), where, sort, order),
            params + [size, (page - 1) * size],
        ).fetchall()
    return jsonify({"total": total, "page": page, "page_size": size, "rows": [dict(r) for r in rows]})


@app.get("/api/aggregate")
def api_aggregate():
    """Суммы для графиков. by — первое измерение, series — второе (необязательно)."""
    args = request.args
    by = field_arg(args, "by", "company")
    series = field_arg(args, "series")
    limit = min(5000, int(args.get("limit", 1000)))
    where, params = build_where(args)
    sel = "%s AS key" % by + (", %s AS series" % series if series else ", NULL AS series")
    grp = by + (", " + series if series else "")
    order = "SUM(value) DESC" if args.get("order") == "value" else "MIN(col_order), key"
    if by == "date":
        order = "key"
    sql = ("SELECT %s, SUM(value) AS value, COUNT(value) AS n, MAX(value_text) AS text, MIN(col_order) o "
           "FROM records WHERE %s AND %s IS NOT NULL GROUP BY %s ORDER BY %s LIMIT ?" % (sel, where, by, grp, order))
    with conn_ctx() as conn:
        rows = conn.execute(sql, params + [limit]).fetchall()
    return jsonify({"rows": [{"key": r["key"], "series": r["series"], "value": r["value"],
                              "n": r["n"], "text": r["text"]} for r in rows]})


@app.get("/api/pivot")
def api_pivot():
    """Сводная таблица rows × cols (FR-18)."""
    args = request.args
    rows_f = field_arg(args, "rows", "company")
    cols_f = field_arg(args, "cols", "indicator")
    if rows_f == cols_f:
        bad_request("rows и cols должны различаться")
    where, params = build_where(args)
    with conn_ctx() as conn:
        data = conn.execute(
            "SELECT %s rk, %s ck, SUM(value) v, MAX(value_text) t FROM records WHERE %s GROUP BY rk, ck"
            % (rows_f, cols_f, where), params).fetchall()

        def dim(field):
            extra = ""
            if field == "indicator":
                extra = ", MIN(code) code, MAX(is_aux) aux, MIN(l1) l1, MIN(l2) l2, MIN(l3) l3"
            elif field == "company":
                extra = ", MAX(is_total_row) total"
            order = {"indicator": "MIN(col_order), k", "date": "k", "code": "MIN(col_order)"}.get(field, "k")
            if field == "segment":
                order = "CASE k WHEN 'Все СО' THEN 0 WHEN 'Общее страхование' THEN 1 ELSE 2 END"
            sql = "SELECT %s k%s FROM records WHERE %s GROUP BY k ORDER BY %s" % (field, extra, where, order)
            return [dict(r) for r in conn.execute(sql, params)]

        rows = dim(rows_f)
        cols = dim(cols_f)
    ri = {r["k"]: i for i, r in enumerate(rows)}
    ci = {c["k"]: i for i, c in enumerate(cols)}
    cells = [[ri[r["rk"]], ci[r["ck"]], r["v"], r["t"]] for r in data if r["rk"] in ri and r["ck"] in ci]
    return jsonify({"rows": rows, "cols": cols, "cells": cells, "row_field": rows_f, "col_field": cols_f})


@app.get("/api/export.csv")
def api_export():
    """CSV текущей выборки: UTF-8 с BOM, разделитель «;» (FR-22)."""
    args = request.args
    where, params = build_where(args)
    headers = ["Раздел", "Сегмент", "Дата", "Компания", "Название в файле НБРК", "Итоговая строка", "Уровень 1", "Уровень 2",
               "Уровень 3", "Показатель", "Код", "Значение (тыс. ₸)", "Значение (текст)", "Источник"]
    fields = ["dataset", "segment", "date", "company", "company_raw", "is_total_row", "l1", "l2", "l3", "indicator",
              "code", "value", "value_text", "source"]

    def fmt(v):
        if isinstance(v, float):
            s = ("%.6f" % v).rstrip("0").rstrip(".")
            return s.replace(".", ",")
        return "" if v is None else v

    def generate():
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";", quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
        buf.write("﻿")
        w.writerow(headers)
        yield buf.getvalue()
        conn = get_conn()
        try:
            cur = conn.execute("SELECT %s FROM records WHERE %s ORDER BY date, segment, company, col_order"
                               % (",".join(fields), where), params)
            while True:
                chunk = cur.fetchmany(5000)
                if not chunk:
                    break
                buf.seek(0)
                buf.truncate()
                for r in chunk:
                    row = [fmt(r[f]) for f in fields]
                    row[0] = SECTIONS[row[0]]["short"]
                    row[2] = "%s.%s.%s" % (r["date"][8:10], r["date"][5:7], r["date"][:4])
                    row[5] = "да" if r["is_total_row"] else ""
                    w.writerow(row)
                yield buf.getvalue()
        finally:
            conn.close()

    name = "strakhstat_%s.csv" % args.get("dataset")
    return Response(generate(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=%s" % name})


@app.post("/api/refresh")
def api_refresh():
    body = request.get_json(silent=True) or {}
    years = body.get("years", request.args.get("years", DEFAULT_YEARS))
    if str(years) != "all":
        try:
            years = int(years)
        except (TypeError, ValueError):
            bad_request("years: 3, 5 или all")
        if not 1 <= years <= 15:
            bad_request("years: от 1 до 15 или all")
    if not scraper.start_refresh(years):
        return jsonify({"error": "Загрузка уже выполняется", "status": scraper.get_status()}), 409
    return jsonify({"started": True, "status": scraper.get_status()}), 202


@app.get("/api/status")
def api_status():
    return jsonify(scraper.get_status())


@app.get("/api/files")
def api_files():
    with conn_ctx() as conn:
        rows = conn.execute("SELECT * FROM files ORDER BY dataset, year DESC, title").fetchall()
    return jsonify({"files": [dict(r) for r in rows]})


@app.get("/api/check")
def api_check():
    """Сверка: сумма по компаниям = строка «Итого по СО» (критерий приёмки MVP)."""
    dataset = request.args.get("dataset")
    if dataset not in ("companies", "premiums", "payouts"):
        bad_request("сверка доступна для разделов companies, premiums, payouts")
    sql = """
    WITH s AS (SELECT segment, date, indicator, SUM(value) v FROM records
               WHERE dataset = ? AND is_total_row = 0 AND value IS NOT NULL GROUP BY 1, 2, 3),
         t AS (SELECT segment, date, indicator, MAX(value) v FROM records
               WHERE dataset = ? AND is_total_row = 1 AND value IS NOT NULL GROUP BY 1, 2, 3)
    SELECT t.segment, t.date, t.indicator, t.v total, s.v summed, ABS(t.v - s.v) diff
    FROM t JOIN s ON s.segment = t.segment AND s.date = t.date AND s.indicator = t.indicator
    """
    # премии и выплаты: сумма классов компании = её столбец «Всего»
    sql_classes = """
    WITH t AS (SELECT segment, date, company, MAX(value) v FROM records
               WHERE dataset = ? AND l1 IS NULL AND is_aux = 1 AND indicator LIKE 'Всего%%'
                 AND value IS NOT NULL GROUP BY 1, 2, 3),
         s AS (SELECT segment, date, company, SUM(value) v FROM records
               WHERE dataset = ? AND is_aux = 0 AND value IS NOT NULL GROUP BY 1, 2, 3)
    SELECT t.segment, t.date, t.company AS indicator, t.v total, COALESCE(s.v, 0) summed,
           ABS(t.v - COALESCE(s.v, 0)) diff
    FROM t LEFT JOIN s ON s.segment = t.segment AND s.date = t.date AND s.company = t.company
    """.replace("%%", "%")

    def summarize(rows):
        bad = [r for r in rows if r["diff"] > max(2.0, abs(r["total"]) * 0.0005)]
        bad.sort(key=lambda r: -r["diff"])
        return {"checked": len(rows), "mismatches": len(bad), "examples": bad[:50]}

    with conn_ctx() as conn:
        res = summarize([dict(r) for r in conn.execute(sql, (dataset, dataset))])
        if dataset in ("premiums", "payouts"):
            res["classes"] = summarize([dict(r) for r in conn.execute(sql_classes, (dataset, dataset))])
    return jsonify(res)


@app.post("/api/upload")
def api_upload():
    """Ручная загрузка файла НБРК (резерв, если сайт недоступен с сервера)."""
    dataset = request.form.get("dataset")
    f = request.files.get("file")
    if dataset not in SECTIONS or not f:
        bad_request("нужны поля dataset и file")
    try:
        res = scraper.import_upload(dataset, f.filename or "upload.xlsx", f.read())
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": str(e)}), 422
    return jsonify(res)


@app.post("/api/demo")
def api_demo():
    import seed_demo
    n = seed_demo.seed()
    return jsonify({"records": n})


@app.get("/api/companies")
def api_companies():
    """Справочник синонимов: какие написания НБРК склеены в одну компанию."""
    with conn_ctx() as conn:
        return jsonify({"groups": companies.mapping_report(conn)})


def startup():
    db.init_db()
    with db.session() as conn:
        companies.normalize_companies(conn)  # применяет company_aliases.json при каждом запуске


startup()

if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    print("СтрахСтат РК: http://%s:%d" % (host, port))
    app.run(host=host, port=port, debug=os.environ.get("FLASK_DEBUG") == "1", threaded=True)
