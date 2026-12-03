import os
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from flask import Flask, request, jsonify, render_template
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


if __name__ == "__main__":
    app.run(debug=True)
