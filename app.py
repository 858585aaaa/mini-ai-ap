import os
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from flask import Flask, request, jsonify, render_template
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


@app.route("/ask", methods=["POST"])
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


if __name__ == "__main__":
    app.run(debug=True)
