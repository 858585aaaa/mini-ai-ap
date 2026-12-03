# MD AI Assistant — Personal Dashboard + Cloud Chat History

This package adds:
- Google sign-in
- Phone number sign-in with SMS OTP
- Profile card with provider name, email/phone and profile photo
- Personal chat history stored in Cloud Firestore
- Chat history loads on another phone/laptop when the same account signs in
- Flask backend verifies Firebase ID tokens and scopes chats by verified Firebase UID

## 1. Firebase Authentication

In Firebase Console:
1. Create/select a Firebase project.
2. Authentication → Sign-in method: enable Google and Phone.
3. Authentication → Settings → Authorized domains: add your Render hostname (for example `mini-ai-ap.onrender.com`) and any custom domain.
4. Project settings → General → Your apps → register a Web App.
5. Copy its config into `firebaseConfig` near the top of the module script in `templates/index.html`.

Replace:
- `PASTE_FIREBASE_WEB_API_KEY`
- `PASTE_PROJECT_ID` in `authDomain`
- `PASTE_PROJECT_ID` in `projectId`
- `PASTE_FIREBASE_APP_ID`

## 2. Create Firestore

1. Firebase Console → Build → Firestore Database → Create database.
2. Choose a region and finish setup.
3. This app accesses Firestore only from Flask using Firebase Admin SDK. Browser code does not directly access Firestore.
4. Do not expose the service-account JSON in the frontend or repository.

## 3. Render Environment Variables

Render → your service → Environment:
- `GEMINI_API_KEY` = your Gemini API key
- `FIREBASE_SERVICE_ACCOUNT_JSON` = complete Firebase service-account JSON (one-line valid JSON)

To get the service account:
Firebase Console → Project settings → Service accounts → Generate new private key.
Paste the complete JSON into the Render variable value. Keep it secret.

## 4. Deploy files

Replace:
- `app.py`
- `requirements.txt`
- `templates/index.html`

The ZIP contains `templates/index.html` because Flask's `render_template("index.html")` expects it inside the `templates` folder.

Render:
Build command: `pip install -r requirements.txt`
Start command: `gunicorn app:app`

Set environment variables before redeploying.

## 5. User data behavior

Chats are stored under `users/{Firebase UID}/chats/{chat ID}`. The backend uses the UID from a verified Firebase token, not a UID sent by the browser. Users cannot request another user's chat path through these endpoints.

Chat history is capped at 100 messages per conversation in this starter. The profile details come from the user's Google or Phone sign-in provider. Phone-only accounts may not have a profile photo or display name.

## 6. Important cost and security notes

- Firebase Phone Auth sends SMS and is subject to quotas, abuse prevention, and possible charges. It is not guaranteed unlimited or free.
- Gemini API quotas and model availability still apply.
- Add per-user rate limiting and usage quotas before public promotion to protect your Gemini API quota and costs.
- The existing Gemini model URL is retained from your current app.py; verify that model is enabled for your Gemini API key. If Gemini returns 404, choose a model from Google's current ListModels response.
