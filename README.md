[krok.zip](https://github.com/user-attachments/files/36780743/krok.zip)

__pycache__/
*.pyc
krok.db
.venv/
.idea/
.vscode/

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

# Крок — веб-платформа для онлайн-курсів

Курсова робота з дисципліни «WEB-програмування та WEB-дизайн».
Стек: Python 3, Flask, Jinja2, SQLite, HTML5, CSS3, JavaScript.

## Запуск локально

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Під час першого запуску автоматично створюється база даних `krok.db`
з початковими даними. Сайт відкривається за адресою http://127.0.0.1:5000

Щоб перестворити базу з нуля: `flask --app app init-db`

## Облікові записи для перевірки

| Роль | Логін | Пароль |
|---|---|---|
| Адміністратор | admin | admin123 |
| Користувач | olena | olena123 |
| Користувач | andrii | andrii123 |
| Користувач | maria | maria123 |

## Розгортання на PythonAnywhere

1. `git clone https://github.com/<користувач>/krok.git`
2. `pip install --user -r requirements.txt`
3. `cd krok && flask --app app init-db`
4. Web → Add a new web app → Manual configuration → Python 3.x
5. У WSGI-файлі:
   ```python
   import sys
   path = "/home/<користувач>/krok"
   if path not in sys.path:
       sys.path.insert(0, path)
   from app import app as application
   ```
6. Static files: URL `/static/` → `/home/<користувач>/krok/static`
7. Reload

Flask>=3.0
Werkzeug>=3.0

-- Структура бази даних веб-платформи «Крок»
DROP TABLE IF EXISTS reviews;
DROP TABLE IF EXISTS lesson_progress;
DROP TABLE IF EXISTS enrollments;
DROP TABLE IF EXISTS lessons;
DROP TABLE IF EXISTS courses;
DROP TABLE IF EXISTS categories;
DROP TABLE IF EXISTS users;

CREATE TABLE users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT    NOT NULL UNIQUE,
    email         TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE categories (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    icon TEXT NOT NULL
);

CREATE TABLE courses (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    title             TEXT    NOT NULL,
    category_id       INTEGER NOT NULL,
    short_description TEXT,
    description       TEXT,
    teacher           TEXT    NOT NULL,
    level             TEXT    NOT NULL DEFAULT 'Початковий',
    duration_hours    INTEGER NOT NULL DEFAULT 1,
    price             INTEGER NOT NULL DEFAULT 0,
    image             TEXT    NOT NULL DEFAULT 'default.svg',
    created_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (category_id) REFERENCES categories (id) ON DELETE CASCADE
);

CREATE TABLE lessons (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id    INTEGER NOT NULL,
    title        TEXT    NOT NULL,
    content      TEXT    NOT NULL,
    video_url    TEXT,
    duration_min INTEGER NOT NULL DEFAULT 10,
    position     INTEGER NOT NULL,
    FOREIGN KEY (course_id) REFERENCES courses (id) ON DELETE CASCADE
);

CREATE TABLE enrollments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    course_id   INTEGER NOT NULL,
    enrolled_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (user_id, course_id),
    FOREIGN KEY (user_id)   REFERENCES users (id)   ON DELETE CASCADE,
    FOREIGN KEY (course_id) REFERENCES courses (id) ON DELETE CASCADE
);

CREATE TABLE lesson_progress (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL,
    lesson_id    INTEGER NOT NULL,
    completed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (user_id, lesson_id),
    FOREIGN KEY (user_id)   REFERENCES users (id)   ON DELETE CASCADE,
    FOREIGN KEY (lesson_id) REFERENCES lessons (id) ON DELETE CASCADE
);

CREATE TABLE reviews (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id  INTEGER NOT NULL,
    user_id    INTEGER NOT NULL,
    rating     INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    text       TEXT    NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (course_id) REFERENCES courses (id) ON DELETE CASCADE,
    FOREIGN KEY (user_id)   REFERENCES users (id)   ON DELETE CASCADE
);

-- Початкові дані веб-платформи «Крок»
-- users: 1 = admin, 2 = olena, 3 = andrii, 4 = maria

INSERT INTO categories (name, icon) VALUES
('Програмування', 'code'),
('Веб-дизайн', 'design'),
('Маркетинг', 'marketing'),
('Іноземні мови', 'lang'),
('Бізнес', 'business'),
('Фото та відео', 'photo');

