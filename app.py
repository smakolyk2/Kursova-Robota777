"""
«Крок» — веб-платформа для онлайн-курсів.
Курсова робота з дисципліни «WEB-програмування та WEB-дизайн».

Стек: Python 3, Flask, Jinja2, SQLite, HTML5, CSS3, JavaScript.
"""
import os
import sqlite3
from functools import wraps

from flask import (Flask, render_template, request, redirect, url_for,
                   session, flash, g, abort)
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "krok.db")
LEVELS = ("Початковий", "Середній", "Просунутий")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "krok-dev-secret-key")


# ---------------------------------------------------------------------------
# Робота з базою даних
# ---------------------------------------------------------------------------
def get_db():
    """Повертає з'єднання з БД для поточного запиту."""
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        # LIKE у SQLite не враховує регістр лише для латиниці,
        # тому для пошуку кирилицею реєструємо власну функцію
        g.db.create_function("py_lower", 1, lambda s: s.lower() if s else s)
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Створює таблиці та заповнює БД початковими даними."""
    db = sqlite3.connect(DATABASE)
    with open(os.path.join(BASE_DIR, "schema.sql"), encoding="utf-8") as f:
        db.executescript(f.read())
    users = [
        ("admin", "admin@krok.ua", "admin123", 1),
        ("olena", "olena@example.com", "olena123", 0),
        ("andrii", "andrii@example.com", "andrii123", 0),
        ("maria", "maria@example.com", "maria123", 0),
    ]
    for username, email, password, is_admin in users:
        db.execute(
            "INSERT INTO users (username, email, password_hash, is_admin) VALUES (?, ?, ?, ?)",
            (username, email, generate_password_hash(password), is_admin),
        )
    with open(os.path.join(BASE_DIR, "seed.sql"), encoding="utf-8") as f:
        db.executescript(f.read())
    db.commit()
    db.close()


@app.cli.command("init-db")
def init_db_command():
    """flask --app app init-db"""
    init_db()
    print("Базу даних створено.")


# ---------------------------------------------------------------------------
# Допоміжні функції та декоратори
# ---------------------------------------------------------------------------
@app.before_request
def load_user():
    user_id = session.get("user_id")
    g.user = None
    if user_id is not None:
        g.user = get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


@app.context_processor
def inject_globals():
    categories = get_db().execute("SELECT * FROM categories ORDER BY id").fetchall()
    return {"all_categories": categories, "levels": LEVELS}


@app.template_filter("price")
def format_price(value):
    return "Безкоштовно" if not value else f"{value} грн"


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Увійдіть до облікового запису, щоб продовжити.", "warning")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None or not g.user["is_admin"]:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


COURSE_LIST_SQL = """
    SELECT c.*, cat.name AS category_name,
           (SELECT COUNT(*) FROM lessons l WHERE l.course_id = c.id) AS lessons_count,
           (SELECT COUNT(*) FROM enrollments e WHERE e.course_id = c.id) AS students_count,
           (SELECT ROUND(AVG(rating), 1) FROM reviews r WHERE r.course_id = c.id) AS avg_rating
    FROM courses c
    JOIN categories cat ON cat.id = c.category_id
