import os
import base64
import sqlite3
import random
from datetime import datetime
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, session

app = Flask(__name__)
app.secret_key = "mla_portal_secret_key_change_in_prod"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_NAME = os.path.join(BASE_DIR, "mla_portal.db")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Demo MLA Team credentials
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "mla123"

CATEGORIES = [
    "Street Light Issue",
    "Drainage Issue",
    "Waterlogging Issue",
    "Security Issue",
    "Road / Pothole",
    "Garbage / Sanitation",
]


def get_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS issues (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id TEXT UNIQUE NOT NULL,
            citizen_name TEXT NOT NULL,
            phone TEXT NOT NULL,
            locality TEXT NOT NULL,
            category TEXT NOT NULL,
            description TEXT NOT NULL,
            image_filename TEXT,
            status TEXT DEFAULT 'Pending',
            assigned_to TEXT DEFAULT 'Unassigned',
            remarks TEXT DEFAULT 'Awaiting review by MLA Office.',
            upvotes INTEGER DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)

    # Safely add image_filename if migrating an older database
    try:
        conn.execute("ALTER TABLE issues ADD COLUMN image_filename TEXT")
    except sqlite3.OperationalError:
        pass

    # Seed demo records on first run
    count = conn.execute("SELECT COUNT(*) FROM issues").fetchone()[0]
    if count == 0:
        now = datetime.now().strftime("%d %b %Y, %I:%M %p")
        samples = [
            ("MLA-1001", "Rohan Sharma", "9876543210", "Sector 15, Main Market", "Street Light Issue",
             "4 street lights have been non-functional for a week near the park gate.", "In Progress",
             "Electrical Dept - Suresh K.", "Line inspection completed; replacement bulbs dispatched.", 12, now, now),
            ("MLA-1002", "Priya Verma", "9876501234", "Block C, Lane 4", "Waterlogging Issue",
             "Heavy waterlogging after light rain blocking school bus entry.", "Pending",
             "Unassigned", "Awaiting review by MLA Office.", 19, now, now),
            ("MLA-1003", "Amit Patel", "9811223344", "Station Road, Ward 7", "Drainage Issue",
             "Open drain overflowing near residential apartments.", "Closed",
             "Sanitation Team - Rajesh M.", "Drain desilted and slab cover replaced on site.", 8, now, now),
        ]
        conn.executemany("""
            INSERT INTO issues (ticket_id, citizen_name, phone, locality, category, description,
                                status, assigned_to, remarks, upvotes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, samples)
    conn.commit()
    conn.close()


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("admin_logged_in"):
            flash("Please log in as MLA Team to access the dashboard.", "warning")
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return decorated


# --- CITIZEN ROUTES ---

@app.route("/")
def index():
    conn = get_db()
    issues = conn.execute("SELECT * FROM issues ORDER BY id DESC LIMIT 10").fetchall()
    stats = {
        "total": conn.execute("SELECT COUNT(*) FROM issues").fetchone()[0],
        "pending": conn.execute("SELECT COUNT(*) FROM issues WHERE status = 'Pending'").fetchone()[0],
        "in_progress": conn.execute("SELECT COUNT(*) FROM issues WHERE status = 'In Progress'").fetchone()[0],
        "closed": conn.execute("SELECT COUNT(*) FROM issues WHERE status = 'Closed'").fetchone()[0],
    }
    conn.close()
    return render_template("index.html", issues=issues, stats=stats, categories=CATEGORIES)


@app.route("/raise", methods=["POST"])
def raise_issue():
    citizen_name = request.form.get("citizen_name", "").strip()
    phone = request.form.get("phone", "").strip()
    locality = request.form.get("locality", "").strip()
    category = request.form.get("category", "").strip()
    description = request.form.get("description", "").strip()

    if not all([citizen_name, phone, locality, category, description]):
        flash("All fields are required to raise an issue.", "danger")
        return redirect(url_for("index"))

    ticket_id = f"MLA-{random.randint(1000, 9999)}"
    now = datetime.now().strftime("%d %b %Y, %I:%M %p")

    conn = get_db()
    while conn.execute("SELECT 1 FROM issues WHERE ticket_id = ?", (ticket_id,)).fetchone():
        ticket_id = f"MLA-{random.randint(1000, 9999)}"

    # Save live camera photo if captured
    image_filename = None
    captured_image = request.form.get("captured_image", "").strip()
    if captured_image and "," in captured_image:
        _, encoded = captured_image.split(",", 1)
        image_filename = f"{ticket_id}_camera.jpg"
        with open(os.path.join(UPLOAD_FOLDER, image_filename), "wb") as f:
            f.write(base64.b64decode(encoded))

    conn.execute("""
        INSERT INTO issues (ticket_id, citizen_name, phone, locality, category, description, image_filename, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (ticket_id, citizen_name, phone, locality, category, description, image_filename, now, now))
    conn.commit()
    conn.close()

    flash(f"Issue submitted successfully! Your Tracking ID is {ticket_id}.", "success")
    return redirect(url_for("track", q=ticket_id))


@app.route("/upvote/<int:issue_id>", methods=["POST"])
def upvote_issue(issue_id):
    conn = get_db()
    conn.execute("UPDATE issues SET upvotes = upvotes + 1 WHERE id = ?", (issue_id,))
    conn.commit()
    conn.close()
    flash("Thank you for supporting this locality issue!", "info")
    return redirect(url_for("index"))


@app.route("/track")
def track():
    query = request.args.get("q", "").strip()
    results = []
    if query:
        conn = get_db()
        results = conn.execute(
            "SELECT * FROM issues WHERE UPPER(ticket_id) = UPPER(?) OR phone = ? ORDER BY id DESC",
            (query, query),
        ).fetchall()
        conn.close()
    return render_template("track.html", query=query, results=results)


# --- MLA TEAM (ADMIN) ROUTES ---

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            session["admin_logged_in"] = True
            flash("Welcome to the MLA Action Dashboard.", "success")
            return redirect(url_for("admin_dashboard"))
        flash("Invalid credentials. Please try again.", "danger")
    return render_template("admin_login.html")


@app.route("/admin/logout")
def admin_logout():
    session.pop("admin_logged_in", None)
    flash("You have been logged out.", "info")
    return redirect(url_for("index"))


@app.route("/admin")
@admin_required
def admin_dashboard():
    status_filter = request.args.get("status", "All")
    category_filter = request.args.get("category", "All")

    sql = "SELECT * FROM issues WHERE 1=1"
    params = []
    if status_filter != "All":
        sql += " AND status = ?"
        params.append(status_filter)
    if category_filter != "All":
        sql += " AND category = ?"
        params.append(category_filter)
    sql += " ORDER BY CASE status WHEN 'Pending' THEN 1 WHEN 'In Progress' THEN 2 ELSE 3 END, upvotes DESC"

    conn = get_db()
    issues = conn.execute(sql, params).fetchall()
    stats = {
        "total": conn.execute("SELECT COUNT(*) FROM issues").fetchone()[0],
        "pending": conn.execute("SELECT COUNT(*) FROM issues WHERE status = 'Pending'").fetchone()[0],
        "in_progress": conn.execute("SELECT COUNT(*) FROM issues WHERE status = 'In Progress'").fetchone()[0],
        "closed": conn.execute("SELECT COUNT(*) FROM issues WHERE status = 'Closed'").fetchone()[0],
    }
    conn.close()
    return render_template(
        "admin_dashboard.html",
        issues=issues,
        stats=stats,
        categories=CATEGORIES,
        status_filter=status_filter,
        category_filter=category_filter,
    )


@app.route("/admin/update/<int:issue_id>", methods=["POST"])
@admin_required
def update_issue(issue_id):
    status = request.form.get("status")
    assigned_to = request.form.get("assigned_to", "").strip() or "MLA Field Team"
    remarks = request.form.get("remarks", "").strip() or "Status updated."
    now = datetime.now().strftime("%d %b %Y, %I:%M %p")

    conn = get_db()
    conn.execute("""
        UPDATE issues
        SET status = ?, assigned_to = ?, remarks = ?, updated_at = ?
        WHERE id = ?
    """, (status, assigned_to, remarks, now, issue_id))
    conn.commit()
    conn.close()

    flash("Ticket updated successfully.", "success")
    return redirect(url_for("admin_dashboard"))


init_db()

if __name__ == "__main__":
    app.run(debug=True)