# SubjectLearn — shared online student Q&A

## What changed
- All signed-in users read the same questions and answers from the server database.
- The question feed refreshes automatically every 20 seconds while it is open.
- The server listens on `0.0.0.0` and uses the hosting provider's `PORT`.
- `/health` is available for hosting health checks.
- Public deployment disables seeded demo accounts.
- `render.yaml` describes a Render web service with a persistent disk for SQLite.

## Run locally (Windows / Ubuntu / macOS)
1. Install Python 3.9 or newer.
2. Open a terminal in this folder.
3. Run `python server.py` (on some Ubuntu systems use `python3 server.py`).
4. Open `http://127.0.0.1:8000`.

A fresh local database creates demo accounts and prints their one-time passwords in the terminal. Existing `subjectlearn.db` files keep their current users and data.

## Publish on the Internet with Render
1. Create a GitHub account and a **private** repository.
2. Upload the contents of this folder to that repository. Do **not** upload `subjectlearn.db` or real user data. The `.gitignore` excludes the database.
3. Sign in to Render and choose **New + → Blueprint**. Connect the repository containing `render.yaml`.
4. Review and create the service. The included configuration uses a paid Starter web service and a 1 GB persistent disk; persistent disks are not available on Render's free web services.
5. Wait for deployment. Render will provide an HTTPS address such as `https://your-service.onrender.com`. Share that address with students.
6. Register separate accounts from the website. All registered users will see the shared question feed.

## Important deployment notes
- Keep the persistent disk mounted at `/var/data`; the database path is `/var/data/subjectlearn.db`. Do not remove the disk or change the path casually.
- `ALLOW_DEMO_DATA=0` prevents demo accounts from being created on a fresh public database.
- `SECURE_COOKIE=1` enables the Secure session cookie flag for HTTPS.
- Back up the persistent database regularly. A disk is persistence, not a backup.
- The built-in Python HTTP server is suitable for a small college project/demo. For a larger public service, move to a production WSGI server and a managed database such as PostgreSQL.
- The current Admin moderation account is not automatically created on a fresh public deployment. Register a normal account first; admin provisioning should be done securely by the project owner before moderation features are needed.

## Files
- `server.py` — Python API and authentication
- `subjectlearn.db` — local SQLite database (not for public Git upload)
- `seed.json` — subjects and local demo content
- `public/` — website files
- `test.py` — automated checks
- `render.yaml` — Render deployment configuration
