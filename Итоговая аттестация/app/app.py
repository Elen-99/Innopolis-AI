import csv
import io
import os
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from math import ceil
from pathlib import Path

from flask import Flask, Response, abort, flash, redirect, render_template, request, session, url_for

from risk_data import SIGNAL_MIN_BOARDS, SIGNAL_MIN_MARKED, SIGNAL_SHARE, load, signal_batches
from risk_explanation import board_why, inspection_checks

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.getenv("RISK_SECRET_KEY") or secrets.token_hex(32),
    DATA_DIR=Path(__file__).parent / "data",
    REVIEW_DB=Path(app.instance_path) / "reviews.sqlite3",
)
PAGE_SIZE = 12

STATUS_NAMES = {"pending": "К проверке", "working": "В работе", "reviewed": "Проверено", "normal": "Вне очереди"}
OUTCOMES = {
    "clear": "Отклонений не выявлено",
    "confirmed": "Дефект подтверждён",
    "escalated": "Передано на дополнительный контроль",
}
DEMO_REVIEWS = (
    ("B0323-0043", "reviewed", "confirmed",
     "Учебный пример. При осмотре подтвердилось смещение компонента на позиции, отмеченной АОИ. "
     "Передано технологу участка для оформления ретуши.", "2025-06-11T14:05+00:00"),
    ("B0323-0061", "reviewed", "clear",
     "Учебный пример. Перепроверили позицию с замечанием АОИ под увеличением. "
     "Отклонение не подтвердилось, рекомендовано продолжить обычный маршрут.", "2025-06-11T15:48+00:00"),
)
TRANSITIONS = {"pending": {"working"}, "working": {"pending", "reviewed"}, "reviewed": {"working"}}
METHODS = [
    ("Правило АОИ", "rule"), ("Лес, 4 признака", "basic"),
    ("Лес, 16 признаков", "selected"), ("Одинаковый риск", "neutral"),
]


@app.template_filter("n")
def number(value):
    return f"{int(value):,}".replace(",", " ")


@app.template_filter("pct")
def percent(value, places=1):
    return f"{float(value):.{places}%}".replace(".", ",")


@app.template_filter("dec")
def decimal(value, places=2):
    return f"{float(value):.{places}f}".replace(".", ",")


@app.template_filter("delta")
def signed_delta(value):
    return f"{value:+.5f}".replace(".", ",").replace("-", "−")