"""


def get_enrollment(course_id):
    if g.user is None:
        return None
    return get_db().execute(
        "SELECT * FROM enrollments WHERE user_id = ? AND course_id = ?",
        (g.user["id"], course_id),
    ).fetchone()


def course_progress(user_id, course_id):
    """Повертає (пройдено уроків, всього уроків, відсоток)."""
    db = get_db()
    total = db.execute("SELECT COUNT(*) FROM lessons WHERE course_id = ?",
                       (course_id,)).fetchone()[0]
    done = db.execute(
        "SELECT COUNT(*) FROM lesson_progress lp JOIN lessons l ON l.id = lp.lesson_id"
        " WHERE lp.user_id = ? AND l.course_id = ?", (user_id, course_id),
    ).fetchone()[0]
    percent = round(done * 100 / total) if total else 0
    return done, total, percent


# ---------------------------------------------------------------------------
# Публічна частина
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    db = get_db()
    popular = db.execute(COURSE_LIST_SQL + " ORDER BY students_count DESC, c.id LIMIT 6").fetchall()
    stats = {
        "courses": db.execute("SELECT COUNT(*) FROM courses").fetchone()[0],
        "lessons": db.execute("SELECT COUNT(*) FROM lessons").fetchone()[0],
        "students": db.execute("SELECT COUNT(*) FROM users WHERE is_admin = 0").fetchone()[0],
    }
    return render_template("index.html", popular=popular, stats=stats)


@app.route("/courses")
def courses():
    q = request.args.get("q", "").strip()
    category_id = request.args.get("category", type=int)
    level = request.args.get("level", "")
    sql = COURSE_LIST_SQL + " WHERE 1 = 1"
    params = []
    if q:
        sql += " AND (py_lower(c.title) LIKE ? OR py_lower(c.short_description) LIKE ?)"
        params += [f"%{q.lower()}%"] * 2
    if category_id:
        sql += " AND c.category_id = ?"
        params.append(category_id)
    if level in LEVELS:
        sql += " AND c.level = ?"
        params.append(level)
    items = get_db().execute(sql + " ORDER BY c.created_at DESC", params).fetchall()
    return render_template("courses.html", courses=items, q=q,
                           category_id=category_id, level=level)


@app.route("/course/<int:course_id>", methods=["GET", "POST"])
def course(course_id):
    db = get_db()
    item = db.execute(COURSE_LIST_SQL + " WHERE c.id = ?", (course_id,)).fetchone()
    if item is None:
        abort(404)
    enrollment = get_enrollment(course_id)

    # Додавання відгуку (лише для слухачів курсу)
    if request.method == "POST":
        if enrollment is None:
            flash("Відгук можуть залишити лише слухачі курсу.", "warning")
            return redirect(url_for("course", course_id=course_id))
        text = request.form.get("text", "").strip()
        rating = request.form.get("rating", 0, type=int)
        if not text or not 1 <= rating <= 5:
            flash("Вкажіть оцінку від 1 до 5 та напишіть текст відгуку.", "error")
        else:
            db.execute(
                "INSERT INTO reviews (course_id, user_id, rating, text) VALUES (?, ?, ?, ?)",
                (course_id, g.user["id"], rating, text),
            )
            db.commit()
            flash("Дякуємо! Ваш відгук додано.", "success")
        return redirect(url_for("course", course_id=course_id) + "#reviews")

    lessons = db.execute("SELECT * FROM lessons WHERE course_id = ? ORDER BY position",
                         (course_id,)).fetchall()
    done_ids = set()
    progress = None
    if enrollment:
        done_ids = {r[0] for r in db.execute(
            "SELECT lesson_id FROM lesson_progress WHERE user_id = ?", (g.user["id"],))}
        progress = course_progress(g.user["id"], course_id)
    reviews = db.execute(
        "SELECT r.*, u.username FROM reviews r JOIN users u ON u.id = r.user_id"
        " WHERE r.course_id = ? ORDER BY r.created_at DESC", (course_id,),
    ).fetchall()
    return render_template("course.html", course=item, lessons=lessons, reviews=reviews,
                           enrollment=enrollment, done_ids=done_ids, progress=progress)


@app.route("/course/<int:course_id>/enroll", methods=["POST"])
@login_required
def enroll(course_id):
    db = get_db()
    if db.execute("SELECT id FROM courses WHERE id = ?", (course_id,)).fetchone() is None:
        abort(404)
    if get_enrollment(course_id) is None:
        db.execute("INSERT INTO enrollments (user_id, course_id) VALUES (?, ?)",
                   (g.user["id"], course_id))
        db.commit()
        flash("Ви записалися на курс! Можна починати навчання.", "success")
    first = db.execute("SELECT id FROM lessons WHERE course_id = ? ORDER BY position LIMIT 1",
                       (course_id,)).fetchone()
    if first:
        return redirect(url_for("lesson", lesson_id=first["id"]))
    return redirect(url_for("course", course_id=course_id))


@app.route("/lesson/<int:lesson_id>")
@login_required
def lesson(lesson_id):
    db = get_db()
    item = db.execute("SELECT * FROM lessons WHERE id = ?", (lesson_id,)).fetchone()
    if item is None:
        abort(404)
    course_row = db.execute("SELECT * FROM courses WHERE id = ?", (item["course_id"],)).fetchone()
    if get_enrollment(course_row["id"]) is None and not g.user["is_admin"]:
        flash("Щоб переглядати уроки, запишіться на курс.", "warning")
        return redirect(url_for("course", course_id=course_row["id"]))
    lessons = db.execute("SELECT * FROM lessons WHERE course_id = ? ORDER BY position",
                         (course_row["id"],)).fetchall()
    done_ids = {r[0] for r in db.execute(
        "SELECT lesson_id FROM lesson_progress WHERE user_id = ?", (g.user["id"],))}
    ids = [l["id"] for l in lessons]
    pos = ids.index(lesson_id)
    prev_id = ids[pos - 1] if pos > 0 else None
    next_id = ids[pos + 1] if pos < len(ids) - 1 else None
    paragraphs = [p.strip() for p in item["content"].splitlines() if p.strip()]
    return render_template("lesson.html", lesson=item, course=course_row, lessons=lessons,
                           done_ids=done_ids, prev_id=prev_id, next_id=next_id,
                           paragraphs=paragraphs, number=pos + 1,
                           progress=course_progress(g.user["id"], course_row["id"]))


@app.route("/lesson/<int:lesson_id>/complete", methods=["POST"])
@login_required
def complete_lesson(lesson_id):
    db = get_db()
    item = db.execute("SELECT * FROM lessons WHERE id = ?", (lesson_id,)).fetchone()
    if item is None:
        abort(404)
    if get_enrollment(item["course_id"]) is None:
        abort(403)
    db.execute("INSERT OR IGNORE INTO lesson_progress (user_id, lesson_id) VALUES (?, ?)",
               (g.user["id"], lesson_id))
    db.commit()
    nxt = db.execute(
        "SELECT id FROM lessons WHERE course_id = ? AND position > ? ORDER BY position LIMIT 1",
        (item["course_id"], item["position"]),
    ).fetchone()
    if nxt:
        return redirect(url_for("lesson", lesson_id=nxt["id"]))
    flash("Вітаємо! Ви пройшли всі уроки курсу.", "success")
    return redirect(url_for("my_courses"))


@app.route("/my")
@login_required
def my_courses():
    rows = get_db().execute(
        COURSE_LIST_SQL + " JOIN enrollments e ON e.course_id = c.id"
        " WHERE e.user_id = ? ORDER BY e.enrolled_at DESC", (g.user["id"],),
    ).fetchall()
    items = [(c, course_progress(g.user["id"], c["id"])) for c in rows]
    return render_template("my_courses.html", items=items)


# ---------------------------------------------------------------------------
# Реєстрація та авторизація
# ---------------------------------------------------------------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        password2 = request.form.get("password2", "")
        db = get_db()
        error = None
        if len(username) < 3:
            error = "Ім'я користувача має містити щонайменше 3 символи."
        elif "@" not in email:
            error = "Вкажіть коректну електронну адресу."
        elif len(password) < 6:
            error = "Пароль має містити щонайменше 6 символів."
        elif password != password2:
            error = "Паролі не збігаються."
        elif db.execute("SELECT id FROM users WHERE username = ? OR email = ?",
                        (username, email)).fetchone():
            error = "Користувач з таким ім'ям або email вже існує."
        if error:
            flash(error, "error")
        else:
            db.execute(
                "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                (username, email, generate_password_hash(password)),
            )
            db.commit()
            flash("Реєстрація успішна! Тепер увійдіть до облікового запису.", "success")
            return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = get_db().execute("SELECT * FROM users WHERE username = ?",
                                (username,)).fetchone()
        if user is None or not check_password_hash(user["password_hash"], password):
            flash("Неправильне ім'я користувача або пароль.", "error")
        else:
            session.clear()
            session["user_id"] = user["id"]
            flash(f"Вітаємо, {user['username']}!", "success")
            next_url = request.args.get("next", "")
            if next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            return redirect(url_for("index"))
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Ви вийшли з облікового запису.", "success")
    return redirect(url_for("index"))


# ---------------------------------------------------------------------------
# Адміністративна панель
# ---------------------------------------------------------------------------
@app.route("/admin")
@admin_required
def admin_dashboard():
    db = get_db()
    course_rows = db.execute(COURSE_LIST_SQL + " ORDER BY c.id DESC").fetchall()
    enrollments = db.execute(
        "SELECT e.enrolled_at, u.username, c.title FROM enrollments e"
        " JOIN users u ON u.id = e.user_id JOIN courses c ON c.id = e.course_id"
        " ORDER BY e.enrolled_at DESC LIMIT 8"
    ).fetchall()
    reviews = db.execute(
        "SELECT r.*, u.username, c.title AS course_title FROM reviews r"
        " JOIN users u ON u.id = r.user_id JOIN courses c ON c.id = r.course_id"
        " ORDER BY r.created_at DESC"
    ).fetchall()
    stats = {
        "courses": db.execute("SELECT COUNT(*) FROM courses").fetchone()[0],
        "lessons": db.execute("SELECT COUNT(*) FROM lessons").fetchone()[0],
        "students": db.execute("SELECT COUNT(*) FROM users WHERE is_admin = 0").fetchone()[0],
        "enrollments": db.execute("SELECT COUNT(*) FROM enrollments").fetchone()[0],
    }
    return render_template("admin/dashboard.html", courses=course_rows,
                           enrollments=enrollments, reviews=reviews, stats=stats)


def course_form_data():
    f = request.form
    data = {
        "title": f.get("title", "").strip(),
        "category_id": f.get("category_id", type=int),
        "short_description": f.get("short_description", "").strip(),
        "description": f.get("description", "").strip(),
        "teacher": f.get("teacher", "").strip(),
        "level": f.get("level", LEVELS[0]),
        "duration_hours": f.get("duration_hours", type=int) or 1,
        "price": f.get("price", type=int) or 0,
        "image": f.get("image", "").strip() or "default.svg",
    }
    errors = []
    if not data["title"]:
        errors.append("Вкажіть назву курсу.")
    if not data["category_id"]:
        errors.append("Оберіть категорію.")
    if not data["teacher"]:
        errors.append("Вкажіть викладача.")
    if data["level"] not in LEVELS:
        errors.append("Оберіть рівень складності.")
    return data, errors


@app.route("/admin/course/new", methods=["GET", "POST"])
@admin_required
def admin_course_new():
    if request.method == "POST":
        data, errors = course_form_data()
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("admin/course_form.html", course=data, is_new=True)
        db = get_db()
        cur = db.execute(
            "INSERT INTO courses (title, category_id, short_description, description, teacher,"
            " level, duration_hours, price, image) VALUES (:title, :category_id,"
            " :short_description, :description, :teacher, :level, :duration_hours,"
            " :price, :image)", data)
        db.commit()
        flash("Курс створено. Тепер додайте уроки.", "success")
        return redirect(url_for("admin_lessons", course_id=cur.lastrowid))
    return render_template("admin/course_form.html", course=None, is_new=True)


@app.route("/admin/course/<int:course_id>/edit", methods=["GET", "POST"])
@admin_required
def admin_course_edit(course_id):
    db = get_db()
    item = db.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
    if item is None:
        abort(404)
    if request.method == "POST":
        data, errors = course_form_data()
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("admin/course_form.html", course=data, is_new=False)
        data["id"] = course_id
        db.execute(
            "UPDATE courses SET title=:title, category_id=:category_id,"
            " short_description=:short_description, description=:description,"
            " teacher=:teacher, level=:level, duration_hours=:duration_hours,"
            " price=:price, image=:image WHERE id=:id", data)
        db.commit()
        flash("Зміни збережено.", "success")
        return redirect(url_for("admin_dashboard"))
    return render_template("admin/course_form.html", course=item, is_new=False)


@app.route("/admin/course/<int:course_id>/delete", methods=["POST"])
@admin_required
def admin_course_delete(course_id):
    db = get_db()
    db.execute("DELETE FROM courses WHERE id = ?", (course_id,))
    db.commit()
    flash("Курс видалено.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/course/<int:course_id>/lessons", methods=["GET", "POST"])
@admin_required
def admin_lessons(course_id):
    db = get_db()
    item = db.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
    if item is None:
        abort(404)
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        content = request.form.get("content", "").strip()
        duration = request.form.get("duration_min", type=int) or 10
        video_url = request.form.get("video_url", "").strip()
        if not title or not content:
            flash("Вкажіть назву та зміст уроку.", "error")
        else:
            position = db.execute(
                "SELECT COALESCE(MAX(position), 0) + 1 FROM lessons WHERE course_id = ?",
                (course_id,)).fetchone()[0]
            db.execute(
                "INSERT INTO lessons (course_id, title, content, video_url, duration_min, position)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (course_id, title, content, video_url, duration, position))
            db.commit()
            flash("Урок додано.", "success")
        return redirect(url_for("admin_lessons", course_id=course_id))
    lessons = db.execute("SELECT * FROM lessons WHERE course_id = ? ORDER BY position",
                         (course_id,)).fetchall()
    return render_template("admin/lessons.html", course=item, lessons=lessons)


@app.route("/admin/lesson/<int:lesson_id>/delete", methods=["POST"])
@admin_required
def admin_lesson_delete(lesson_id):
    db = get_db()
    item = db.execute("SELECT course_id FROM lessons WHERE id = ?", (lesson_id,)).fetchone()
    if item is None:
        abort(404)
    db.execute("DELETE FROM lessons WHERE id = ?", (lesson_id,))
    db.commit()
    flash("Урок видалено.", "success")
    return redirect(url_for("admin_lessons", course_id=item["course_id"]))


@app.route("/admin/review/<int:review_id>/delete", methods=["POST"])
@admin_required
def admin_review_delete(review_id):
    db = get_db()
    db.execute("DELETE FROM reviews WHERE id = ?", (review_id,))
    db.commit()
    flash("Відгук видалено.", "success")
    return redirect(url_for("admin_dashboard") + "#reviews")


# ---------------------------------------------------------------------------
# Сторінки помилок
# ---------------------------------------------------------------------------
@app.errorhandler(403)
def forbidden(e):
    return render_template("error.html", code=403,
                           message="Доступ заборонено."), 403


@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", code=404,
                           message="Сторінку не знайдено."), 404


if __name__ == "__main__":
    if not os.path.exists(DATABASE):
        init_db()
    app.run(debug=True)
