import time
import random
import socket
import os
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from flask import Flask, request, jsonify, render_template, render_template_string
import re
import firebase_admin
from firebase_admin import auth, credentials, firestore
from functools import wraps
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

GEMINI_API_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "gemini-3.5-flash-lite:generateContent"
)

PRIMARY_MODEL = "gemini-3.5-flash-lite"
BACKUP_MODEL = "gemini-3.8-flash"

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

RETRYABLE_ERRORS = {408, 429, 500, 502, 503, 504}


def call_gemini_model(model, payload):
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is missing")

    url = (
        "https://generativelanguage.googleapis.com/"
        f"v1beta/models/{model}:generateContent"
    )

    req = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": GEMINI_API_KEY
        },
        method="POST"
    )

    with urlopen(req, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))

def generate_ai_response(payload):

    models = [
        (PRIMARY_MODEL, 3),
        (BACKUP_MODEL, 2)
    ]

    last_error = None

    for model, max_attempts in models:

        for attempt in range(max_attempts):

            try:
                print(f"Trying AI model: {model}")

                result = call_gemini_model(model, payload)

                print(f"AI response successful: {model}")

                return result

            except HTTPError as error:

                last_error = error

                if error.code not in RETRYABLE_ERRORS:
                    raise RuntimeError(
                        f"Gemini API error {error.code}: "
                        f"{error.read().decode('utf-8', errors='replace')}"
                    )

                print(
                    f"{model} HTTP {error.code}, "
                    f"attempt {attempt + 1}/{max_attempts}"
                )

            except (URLError, TimeoutError, socket.timeout) as error:

                last_error = error
                print(f"{model} connection error: {error}")

            if attempt < max_attempts - 1:
                delay = min(2 ** (attempt + 1), 8)
                delay += random.uniform(0, 0.5)
                time.sleep(delay)

        print(f"Switching from {model}...")

    raise RuntimeError(
        f"All AI models failed. Last error: {last_error}"
    )

@app.route("/")
def home():
    return render_template("index.html")




def firebase_admin_app():
    if firebase_admin._apps:
        return firebase_admin.get_app()
    raw = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")
    if not raw:
        raise RuntimeError("FIREBASE_SERVICE_ACCOUNT_JSON is missing in Render Environment.")
    try:
        info = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("FIREBASE_SERVICE_ACCOUNT_JSON is not valid JSON.") from exc
    return firebase_admin.initialize_app(credentials.Certificate(info))


