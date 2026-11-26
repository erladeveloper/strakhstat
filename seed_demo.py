"""Демонстрационные данные — чтобы интерфейс можно было посмотреть без доступа к НБРК.

Компании вымышленные, цифры сгенерированы и лишь по масштабу похожи на рынок
(PRD, приложение А). При первой успешной загрузке с НБРК демо-данные удаляются.

    python seed_demo.py
"""
import random
from datetime import date

import db
from config import (MARKET_COMPANY, SEGMENT_ALL, SEGMENT_GENERAL, SEGMENT_LIFE)

SRC = "DEMO (сгенерированные данные)"

LIFE_COMPANIES = ["АО «КЖ Альфа Лайф»", "АО «КЖ Бета Жизнь»", "АО «КЖ Гамма Лайф»",
                  "АО «КЖ Дельта»", "АО «КЖ Сигма Life»", "АО «КЖ Омега Жизнь»"]
GENERAL_COMPANIES = ["АО «СК Степь»", "АО «СК Алатау»", "АО «СК Байтерек Иншуранс»",
                     "АО «СК Каспий Полис»", "АО «СК Номад Гарант»", "АО «СК Тенгри»",
                     "АО «СК Евразия Демо»", "АО «СК Иртыш»", "АО «СК Сарыарка»",
                     "АО «СК Хан-Тенгри»", "АО «СК Ак Жол»", "АО «СК Есиль»",
                     "АО «СК Орда»", "АО «СК Жетысу Демо»"]

# (отрасль, вид, класс, доля в премиях отрасли)
CLASSES = [
    ("Страхование жизни", "Добровольное личное страхование", "Страхование жизни", 0.45),
    ("Страхование жизни", "Добровольное личное страхование", "Аннуитетное страхование", 0.40),
    ("Страхование жизни", "Обязательное страхование", "Аннуитетное страхование работника", 0.15),
    ("Общее страхование", "Обязательное страхование", "ГПО владельцев транспортных средств", 0.30),
    ("Общее страхование", "Обязательное страхование", "Страхование работника от несчастных случаев", 0.12),
    ("Общее страхование", "Обязательное страхование", "ГПО перевозчика перед пассажирами", 0.02),
    ("Общее страхование", "Обязательное страхование", "Экологическое страхование", 0.02),
    ("Общее страхование", "Добровольное личное страхование", "Страхование от несчастных случаев", 0.06),
    ("Общее страхование", "Добровольное личное страхование", "Страхование на случай болезни", 0.10),
    ("Общее страхование", "Добровольное имущественное страхование", "Страхование автомобильного транспорта", 0.10),
    ("Общее страхование", "Добровольное имущественное страхование", "Страхование имущества", 0.18),
    ("Общее страхование", "Добровольное имущественное страхование", "Страхование грузов", 0.03),
    ("Общее страхование", "Добровольное имущественное страхование", "Страхование гражданско-правовой ответственности", 0.04),
    ("Общее страхование", "Добровольное имущественное страхование", "Страхование финансовых убытков", 0.03),
]
LOSS_RATIO = {"Страхование жизни": 0.16, "Аннуитетное страхование": 0.22, "Аннуитетное страхование работника": 0.35,
              "ГПО владельцев транспортных средств": 0.45, "Страхование работника от несчастных случаев": 0.30,
              "Страхование на случай болезни": 0.55, "Страхование автомобильного транспорта": 0.40,
              "Страхование имущества": 0.08}

COMPANY_INDICATORS = ["Активы", "Страховые резервы", "Собственный капитал", "Чистая прибыль (убыток)",
                      "Страховые премии", "Страховые премии, принятые по рискам (чистые)",
                      "Страховые выплаты", "Чистые страховые выплаты"]

NORMS = [("Маржа платёжеспособности", "Нмп", 1.0), ("Достаточность высоколиквидных активов", "НД1-1", 1.0),
         ("Достаточность активов", "НД2", 1.0), ("Диверсификация", "НД10", 1.0)]

MARKET_ROWS = [("1", "Активы"), ("2", "Страховые резервы"), ("3", "Собственный капитал"),
               ("4", "Страховые премии"), ("4.1", "по обязательному страхованию"),
               ("4.2", "по добровольному личному страхованию"),
               ("4.3", "по добровольному имущественному страхованию"),
               ("5", "Страховые выплаты"), ("6", "Чистая прибыль (убыток)"),
               ("7", "Количество страховых организаций")]


def month_dates(start_year, end):
    out, y, m = [], start_year, 1
    while date(y, m, 1) <= end:
        out.append(date(y, m, 1))
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def ytd_months(d):
    """Сколько месяцев накоплено к отчётной дате (01.01 — весь прошлый год)."""
    return 12 if d.month == 1 else d.month - 1


