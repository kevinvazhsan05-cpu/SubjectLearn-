"""Security and feature checks. Run: python test.py"""
import json, os, tempfile, threading, urllib.request as U, urllib.error
os.environ.update(DB_PATH=os.path.join(tempfile.mkdtemp(), "t.db"), DEMO_PASSWORD="Test-pass-123")
import server
server.init()
s = server.ThreadingHTTPServer(("127.0.0.1", 0), server.App); threading.Thread(target=s.serve_forever, daemon=True).start()
server.App.log_message = lambda *a: None

def call(path, data=None, cookie="", header=True):
    h = {"Cookie": cookie, **({"X-Requested-With": "SubjectLearn"} if header else {})}
    req = U.Request(f"http://127.0.0.1:{s.server_port}{path}", None if data is None else json.dumps(data).encode(), h)
    try: r = U.urlopen(req)
    except urllib.error.HTTPError as e: r = e
    raw = r.read()
    return r.status, (json.loads(raw) if "json" in r.headers["Content-Type"] else raw), r.headers.get("Set-Cookie", "").split(";")[0]

def login(email): return call("/api/login", {"email": email, "password": "Test-pass-123"})[2]
student, admin = login("nanda@subjectlearn.edu"), login("jyothi@subjectlearn.edu")
q = {"subject": server.SEED["subjects"][0], "title": "Test question", "body": "Test body", "tags": "a,b"}
checks = {
  "page loads": call("/")[0] == 200,
  "script loads": call("/api.js")[0] == 200,
  "database file not downloadable": call("/subjectlearn.db")[0] == 404,
  "guest cannot post": call("/api/questions", q)[0] == 401,
  "guest sees demo accounts only": len(call("/api/state")[1]["users"]) == 4,
  "CSRF blocked": call("/api/questions", q, student, header=False)[0] == 403,
  "student can post": call("/api/questions", q, student)[0] == 200,
  "another account sees the shared question": any(x["title"] == "Test question" for x in call("/api/state", cookie=login("kevin@subjectlearn.edu"))[1]["questions"]),
  "like works": call("/api/like", {"target": "q1"}, student)[0] == 200,
  "rating works": call("/api/rate", {"answerId": "a1", "stars": 4}, student)[0] == 200,
  "bad rating rejected": call("/api/rate", {"answerId": "a1", "stars": 9}, student)[0] == 400,
  "answer works": call("/api/answers", {"questionId": "q3", "body": "An answer"}, student)[0] == 200,
  "student cannot accept others": call("/api/accept", {"answerId": "a1"}, student)[0] == 403,
  "admin can accept": call("/api/accept", {"answerId": "a2"}, admin)[0] == 200,
  "student cannot delete": call("/api/delete", {"questionId": "q1"}, student)[0] == 403,
  "admin can delete": call("/api/delete", {"questionId": "q1"}, admin)[0] == 200,
  "SQL injection login fails": call("/api/login", {"email": "' OR 1=1 --", "password": "x"})[0] == 401,
  "register cannot choose Admin": call("/api/register", {"name": "Eve", "email": "e@x.com", "password": "longpassword", "role": "Admin"})[1]["users"][-1]["role"] == "Student",
  "logout ends session": call("/api/logout", {}, student)[0] == 200 and call("/api/questions", q, student)[0] == 401,
  "reset works": call("/api/reset", {}, admin)[0] == 200,
}
for name, ok in checks.items(): print("PASS" if ok else "FAIL", name)
s.shutdown(); raise SystemExit(0 if all(checks.values()) else 1)