def require_user(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return jsonify({"error": "Please sign in first."}), 401
        token = auth_header.split(" ", 1)[1].strip()
        try:
            firebase_admin_app()
            request.user_claims = auth.verify_id_token(token)
        except RuntimeError as exc:
            return jsonify({"error": str(exc)}), 503
        except Exception:
            return jsonify({"error": "Your sign-in session expired. Please sign in again."}), 401
        return fn(*args, **kwargs)
    return wrapper


def user_chats(uid):
    firebase_admin_app()
    return firestore.client().collection("users").document(uid).collection("chats")


@app.route("/api/chats", methods=["GET"])
@require_user
def get_chats():
    try:
        docs = user_chats(request.user_claims["uid"]).stream()
        result = []
        for doc in docs:
            data = doc.to_dict() or {}
            updated = data.get("updatedAt", "")
            if hasattr(updated, "isoformat"):
                updated = updated.isoformat()
            result.append({
                "id": doc.id,
                "title": data.get("title", "New conversation"),
                "messages": data.get("messages", []),
                "updatedAt": updated
            })
        result.sort(key=lambda item: str(item["updatedAt"]), reverse=True)
        return jsonify({"chats": result})
    except Exception:
        app.logger.exception("Loading chat history failed")
        return jsonify({"error": "Unable to load cloud chat history."}), 500


@app.route("/api/chats", methods=["POST"])
@require_user
def put_chat():
    data = request.get_json(silent=True) or {}
    chat_id = str(data.get("id", ""))
    title = str(data.get("title", "New conversation"))[:120]
    messages = data.get("messages")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", chat_id):
        return jsonify({"error": "Invalid chat ID."}), 400
    if not isinstance(messages, list) or len(messages) > 100:
        return jsonify({"error": "A chat can contain up to 100 messages."}), 400
    safe_messages = []
    for message in messages:
        if not isinstance(message, dict):
            return jsonify({"error": "Invalid message format."}), 400
        sender, text = message.get("sender"), message.get("text")
        if sender not in ("user", "ai") or not isinstance(text, str) or len(text) > 10000:
            return jsonify({"error": "Invalid message content."}), 400
        safe_messages.append({"sender": sender, "text": text})
    try:
        ref = user_chats(request.user_claims["uid"]).document(chat_id)
        old = ref.get()
        values = {
            "title": title or "New conversation",
            "messages": safe_messages,
            "updatedAt": firestore.SERVER_TIMESTAMP
        }
        if not old.exists:
            values["createdAt"] = firestore.SERVER_TIMESTAMP
        ref.set(values, merge=True)
        return jsonify({"ok": True})
    except Exception:
        app.logger.exception("Saving chat failed")
        return jsonify({"error": "Unable to save cloud chat history."}), 500


@app.route("/api/chats/<chat_id>", methods=["DELETE"])
@require_user
def remove_chat(chat_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", chat_id):
        return jsonify({"error": "Invalid chat ID."}), 400
    try:
        user_chats(request.user_claims["uid"]).document(chat_id).delete()
        return jsonify({"ok": True})
    except Exception:
        app.logger.exception("Deleting chat failed")
        return jsonify({"error": "Unable to delete this chat."}), 500


@app.route("/api/chats", methods=["DELETE"])
@require_user
def remove_all_chats():
    try:
        docs = list(user_chats(request.user_claims["uid"]).stream())
        db = firestore.client()
        for offset in range(0, len(docs), 400):
            batch = db.batch()
            for doc in docs[offset:offset + 400]:
                batch.delete(doc.reference)
            batch.commit()
        return jsonify({"ok": True})
    except Exception:
        app.logger.exception("Clearing chat history failed")
        return jsonify({"error": "Unable to clear cloud chat history."}), 500


@app.route("/ask", methods=["POST"])
@require_user
def ask():
    try:
        data = request.get_json()

        user_message = data.get("message", "").strip()

        if not user_message:
            return jsonify({
                "error": "Message is empty"
            }), 400

        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            return jsonify({"error": "GEMINI_API_KEY is not configured"}), 500

        payload = json.dumps({
            "contents": [{"parts": [{"text": user_message}]}]
        }).encode("utf-8")
        api_request = Request(
            f"{GEMINI_API_URL}?key={api_key}",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(api_request, timeout=30) as api_response:
            response_data = json.loads(api_response.read().decode("utf-8"))
        answer = response_data["candidates"][0]["content"]["parts"][0]["text"]

        return jsonify({
            "answer": answer
        })

    except HTTPError as e:
        return jsonify({"error": e.read().decode("utf-8", errors="replace")}), e.code
    except URLError as e:
        return jsonify({"error": str(e.reason)}), 502
    except Exception as e:
        return jsonify({
            "error": str(e)
        }), 500

@app.route("/admin/api/users", methods=["GET"])
@require_user
def admin_users():

    admin_uid = os.environ.get("ADMIN_UID")

    # Only owner can access
    if not admin_uid or request.user_claims.get("uid") != admin_uid:
        return jsonify({"error": "Access denied"}), 403

    try:
        firebase_admin_app()
        db = firestore.client()

        users = []
        total_questions = 0

        for user in auth.list_users().iterate_all():

            usage_doc = db.collection("user_usage").document(
                user.uid
            ).get()

            usage = usage_doc.to_dict() if usage_doc.exists else {}

            questions = int(usage.get("total_questions", 0))
            total_questions += questions

            users.append({
                "uid": user.uid,
                "name": user.display_name or "No Name",
                "email": user.email or "No Email",
                "provider": (
                    user.provider_data[0].provider_id
                    if user.provider_data else "Unknown"
                ),
                "created": user.user_metadata.creation_timestamp,
                "last_login": user.user_metadata.last_sign_in_timestamp,
                "total_questions": questions,
                "last_question_at": (
                    usage.get("last_question_at").isoformat()
                    if usage.get("last_question_at") else None
                )
            })

        return jsonify({
            "total_users": len(users),
            "total_questions": total_questions,
            "users": users
        })

    except Exception:
        app.logger.exception("Admin users API failed")
        return jsonify({
            "error": "Could not load users"
        }), 500

@app.route("/admin")
def admin_dashboard():
    return render_template_string("""
    <!DOCTYPE html>
    <html>
    <head>
        <title>MD AI Admin Dashboard</title>
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <script src="https://www.gstatic.com/firebasejs/10.14.1/firebase-app-compat.js"></script>
        <script src="https://www.gstatic.com/firebasejs/10.14.1/firebase-auth-compat.js"></script>
        <style>
            body {
                background:#101522;
                color:white;
                font-family:Arial;
                padding:25px;
            }
            h1 {color:#55d6c2}
            .card {
                background:#252f42;
                padding:20px;
                margin:12px 0;
                border-radius:12px;
            }
            table {
                width:100%;
                border-collapse:collapse;
                min-width:650px;
            }
            td,th {
                padding:12px;
                border-bottom:1px solid #455168;
                text-align:left;
            }
            th {color:#55d6c2}
            .wrap {overflow-x:auto}
            button {
                padding:12px;
                background:#55d6c2;
                border:0;
                border-radius:8px;
                cursor:pointer;
            }
        </style>
    </head>
    <body>
        <h1>🤖 MD AI Admin Dashboard</h1>
        <p id="status">Checking login...</p>

        <div class="card">
            Total Users: <h2 id="totalUsers">0</h2>
        </div>

        <div class="card">
            Total Questions: <h2 id="totalQuestions">0</h2>
        </div>

        <button onclick="loadUsers()">Refresh Users</button>

        <div class="card wrap">
            <table>
                <thead>
                    <tr>
                        <th>Name</th>
                        <th>Email</th>
                        <th>Provider</th>
                        <th>Created</th>
                        <th>Last Login</th>
                        <th>Questions</th>
                    </tr>
                </thead>
                <tbody id="users"></tbody>
            </table>
        </div>

        <script>
       const firebaseConfig = {
  apiKey: "AIzaSyAMQ0EtElKzoiCCbcrPnX8WY-9D3iH-y4U",
  authDomain: "md-ai-assistant-d5cf0.firebaseapp.com",
  projectId: "md-ai-assistant-d5cf0",
  storageBucket: "md-ai-assistant-d5cf0.firebasestorage.app",
  messagingSenderId: "396665012579",
  appId: "1:396665012579:web:ea88fcd75a1ca75f745356"
};

        firebase.initializeApp(firebaseConfig);
        const auth = firebase.auth();

        async function loadUsers() {
            const user = auth.currentUser;
            if (!user) return;

            document.getElementById("status").textContent =
                "Loading users...";

            try {
                const token = await user.getIdToken(true);

                const response = await fetch("/admin/api/users", {
                    headers: {
                        "Authorization": "Bearer " + token
                    }
                });

                const data = await response.json();

                if (!response.ok) {
                    throw new Error(data.error || "Access denied");
                }

                document.getElementById("totalUsers").textContent =
                    data.total_users;

                document.getElementById("totalQuestions").textContent =
                    data.total_questions;

                const tbody = document.getElementById("users");
                tbody.replaceChildren();

                data.users.forEach(u => {
                    const tr = document.createElement("tr");

                    [
                        u.name,
                        u.email,
                        u.provider,
                        u.created ? new Date(u.created).toLocaleString() : "N/A",
                        u.last_login ? new Date(u.last_login).toLocaleString() : "N/A",
                        u.total_questions
                    ].forEach(value => {
                        const td = document.createElement("td");
                        td.textContent = value ?? "N/A";
                        tr.appendChild(td);
                    });

                    tbody.appendChild(tr);
                });

                document.getElementById("status").textContent =
                    "Admin Dashboard Connected!";
            } catch (error) {
                document.getElementById("status").textContent =
                    error.message;
            }
        }

        auth.onAuthStateChanged(user => {
            if (user) loadUsers();
            else document.getElementById("status").textContent =
                "Please login first on MD AI Assistant.";
        });
        </script>
    </body>
    </html>
    """)

if __name__ == "__main__":
    app.run(debug=True)
