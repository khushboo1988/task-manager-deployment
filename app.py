from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_bcrypt import Bcrypt
from pymongo import MongoClient
from pymongo.server_api import ServerApi
from bson import ObjectId
from datetime import datetime, date, timedelta
from dotenv import load_dotenv
from functools import wraps
import os

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "taskmaster-secret-2026")
bcrypt = Bcrypt(app)
client    = MongoClient(os.getenv("MONGO_URI"), server_api=ServerApi('1'))

# ✅ Sirf ek baar — ServerApi ke saath
db        = client[os.getenv("MONGO_DB", "taskmaster")]
users_col = db["users"]
tasks_col = db["tasks"]
# ── helpers ────────────────────────────────────────────────────────────────────

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated

def get_notifications(user_id):
    today    = date.today()
    tomorrow = today + timedelta(days=1)
    notes    = []
    for t in tasks_col.find({"user_id": user_id, "status": {"$ne": "done"}}):
        due = t.get("due_date")
        if not due:
            continue
        if isinstance(due, datetime):
            due = due.date()
        elif isinstance(due, str) and due:
            try: due = datetime.strptime(due, "%Y-%m-%d").date()
            except: continue
        else:
            continue
        if due < today:
            notes.append({"type":"danger","icon":"🔴",
                "message":f"OVERDUE: <strong>{t['title']}</strong> was due {due.strftime('%d %b %Y')}"})
        elif due == today:
            notes.append({"type":"warning","icon":"🟡",
                "message":f"DUE TODAY: <strong>{t['title']}</strong>"})
        elif due == tomorrow:
            notes.append({"type":"info","icon":"🔵",
                "message":f"DUE TOMORROW: <strong>{t['title']}</strong>"})
    return notes

@app.context_processor
def inject_now():
    return {"now_hour": datetime.now().hour}

# ── auth ───────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return redirect(url_for("dashboard") if "user_id" in session else url_for("login"))

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "POST":
        name  = request.form.get("name","").strip()
        email = request.form.get("email","").strip().lower()
        pw    = request.form.get("password","")
        if not name or not email or not pw:
            flash("All fields required","error"); return render_template("register.html")
        if users_col.find_one({"email":email}):
            flash("Email already registered","error"); return render_template("register.html")
        uid = users_col.insert_one({
            "name":name,"email":email,
            "password":bcrypt.generate_password_hash(pw).decode(),
            "created_at":datetime.utcnow()
        }).inserted_id
        session["user_id"] = str(uid); session["name"] = name
        return redirect(url_for("dashboard"))
    return render_template("register.html")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email","").strip().lower()
        pw    = request.form.get("password","")
        user  = users_col.find_one({"email":email})
        if user and bcrypt.check_password_hash(user["password"], pw):
            session["user_id"] = str(user["_id"]); session["name"] = user["name"]
            return redirect(url_for("dashboard"))
        flash("Invalid email or password","error")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear(); return redirect(url_for("login"))

# ── dashboard ──────────────────────────────────────────────────────────────────

@app.route("/dashboard")
@login_required
def dashboard():
    uid   = session["user_id"]
    tasks = list(tasks_col.find({"user_id":uid}))
    stats = {
        "total":       len(tasks),
        "pending":     sum(1 for t in tasks if t["status"]=="pending"),
        "in_progress": sum(1 for t in tasks if t["status"]=="in_progress"),
        "done":        sum(1 for t in tasks if t["status"]=="done"),
        "high":        sum(1 for t in tasks if t.get("priority")=="high" and t["status"]!="done"),
    }
    return render_template("dashboard.html", stats=stats,
                           notifications=get_notifications(uid), name=session["name"])

# ── tasks ──────────────────────────────────────────────────────────────────────

@app.route("/tasks")
@login_required
def tasks():
    uid      = session["user_id"]
    status   = request.args.get("status","all")
    priority = request.args.get("priority","all")
    query    = {"user_id":uid}
    if status   != "all": query["status"]   = status
    if priority != "all": query["priority"] = priority
    task_list = list(tasks_col.find(query).sort("created_at",-1))
    return render_template("tasks.html", tasks=task_list,
                           notifications=get_notifications(uid),
                           status_filter=status, priority_filter=priority,
                           today=date.today().isoformat())

@app.route("/tasks/create", methods=["POST"])
@login_required
def create_task():
    title = request.form.get("title","").strip()
    if not title:
        flash("Title required","error"); return redirect(url_for("tasks"))
    tasks_col.insert_one({
        "user_id":     session["user_id"],
        "title":       title,
        "description": request.form.get("description","").strip(),
        "priority":    request.form.get("priority","medium"),
        "status":      "pending",
        "due_date":    request.form.get("due_date",""),
        "created_at":  datetime.utcnow(),
        "updated_at":  datetime.utcnow(),
    })
    flash("Task created!","success"); return redirect(url_for("tasks"))

@app.route("/tasks/update/<task_id>", methods=["POST"])
@login_required
def update_task(task_id):
    tasks_col.update_one(
        {"_id":ObjectId(task_id),"user_id":session["user_id"]},
        {"$set":{
            "title":       request.form.get("title","").strip(),
            "description": request.form.get("description","").strip(),
            "priority":    request.form.get("priority","medium"),
            "status":      request.form.get("status","pending"),
            "due_date":    request.form.get("due_date",""),
            "updated_at":  datetime.utcnow(),
        }}
    )
    flash("Task updated!","success"); return redirect(url_for("tasks"))

@app.route("/tasks/delete/<task_id>", methods=["POST"])
@login_required
def delete_task(task_id):
    tasks_col.delete_one({"_id":ObjectId(task_id),"user_id":session["user_id"]})
    flash("Task deleted","info"); return redirect(url_for("tasks"))

@app.route("/tasks/status/<task_id>", methods=["POST"])
@login_required
def quick_status(task_id):
    tasks_col.update_one(
        {"_id":ObjectId(task_id),"user_id":session["user_id"]},
        {"$set":{"status":request.form.get("status"),"updated_at":datetime.utcnow()}}
    )
    return redirect(url_for("tasks"))

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