def review_store():
    path = Path(app.config["REVIEW_DB"])
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reviews (
                serial TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                outcome TEXT NOT NULL,
                note TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        if conn.execute("PRAGMA user_version").fetchone()[0] == 0:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.executemany("INSERT OR IGNORE INTO reviews VALUES (?, ?, ?, ?, ?)", DEMO_REVIEWS)
                conn.execute("PRAGMA user_version = 1")
    except sqlite3.Error:
        conn.close()
        raise
    return conn


def reviews_by_serial():
    with closing(review_store()) as conn:
        return {row["serial"]: dict(row) for row in conn.execute("SELECT * FROM reviews")}


def data():
    try:
        return load(Path(app.config["DATA_DIR"]))
    except (OSError, ValueError, KeyError, csv.Error):
        app.logger.warning("Ошибка выгрузки прогноза", exc_info=True)
        abort(503)


def flags():
    return {
        "batch": request.args.get("batch", "").strip()[:40],
        "product": request.args.get("product", "").strip()[:50],
        "days": request.args.get("days", 0, type=int),
        "q": request.args.get("q", "").strip()[:80],
        "status": request.args.get("status", "marked"),
    }


def select_boards(source, filters):
    days = filters["days"] if filters["days"] in (7, 14) else 0
    filters["days"] = days
    first = max(source["first"], source["last"] - timedelta(days=days - 1)) if days else source["first"]
    return [
        board for board in source["boards"]
        if first <= board["stamp"].date()
        and (not filters["batch"] or filters["batch"] == board["batch"])
        and (not filters["product"] or filters["product"] == board["product"])
        and filters["q"].casefold() in board["serial"].casefold()
    ], first


def status_of(board, reviews):
    if not board["marked"]:
        return "normal"
    return reviews.get(board["serial"], {}).get("status", "pending")


def queue_data():
    source = data()
    filters = flags()
    if filters["status"] not in ("all", "open", "marked", *STATUS_NAMES):
        filters["status"] = "marked"
    if filters["q"] and "status" not in request.args:
        filters["status"] = "all"
    boards, _ = select_boards(source, filters)
    reviews = reviews_by_serial()
    matched = [
        dict(board, status=status_of(board, reviews), outcome=reviews.get(board["serial"], {}).get("outcome"))
        for board in boards
        if filters["status"] == "all"
        or (filters["status"] == "marked" and board["marked"])
        or (filters["status"] == "open" and board["marked"] and status_of(board, reviews) != "reviewed")
        or filters["status"] == status_of(board, reviews)
    ]
    return source, filters, matched


@app.context_processor
def common():
    return dict(status_names=STATUS_NAMES, outcome_names=OUTCOMES, signal_share=SIGNAL_SHARE,
                signal_min_boards=SIGNAL_MIN_BOARDS, signal_min_marked=SIGNAL_MIN_MARKED)


@app.get("/")
def dashboard():
    source = data()
    filters = flags()
    filters.update(q="", batch="")
    boards, first = select_boards(source, filters)
    reviews = reviews_by_serial()
    signals = signal_batches(boards, reviews)
    marked = [board for board in boards if board["marked"]]
    return render_template(
        "overview.html", nav="overview", source=source, first=first, filters=filters,
        board_count=len(boards), marked_count=len(marked),
        open_count=sum(status_of(board, reviews) != "reviewed" for board in marked),
        active_count=sum(bool(group["open"]) for group in signals),
        signals=signals, featured=next((group for group in signals if group["open"]), None),
    )


@app.get("/queue")
def queue():
    source, filters, matched = queue_data()
    pages = max(1, ceil(len(matched) / PAGE_SIZE))
    page = max(1, min(pages, request.args.get("page", 1, type=int)))
    start = (page - 1) * PAGE_SIZE
    boards = matched[start:start+PAGE_SIZE]
    return render_template(
        "queue.html", nav="queue", source=source, filters=filters, boards=boards,
        page=page, pages=pages, first=start + 1, last=start + len(boards), total=len(matched),
    )


@app.get("/board/<serial>")
def passport(serial):
    source = data()
    board = source["by_serial"].get(serial)
    if board is None:
        abort(404)
    reviews = reviews_by_serial() if board["marked"] else {}
    review = reviews.get(serial, {})
    if board["marked"] and "review_token" not in session:
        session["review_token"] = secrets.token_urlsafe(24)
    filters = flags()
    return render_template(
        "board.html", nav="queue", board=board, review=review, status=status_of(board, reviews),
        return_filters=dict(filters, page=request.args.get("page", 1, type=int)),
        review_token=session.get("review_token"),
        why=board_why(board, source["explanations"]), checks=inspection_checks(board),
        total_boards=len(source["boards"]), marked_count=source["marked_count"],
    )


@app.post("/board/<serial>/review")
def save_review(serial):
    board = data()["by_serial"].get(serial)
    if board is None or not board["marked"]:
        abort(404)
    token = session.get("review_token")
    if not token or not secrets.compare_digest(token, request.form.get("token", "")):
        abort(400)
    expected = request.form.get("expected", "")
    next_status = request.form.get("status", "")
    outcome = request.form.get("outcome", "") if next_status == "reviewed" else ""
    note = request.form.get("note", "").strip() if next_status == "reviewed" else ""
    back = url_for("passport", serial=serial, page=request.args.get("page", 1, type=int), **flags())
    if next_status not in TRANSITIONS.get(expected, ()):
        abort(400)
    if next_status == "reviewed" and (outcome not in OUTCOMES or len(note) > 400):
        flash("Выберите результат проверки. Комментарий должен быть не длиннее 400 символов.", "warning")
        return redirect(back, 303)
    with closing(review_store()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT status FROM reviews WHERE serial = ?", (serial,)).fetchone()
        current = row["status"] if row else "pending"
        if current == expected:
            conn.execute("""
                INSERT INTO reviews VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(serial) DO UPDATE SET
                    status=excluded.status, outcome=excluded.outcome, note=excluded.note,
                    updated_at=excluded.updated_at
            """, (serial, next_status, outcome, note, datetime.now(timezone.utc).isoformat(timespec="minutes")))
    flash("Статус проверки сохранён." if current == expected else "Статус уже изменился. Проверьте карточку.",
          "success" if current == expected else "warning")
    return redirect(back, 303)


@app.get("/queue.csv")
def export_queue():
    _, _, matched = queue_data()
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(["Место в общей очереди", "Серийный номер", "Партия", "Изделие", "Оценка модели", "Статус"])
    for board in matched:
        writer.writerow([board["rank"], board["serial"], board["batch"], board["product"],
                         f"{board['risk']:.8f}", STATUS_NAMES[board["status"]]])
    return Response(
        stream.getvalue().encode("utf-8-sig"), content_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="risk-queue.csv"'},
    )


@app.get("/quality")
def quality():
    source = data()
    share = request.args.get("share", 10, type=int)
    share = share if share in (5, 10, 20) else 10
    scores = source["comparison"][share]
    series = [(name, style, scores[name]) for name, style in METHODS]
    return render_template(
        "quality.html", nav="quality", share=share, series=series,
        models=source["models"], max_found=max(score["found"] for score in scores.values()),
        checked=scores["Правило АОИ"]["checked"],
    )


@app.get("/guide")
def guide():
    return render_template("guide.html", nav="guide")


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(503)
def error_page(error):
    messages = {
        400: ("Проверку не удалось сохранить", "Откройте плату заново и повторите действие."),
        404: ("Страница не найдена", "Проверьте номер платы или откройте очередь."),
        503: ("Выгрузка прогноза недоступна", "Проверьте файлы в папке data и перезапустите приложение."),
    }
    title, details = messages[error.code]
    return render_template("error.html", title=title, details=details), error.code


@app.errorhandler(sqlite3.Error)
def database_error(error):
    app.logger.warning("Журнал проверок недоступен", exc_info=True)
    return render_template("error.html", title="Журнал проверок недоступен",
                           details="Попробуйте обновить страницу. Если ошибка повторится, проверьте доступ к журналу."), 503