INSERT INTO courses (title, category_id, short_description, description, teacher, level, duration_hours, price, image, created_at) VALUES
('Python для початківців', 1, 'Основи програмування на Python з нуля: змінні, умови, цикли та функції.', 'Курс для тих, хто ніколи не програмував. Ви встановите Python, навчитеся працювати зі змінними, умовами, циклами та функціями і напишете свої перші корисні програми.', 'Олександр Коваленко', 'Початковий', 12, 0, 'python.svg', '2026-10-01 10:00:00');
INSERT INTO lessons (course_id, title, content, video_url, duration_min, position) VALUES
(1, 'Встановлення Python і перша програма', 'Python — одна з найпопулярніших мов програмування у світі. Вона має простий синтаксис і підходить для початківців.
Завантажте інсталятор з сайту python.org і під час встановлення позначте пункт «Add Python to PATH».
Створіть файл hello.py з рядком print("Привіт, світ!") і запустіть його командою python hello.py.', '', 15, 1),
(1, 'Змінні та типи даних', 'Змінна — це іменоване місце в пам''яті для зберігання даних. У Python тип змінної визначається автоматично.
Основні типи даних: int (цілі числа), float (дробові), str (рядки) та bool (логічні значення True і False).
Функція type() дозволяє дізнатися тип будь-якого значення.', '', 20, 2),
(1, 'Умови та цикли', 'Умовний оператор if дозволяє виконувати код лише тоді, коли умова істинна. Для додаткових гілок використовують elif та else.
Цикл for перебирає елементи послідовності, а цикл while виконується, доки умова залишається істинною.
Оператор break достроково завершує цикл, а continue переходить до наступної ітерації.', '', 25, 3),
(1, 'Функції', 'Функція — це іменований блок коду, який можна викликати багато разів. Її оголошують ключовим словом def.
Функції можуть приймати параметри та повертати результат за допомогою return.
Розбиття програми на функції робить код зрозумілішим і спрощує його тестування.', '', 25, 4),
(1, 'Підсумковий проєкт: гра «Вгадай число»', 'Застосуємо всі отримані знання і напишемо гру, у якій комп''ютер загадує число від 1 до 100.
Для генерації числа використаємо модуль random, а для повторних спроб — цикл while.
Після кожної спроби програма підказує, більше чи менше загадане число.', '', 30, 5);

INSERT INTO courses (title, category_id, short_description, description, teacher, level, duration_hours, price, image, created_at) VALUES
('Веб-розробка: HTML і CSS', 1, 'Створення адаптивних сайтів за допомогою HTML5 та CSS3.', 'Ви навчитеся верстати сучасні адаптивні сторінки: структура документа HTML5, селектори та властивості CSS, Flexbox, Grid і медіазапити.', 'Ірина Мельник', 'Початковий', 16, 1200, 'html.svg', '2026-10-05 10:00:00');
INSERT INTO lessons (course_id, title, content, video_url, duration_min, position) VALUES
(2, 'Структура HTML-документа', 'HTML — мова розмітки, яка описує структуру веб-сторінки. Документ складається з елементів head і body.
Семантичні теги HTML5 (header, nav, main, section, footer) роблять код зрозумілішим для браузерів і пошукових систем.', '', 15, 1),
(2, 'Основи CSS', 'CSS відповідає за зовнішній вигляд сторінки. Стилі задаються через селектори, властивості та значення.
Стилі краще підключати окремим файлом через тег link, щоб відокремити оформлення від структури.', '', 20, 2),
(2, 'Flexbox і Grid', 'Flexbox зручний для вирівнювання елементів в один рядок або стовпчик.
CSS Grid дозволяє будувати двовимірні сітки з рядками та колонками, наприклад галерею карток.', '', 30, 3),
(2, 'Адаптивна верстка', 'Медіазапити @media дозволяють змінювати стилі залежно від ширини екрана.
Підхід mobile first передбачає, що спочатку верстається мобільна версія, а потім додаються стилі для більших екранів.', '', 25, 4);

INSERT INTO courses (title, category_id, short_description, description, teacher, level, duration_hours, price, image, created_at) VALUES
('JavaScript: інтерактивні сайти', 1, 'DOM, події та робота з даними в браузері.', 'Курс навчить оживляти сторінки: обробляти події, змінювати DOM, перевіряти форми та отримувати дані з сервера за допомогою fetch.', 'Олександр Коваленко', 'Середній', 20, 1500, 'js.svg', '2026-10-12 10:00:00');
INSERT INTO lessons (course_id, title, content, video_url, duration_min, position) VALUES
(3, 'Змінні, функції та масиви', 'У JavaScript змінні оголошують через let і const. Функції можна записувати як звичайні або стрілкові.
Масиви мають зручні методи map, filter та forEach для обробки даних.', '', 20, 1),
(3, 'Робота з DOM', 'DOM — це деревоподібне представлення сторінки, з яким працює JavaScript.
Методи querySelector і querySelectorAll дозволяють знайти елементи, а classList — змінювати їхні класи.', '', 25, 2),
(3, 'Події', 'Метод addEventListener призначає обробник події: click, input, submit тощо.
Об''єкт події містить інформацію про те, що сталося, а preventDefault() скасовує стандартну дію браузера.', '', 20, 3),
(3, 'Запити до сервера: fetch', 'Функція fetch надсилає HTTP-запити та повертає проміс.
За допомогою async/await асинхронний код читається так само просто, як і звичайний.', '', 30, 4);

INSERT INTO courses (title, category_id, short_description, description, teacher, level, duration_hours, price, image, created_at) VALUES
('UI/UX-дизайн у Figma', 2, 'Проєктування зручних інтерфейсів від прототипу до макета.', 'Ви опануєте Figma, навчитеся проводити дослідження користувачів, створювати вайрфрейми, прототипи та дизайн-системи.', 'Анна Шевченко', 'Початковий', 14, 1800, 'figma.svg', '2026-10-20 10:00:00');
INSERT INTO lessons (course_id, title, content, video_url, duration_min, position) VALUES
(4, 'Знайомство з Figma', 'Figma — онлайн-редактор інтерфейсів, у якому можна працювати командою в реальному часі.
Основні інструменти: фрейми, фігури, текст, компоненти та автолейаут.', '', 15, 1),
(4, 'Дослідження користувачів', 'UX-дизайн починається з розуміння потреб користувачів. Для цього проводять інтерв''ю та опитування.
Результати оформлюють у вигляді персон і карт шляху користувача.', '', 20, 2),
(4, 'Вайрфрейми та прототипи', 'Вайрфрейм — це спрощена схема сторінки без кольорів і зображень.
Прототип у Figma дозволяє з''єднати екрани переходами і протестувати сценарій на користувачах.', '', 25, 3),
(4, 'Дизайн-система', 'Дизайн-система — набір кольорів, шрифтів і компонентів, які повторно використовуються в проєкті.
Вона забезпечує єдиний стиль інтерфейсу та прискорює роботу дизайнера і розробника.', '', 25, 4);

INSERT INTO courses (title, category_id, short_description, description, teacher, level, duration_hours, price, image, created_at) VALUES
('Інтернет-маркетинг з нуля', 3, 'SMM, контекстна реклама та аналітика для малого бізнесу.', 'Практичний курс про просування бізнесу в інтернеті: соціальні мережі, Google Ads, email-розсилки та аналіз результатів.', 'Дмитро Бондар', 'Початковий', 10, 900, 'marketing.svg', '2026-11-02 10:00:00');
INSERT INTO lessons (course_id, title, content, video_url, duration_min, position) VALUES
(5, 'Цільова аудиторія', 'Будь-яка маркетингова кампанія починається з визначення цільової аудиторії.
Опишіть вік, інтереси та проблеми клієнтів, яким допомагає ваш продукт.', '', 15, 1),
(5, 'SMM: соціальні мережі', 'Соціальні мережі дозволяють будувати спільноту навколо бренду.
Складіть контент-план і публікуйте корисні, розважальні та продаючі дописи у пропорції 60/30/10.', '', 20, 2),
(5, 'Контекстна реклама', 'Google Ads показує рекламу людям, які вже шукають ваш продукт.
Важливо правильно підібрати ключові слова та мінус-слова, щоб не витрачати бюджет даремно.', '', 25, 3),
(5, 'Аналітика', 'Google Analytics показує, звідки приходять відвідувачі і що вони роблять на сайті.
Налаштуйте цілі, щоб бачити, які канали реклами приносять заявки.', '', 20, 4);

INSERT INTO courses (title, category_id, short_description, description, teacher, level, duration_hours, price, image, created_at) VALUES
('Англійська для IT', 4, 'Лексика та комунікація для роботи в IT-компанії.', 'Курс допоможе впевнено читати документацію, писати листи та спілкуватися на мітингах англійською мовою.', 'Марія Литвиненко', 'Середній', 24, 2000, 'english.svg', '2026-11-10 10:00:00');
INSERT INTO lessons (course_id, title, content, video_url, duration_min, position) VALUES
(6, 'Технічна лексика', 'Розберемо слова, які щодня зустрічаються в роботі розробника: deploy, merge, release, issue, feature.
Складіть власний словник і повторюйте його за методом інтервальних повторень.', '', 20, 1),
(6, 'Читання документації', 'Документація зазвичай написана простою мовою з повторюваними конструкціями.
Навчіться швидко знаходити розділи Getting Started, API Reference і Examples.', '', 25, 2),
(6, 'Ділове листування', 'Лист має бути коротким і структурованим: привітання, мета, деталі та прохання.
Корисні фрази: Could you please..., I would like to clarify..., Looking forward to your reply.', '', 20, 3),
(6, 'Daily stand-up', 'На щоденному мітингу кожен відповідає на три питання: що зроблено, що буде зроблено і чи є блокери.
Потренуйтеся розповідати про свою роботу за одну хвилину.', '', 20, 4);

INSERT INTO courses (title, category_id, short_description, description, teacher, level, duration_hours, price, image, created_at) VALUES
('Основи підприємництва', 5, 'Як запустити власну справу: від ідеї до перших продажів.', 'Курс розповідає, як перевірити бізнес-ідею, порахувати економіку, зареєструвати ФОП і знайти перших клієнтів.', 'Дмитро Бондар', 'Початковий', 8, 0, 'business.svg', '2026-11-18 10:00:00');
INSERT INTO lessons (course_id, title, content, video_url, duration_min, position) VALUES
(7, 'Перевірка бізнес-ідеї', 'Перш ніж вкладати гроші, перевірте, чи потрібен продукт людям.
Проведіть інтерв''ю з потенційними клієнтами та запустіть простий лендинг для збору заявок.', '', 20, 1),
(7, 'Юніт-економіка', 'Юніт-економіка показує, скільки ви заробляєте з одного клієнта.
Порівняйте вартість залучення клієнта з прибутком, який він приносить.', '', 25, 2),
(7, 'Реєстрація ФОП', 'В Україні зареєструвати ФОП можна онлайн через портал «Дія».
Оберіть групу єдиного податку та відповідні види діяльності за КВЕД.', '', 15, 3),
(7, 'Перші продажі', 'Перших клієнтів найпростіше знайти серед знайомих і в профільних спільнотах.
Збирайте відгуки, щоб покращувати продукт і будувати довіру.', '', 20, 4);

INSERT INTO courses (title, category_id, short_description, description, teacher, level, duration_hours, price, image, created_at) VALUES
('Мобільна фотографія', 6, 'Як знімати якісні фото на смартфон та обробляти їх.', 'Ви навчитеся будувати композицію, працювати зі світлом і обробляти фотографії у мобільних редакторах.', 'Анна Шевченко', 'Початковий', 6, 600, 'photo.svg', '2026-11-25 10:00:00');
INSERT INTO lessons (course_id, title, content, video_url, duration_min, position) VALUES
(8, 'Композиція кадру', 'Правило третин допомагає зробити кадр гармонійним: розміщуйте головний об''єкт на перетині ліній сітки.
Увімкніть сітку в налаштуваннях камери смартфона.', '', 15, 1),
(8, 'Робота зі світлом', 'Найкраще світло для зйомки — м''яке денне, наприклад у похмуру погоду або біля вікна.
Уникайте прямого полуденного сонця, яке дає різкі тіні.', '', 20, 2),
(8, 'Обробка фото', 'Для обробки використовуйте безкоштовні застосунки Snapseed або Lightroom Mobile.
Починайте з корекції експозиції та балансу білого, а фільтри застосовуйте в останню чергу.', '', 20, 3);

INSERT INTO enrollments (user_id, course_id, enrolled_at) VALUES
(2, 1, '2026-12-01 12:00:00'),
(2, 2, '2026-12-02 12:00:00'),
(2, 4, '2026-12-03 12:00:00'),
(3, 1, '2026-12-04 12:00:00'),
(3, 3, '2026-12-05 12:00:00'),
(3, 5, '2026-12-06 12:00:00'),
(4, 1, '2026-12-07 12:00:00'),
(4, 4, '2026-12-08 12:00:00'),
(4, 6, '2026-12-09 12:00:00'),
(2, 8, '2026-12-10 12:00:00');

INSERT INTO lesson_progress (user_id, lesson_id) VALUES
(2, 1),
(2, 2),
(2, 3),
(2, 6),
(2, 7),
(2, 8),
(2, 9),
(3, 1),
(3, 2),
(3, 3),
(3, 4),
(3, 5),
(3, 10),
(4, 1),
(4, 2),
(4, 14),
(4, 15);

INSERT INTO reviews (course_id, user_id, rating, text, created_at) VALUES
(1, 2, 5, 'Дуже зрозуміле пояснення, за тиждень написала першу гру!', '2026-12-10 18:00:00'),
(1, 3, 5, 'Найкращий курс для старту в програмуванні.', '2026-12-11 18:00:00'),
(2, 2, 4, 'Корисно, але хотілося б більше практичних завдань.', '2026-12-12 18:00:00'),
(4, 4, 5, 'Після курсу зробила перший макет для замовника.', '2026-12-13 18:00:00'),
(3, 3, 4, 'Добре пояснено DOM та події.', '2026-12-14 18:00:00'),
(6, 4, 5, 'Нарешті не боюся мітингів англійською.', '2026-12-15 18:00:00');
