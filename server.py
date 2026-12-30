"""SubjectLearn backend: Python standard library + SQLite. Run: python server.py"""
import hashlib, hmac, json, os, re, secrets, sqlite3, time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).parent
DB = os.environ.get("DB_PATH", str(ROOT / "subjectlearn.db"))
SEED = json.loads((ROOT / "seed.json").read_text(encoding="utf-8"))
SECURE = os.environ.get("SECURE_COOKIE") == "1"   # set to 1 behind HTTPS
SESSION_SECONDS = 8 * 3600
HITS = {}

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
  pw TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('Student','Teacher','Admin')));
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users ON DELETE CASCADE, expires REAL);
CREATE TABLE IF NOT EXISTS questions(id TEXT PRIMARY KEY, subject TEXT, title TEXT, body TEXT, tags TEXT, author_id TEXT REFERENCES users, created INTEGER);
CREATE TABLE IF NOT EXISTS answers(id TEXT PRIMARY KEY, question_id TEXT REFERENCES questions ON DELETE CASCADE, body TEXT,
  author_id TEXT REFERENCES users, accepted INTEGER DEFAULT 0, created INTEGER);
CREATE TABLE IF NOT EXISTS likes(target TEXT, user_id TEXT REFERENCES users, PRIMARY KEY(target,user_id));
CREATE TABLE IF NOT EXISTS ratings(answer_id TEXT REFERENCES answers ON DELETE CASCADE, user_id TEXT REFERENCES users,
  stars INTEGER CHECK(stars BETWEEN 1 AND 5), PRIMARY KEY(answer_id,user_id));
CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, type TEXT, user_id TEXT, text TEXT, time INTEGER);
"""

class Fail(Exception):
    def __init__(self, msg, code=400): self.msg, self.code = msg, code

def connect():
    c = sqlite3.connect(DB, timeout=10); c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON"); return c

def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 600_000).hex()

def check_pw(pw, stored): return hmac.compare_digest(hash_pw(pw, stored.split("$")[0]), stored)
def new_id(p): return p + secrets.token_hex(8)
def now(): return int(time.time() * 1000)
def digest(t): return hashlib.sha256(t.encode()).hexdigest()

def text(d, key, lo, hi):
    v = d.get(key)
    if not isinstance(v, str) or not lo <= len(v.strip()) <= hi:
        raise Fail(f"{key} must be {lo}-{hi} characters")
    return v.strip()

def log(c, kind, uid, msg): c.execute("INSERT INTO history(type,user_id,text,time) VALUES(?,?,?,?)", (kind, uid, msg, now()))

def seed_content(c):
    for t in ("ratings", "likes", "answers", "questions", "history"): c.execute(f"DELETE FROM {t}")
    for q in SEED["questions"]:
        c.execute("INSERT INTO questions VALUES(?,?,?,?,?,?,?)", (q["id"], q["subject"], q["title"], q["body"], json.dumps(q["tags"]), q["authorId"], q["createdAt"]))
        c.executemany("INSERT INTO likes VALUES(?,?)", [(q["id"], u) for u in q["likes"]])
        for a in q["answers"]:
            c.execute("INSERT INTO answers VALUES(?,?,?,?,?,?)", (a["id"], q["id"], a["body"], a["authorId"], int(a["accepted"]), a["createdAt"]))
            c.executemany("INSERT INTO likes VALUES(?,?)", [(a["id"], u) for u in a["likes"]])
            c.executemany("INSERT INTO ratings VALUES(?,?,?)", [(a["id"], u, s) for u, s in a["ratings"].items()])
    for h in SEED["history"]:
        c.execute("INSERT INTO history(type,user_id,text,time) VALUES(?,?,?,?)", (h["type"], h["userId"], h["text"], h["time"]))

def init():
    c = connect()
    with c:
        c.executescript(SCHEMA)
        if not c.execute("SELECT 1 FROM users").fetchone() and os.environ.get("ALLOW_DEMO_DATA", "1") == "1":
            print("\nDemo accounts (shown only once, note them down):")
            for u in SEED["users"]:
                pw = os.environ.get("DEMO_PASSWORD") or secrets.token_urlsafe(9)
                c.execute("INSERT INTO users VALUES(?,?,?,?,?)", (u["id"], u["name"], u["email"], hash_pw(pw), u["role"]))
                print(f"  {u['role']:8} {u['email']:28} {pw}")
            seed_content(c)
    c.close()

def state(c, me):
    names = {r["id"]: r for r in c.execute("SELECT id,name,role FROM users")}
    likes, ratings = {}, {}
    for r in c.execute("SELECT * FROM likes"): likes.setdefault(r["target"], []).append(r["user_id"])
    for r in c.execute("SELECT * FROM ratings"): ratings.setdefault(r["answer_id"], {})[r["user_id"]] = r["stars"]
    answers = {}
    for a in c.execute("SELECT * FROM answers ORDER BY created"):
        u = names[a["author_id"]]
        answers.setdefault(a["question_id"], []).append(dict(id=a["id"], body=a["body"], authorId=u["id"], authorName=u["name"],
            authorRole=u["role"], likes=likes.get(a["id"], []), ratings=ratings.get(a["id"], {}), accepted=bool(a["accepted"]), createdAt=a["created"]))
    qs = [dict(id=q["id"], subject=q["subject"], title=q["title"], body=q["body"], tags=json.loads(q["tags"]), authorId=q["author_id"],
        authorName=names[q["author_id"]]["name"], likes=likes.get(q["id"], []), createdAt=q["created"], answers=answers.get(q["id"], []))
        for q in c.execute("SELECT * FROM questions ORDER BY created DESC")]
    hist = [dict(id=str(h["id"]), type=h["type"], userId=h["user_id"], userName=names[h["user_id"]]["name"], text=h["text"], time=h["time"])
            for h in c.execute("SELECT * FROM history WHERE type!='auth' ORDER BY time DESC LIMIT 200")] if me else []
    # Email addresses are visible only to their owner and to admins.
    demo = [u["id"] for u in SEED["users"]]
    sql = "SELECT id,name,email,role FROM users"
    if not me or me["role"] != "Admin":
        sql += f" WHERE id IN ({','.join('?' * len(demo))}) OR id=?"
        args = (*demo, me["id"] if me else "")
    else: args = ()
    users = [dict(r) for r in c.execute(sql, args)]
    return dict(users=users, currentUserId=me["id"] if me else None, questions=qs, history=hist)

def row(c, table, id_):
    r = c.execute(f"SELECT * FROM {table} WHERE id=?", (str(id_),)).fetchone()
    if not r: raise Fail("Not found", 404)
    return r

def action(c, path, d, me):
    """All routes below require a signed-in user."""
    uid = me["id"]
    if path == "/api/questions":
        subject = d.get("subject")
        if subject not in SEED["subjects"]: raise Fail("Unknown subject")
        title, body = text(d, "title", 5, 200), text(d, "body", 5, 5000)
        tags = [t.strip()[:30] for t in str(d.get("tags", "")).split(",") if t.strip()][:8]
        c.execute("INSERT INTO questions VALUES(?,?,?,?,?,?,?)", (new_id("q"), subject, title, body, json.dumps(tags), uid, now()))
        log(c, "question", uid, f'Asked: "{title}" ({subject})')
    elif path == "/api/answers":
        q = row(c, "questions", d.get("questionId"))
        c.execute("INSERT INTO answers VALUES(?,?,?,?,0,?)", (new_id("a"), q["id"], text(d, "body", 2, 5000), uid, now()))
        log(c, "answer", uid, f'Answered ({me["role"]}) on "{q["title"]}"')
    elif path == "/api/like":
        t = str(d.get("target"))
        if not c.execute("SELECT 1 FROM questions WHERE id=? UNION SELECT 1 FROM answers WHERE id=?", (t, t)).fetchone(): raise Fail("Not found", 404)
        if not c.execute("DELETE FROM likes WHERE target=? AND user_id=?", (t, uid)).rowcount:
            c.execute("INSERT INTO likes VALUES(?,?)", (t, uid))
    elif path == "/api/rate":
        a, s = row(c, "answers", d.get("answerId")), d.get("stars")
        if type(s) is not int or not 1 <= s <= 5: raise Fail("Rating must be 1-5")
        if a["author_id"] == uid: raise Fail("You cannot rate your own answer", 403)
        c.execute("INSERT OR REPLACE INTO ratings VALUES(?,?,?)", (a["id"], uid, s))
    elif path == "/api/accept":
        a = row(c, "answers", d.get("answerId")); q = row(c, "questions", a["question_id"])
        if me["role"] == "Student" and q["author_id"] != uid: raise Fail("Only the author, a teacher or an admin can accept", 403)
        c.execute("UPDATE answers SET accepted = CASE WHEN id=? THEN 1-accepted ELSE 0 END WHERE question_id=?", (a["id"], q["id"]))
        if not a["accepted"]: log(c, "accepted", uid, f'Accepted an answer on "{q["title"]}"')
    elif path in ("/api/delete", "/api/reset"):
        if me["role"] != "Admin": raise Fail("Admins only", 403)
        if path == "/api/delete":
            q = row(c, "questions", d.get("questionId"))
            c.execute("DELETE FROM likes WHERE target=? OR target IN (SELECT id FROM answers WHERE question_id=?)", (q["id"], q["id"]))
            c.execute("DELETE FROM questions WHERE id=?", (q["id"],))
        else: seed_content(c)
    else: raise Fail("Not found", 404)

class App(BaseHTTPRequestHandler):
    server_version, sys_version = "SubjectLearn", ""
    timeout = 20

    def send(self, code, body, ctype="application/json", cookie=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        for k, v in {"Content-Type": ctype + "; charset=utf-8", "Content-Length": str(len(data)), "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin",
            "Content-Security-Policy": "default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.tailwindcss.com https://cdnjs.cloudflare.com; "
              "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; "
              "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"}.items():
            self.send_header(k, v)
        if cookie is not None:
            age = SESSION_SECONDS if cookie else 0
            self.send_header("Set-Cookie", f"sid={cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age={age}" + ("; Secure" if SECURE else ""))
        self.end_headers(); self.wfile.write(data)

    def token(self):
        m = re.search(r"(?:^|;\s*)sid=([\w-]+)", self.headers.get("Cookie", ""))
        return m.group(1) if m else ""

    def user(self, c):
        return c.execute("SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id WHERE s.token=? AND s.expires>?",
                         (digest(self.token()), time.time())).fetchone()

    def limit(self):
        key = self.client_address[0]
        HITS[key] = [t for t in HITS.get(key, []) if t > time.time() - 300] + [time.time()]
        if len(HITS[key]) > 20: raise Fail("Too many attempts. Wait 5 minutes.", 429)

    def do_GET(self):
        files = {"/": ("index.html", "text/html"), "/api.js": ("api.js", "text/javascript")}
        if self.path in files:
            name, ctype = files[self.path]
            return self.send(200, (ROOT / "public" / name).read_bytes(), ctype)
        if self.path == "/health":
            return self.send(200, {"ok": True})
        if self.path == "/api/state":
            c = connect()
            try: return self.send(200, state(c, self.user(c)))
            finally: c.close()
        self.send(404, {"error": "Not found"})

    def do_POST(self):
        c = connect()
        try:
            # CSRF: a custom header cannot be sent cross-site without CORS permission, which we never give.
            if self.headers.get("X-Requested-With") != "SubjectLearn": raise Fail("Blocked request", 403)
            n = int(self.headers.get("Content-Length") or 0)
            if not 0 <= n <= 20000: raise Fail("Request too large", 413)
            d = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(d, dict): raise Fail("Invalid request")
            cookie = None
            with c:
                if self.path in ("/api/register", "/api/login"):
                    self.limit()
                    email, pw = text(d, "email", 5, 120).lower(), d.get("password")
                    if not isinstance(pw, str) or not 1 <= len(pw) <= 128: raise Fail("Enter a password")
                    if self.path == "/api/register":
                        if len(pw) < 8: raise Fail("Password needs at least 8 characters")
                        if not re.fullmatch(r"[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+", email): raise Fail("Invalid email")
                        uid = new_id("u")
                        try: c.execute("INSERT INTO users VALUES(?,?,?,?,'Student')", (uid, text(d, "name", 2, 60), email, hash_pw(pw)))
                        except sqlite3.IntegrityError: raise Fail("That email is already registered")
                    else:
                        u = c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
                        if not (check_pw(pw, u["pw"]) if u else (hash_pw(pw) and False)): raise Fail("Wrong email or password", 401)
                        uid = u["id"]
                    cookie = secrets.token_urlsafe(32)
                    c.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
                    c.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(cookie), uid, time.time() + SESSION_SECONDS))
                    me = row(c, "users", uid)
                else:
                    me = self.user(c)
                    if self.path == "/api/logout":
                        c.execute("DELETE FROM sessions WHERE token=?", (digest(self.token()),)); me, cookie = None, ""
                    elif not me: raise Fail("Please sign in first", 401)
                    else: action(c, self.path, d, me)
            self.send(200, state(c, me), cookie=cookie)
        except Fail as e: self.send(e.code, {"error": e.msg})
        except (ValueError, UnicodeError): self.send(400, {"error": "Invalid request"})
        finally: c.close()

if __name__ == "__main__":
    init()
    # Bind to all interfaces so a hosting provider can route public HTTPS traffic here.
    host, port = os.environ.get("HOST", "0.0.0.0"), int(os.environ.get("PORT", 8000))
    print(f"SubjectLearn running at http://{host}:{port}")
    ThreadingHTTPServer((host, port), App).serve_forever()