def rec(dataset, segment, d, company, indicator, value=None, text=None, l1=None, l2=None,
        code="", order=0, aux=0, total=0):
    return {"dataset": dataset, "segment": segment, "date": d.isoformat(), "company": company,
            "company_raw": company, "is_total_row": total, "l1": l1, "l2": l2, "l3": None, "indicator": indicator,
            "code": code, "col_order": order, "is_aux": aux, "value": value, "value_text": text,
            "source": SRC}


def seed():
    rnd = random.Random(42)
    today = date(2026, 10, 1)
    months = month_dates(2024, today)[1:]           # с 01.02.2024
    quarters = [d for d in months if d.month in (1, 4, 7, 10)]

    companies = [(c, "life") for c in LIFE_COMPANIES] + [(c, "general") for c in GENERAL_COMPANIES]
    weight = {c: rnd.paretovariate(1.3) for c, _ in companies}
    kind = dict(companies)
    seg_members = {
        SEGMENT_ALL: [c for c, _ in companies],
        SEGMENT_LIFE: [c for c, k in companies if k == "life"],
        SEGMENT_GENERAL: [c for c, k in companies if k == "general"],
    }

    def share(c):
        k = kind[c]
        total = sum(weight[x] for x in seg_members[SEGMENT_LIFE if k == "life" else SEGMENT_GENERAL])
        return weight[c] / total

    def growth(d):  # ~15% в год
        return 1.15 ** ((d.year - 2026) + (d.month - 10) / 12)

    # годовые премии рынка, тыс. ₸ (жизнь / общее) на 2026 год
    annual = {"life": 1_540_000_000, "general": 855_000_000}
    prem = {}  # (company, date, class) -> value
    for d in months:
        ym = ytd_months(d)
        base_d = date(d.year - 1, 12, 1) if d.month == 1 else d
        for c, k in companies:
            line = "Страхование жизни" if k == "life" else "Общее страхование"
            for l1, l2, cls, w in CLASSES:
                if l1 != line:
                    continue
                noise = 0.75 + rnd.random() * 0.5
                v = annual[k] * growth(base_d) * share(c) * w * ym / 12 * noise
                if rnd.random() < 0.12:
                    v = 0
                prem[(c, d, cls)] = round(v)

    records = []
    files = []

    # --- премии и выплаты
    for dataset in ("premiums", "payouts"):
        for seg, members in seg_members.items():
            for d in months:
                total_by_cls = {}
                for c in members:
                    tot = 0
                    for i, (l1, l2, cls, _) in enumerate(CLASSES, start=2):
                        v = prem.get((c, d, cls), 0)
                        if dataset == "payouts":
                            v = round(v * LOSS_RATIO.get(cls, 0.2) * (0.6 + rnd.random() * 0.8))
                        if not v:
                            continue
                        tot += v
                        total_by_cls[cls] = total_by_cls.get(cls, 0) + v
                        records.append(rec(dataset, seg, d, c, cls, v, l1=l1, l2=l2, code=str(i), order=i))
                    records.append(rec(dataset, seg, d, c, "Всего", tot, code="1", order=1, aux=1))
                    total_by_cls["Всего"] = total_by_cls.get("Всего", 0) + tot
                for i, (l1, l2, cls, _) in enumerate(CLASSES, start=2):
                    if total_by_cls.get(cls):
                        records.append(rec(dataset, seg, d, "Итого по СО", cls, total_by_cls[cls], l1=l1, l2=l2,
                                           code=str(i), order=i, total=1))
                records.append(rec(dataset, seg, d, "Итого по СО", "Всего", total_by_cls["Всего"],
                                   code="1", order=1, aux=1, total=1))

    prem_l2 = {}  # (segment, date, вид) -> премии рынка
    for r in records:
        if r["dataset"] == "premiums" and r["is_total_row"] == 1 and r["l2"]:
            k = (r["segment"], r["date"], r["l2"])
            prem_l2[k] = prem_l2.get(k, 0) + r["value"]

    prem_tot = {(r["company"], r["date"]): r["value"] for r in records
                if r["dataset"] == "premiums" and r["segment"] == SEGMENT_ALL and r["indicator"] == "Всего"}
    pay_tot = {(r["company"], r["date"]): r["value"] for r in records
               if r["dataset"] == "payouts" and r["segment"] == SEGMENT_ALL and r["indicator"] == "Всего"}

    # --- сведения по компаниям (ежеквартально)
    comp_vals = {}
    for d in quarters:
        for c, k in companies:
            g = growth(d)
            s = share(c)
            assets = (3_300_000_000 if k == "life" else 1_460_000_000) * g * s * (0.9 + rnd.random() * 0.2)
            p = prem_tot.get((c, d.isoformat()), 0)
            pay = pay_tot.get((c, d.isoformat()), 0)
            profit = assets * (0.004 + rnd.random() * 0.03) * ytd_months(d) / 12
            if rnd.random() < 0.08:
                profit = -abs(profit) * 0.4
            comp_vals[(c, d)] = [assets, assets * 0.68, assets * 0.24, profit, p,
                                 p * (0.8 + rnd.random() * 0.15), pay, pay * (0.85 + rnd.random() * 0.1)]
    for seg, members in seg_members.items():
        for d in quarters:
            sums = [0.0] * 8
            for c in members:
                vals = comp_vals[(c, d)]
                for i, (name, v) in enumerate(zip(COMPANY_INDICATORS, vals)):
                    records.append(rec("companies", seg, d, c, name, round(v), code=str(i + 3), order=i + 3))
                    sums[i] += round(v)
            for i, name in enumerate(COMPANY_INDICATORS):
                records.append(rec("companies", seg, d, "Итого по СО", name, sums[i], code=str(i + 3),
                                   order=i + 3, total=1))

    # --- обзор рынка (ежеквартально, сегменты — столбцы)
    for d in quarters:
        for seg, members in seg_members.items():
            sums = [sum(comp_vals[(c, d)][i] for c in members) for i in range(8)]
            by_l2 = {k[2]: v for k, v in prem_l2.items() if k[0] == seg and k[1] == d.isoformat()}
            values = {"1": sums[0], "2": sums[1], "3": sums[2], "4": sums[4],
                      "4.1": by_l2.get("Обязательное страхование", 0),
                      "4.2": by_l2.get("Добровольное личное страхование", 0),
                      "4.3": by_l2.get("Добровольное имущественное страхование", 0),
                      "5": sums[6], "6": sums[3], "7": len(members)}
            for order, (code, name) in enumerate(MARKET_ROWS, start=1):
                top = code.split(".")[0]
                l1 = dict(MARKET_ROWS)[top]
                l2 = name if "." in code else None
                aux = 1 if any(k.startswith(code + ".") for k, _ in MARKET_ROWS) else 0
                records.append(rec("market", seg, d, MARKET_COMPANY, name, round(values[code]), l1=l1, l2=l2,
                                   code=code, order=order, aux=aux))

    # --- пруденциальные нормативы (ежемесячно)
    for d in months:
        for seg, members in seg_members.items():
            for c in members:
                q = max(x for x in quarters if x <= d) if any(x <= d for x in quarters) else quarters[0]
                assets = comp_vals[(c, q)][0]
                records.append(rec("prudential", seg, d, c, "Активы", round(assets), code="3", order=3))
                order = 4
                for group, norm, limit in NORMS:
                    val = round(limit * (0.85 + rnd.random() * 2.4), 2)
                    if norm == "НД10":
                        val = round(rnd.random() * 0.12, 3)
                        ok = val <= 0.1
                    else:
                        ok = val >= limit
                    records.append(rec("prudential", seg, d, c, norm, val, l1=group, code=str(order), order=order))
                    records.append(rec("prudential", seg, d, c, norm + " — выполнение",
                                       text="выполнен" if ok else "не выполнен", l1=group,
                                       code=str(order + 1), order=order + 1))
                    order += 2

    # --- запись
    db.init_db()
    with db.session() as conn:
        conn.execute("DELETE FROM records WHERE source LIKE 'DEMO%'")
        conn.execute("DELETE FROM files WHERE url LIKE 'demo://%'")
        groups = {}
        for r in records:
            groups.setdefault(r["dataset"], []).append(r)
        for dataset, recs in groups.items():
            file_id = db.upsert_file(conn, dataset, 2026, "Демо-данные: " + dataset,
                                     "demo://" + dataset, SEGMENT_ALL)
            conn.executemany(
                "INSERT INTO records(%s) VALUES(%s)" % (",".join(db.RECORD_FIELDS), ",".join("?" * len(db.RECORD_FIELDS))),
                [tuple({**r, "file_id": file_id}.get(f) for f in db.RECORD_FIELDS) for r in recs],
            )
            db.finish_file(conn, file_id, "ok", len(recs), 1, None)
            files.append(dataset)
        db.set_meta(conn, "demo", "1")
        db.set_meta(conn, "last_update", db.now_iso())
        db.set_meta(conn, "next_pub:premiums", "10.12.2026")
    return len(records)


if __name__ == "__main__":
    n = seed()
    print("Демо-данные записаны: %d записей" % n)
