import os
import hmac
import hashlib
import time
import sqlite3
import threading
from typing import Optional

import requests
from requests.auth import HTTPBasicAuth
from flask import Flask, request, jsonify

from dotenv import load_dotenv
from slack_sdk import WebClient

load_dotenv()

app = Flask(__name__)

SLACK_BOT_TOKEN = os.environ["SLACK_BOT_TOKEN"]
SLACK_SIGNING_SECRET = os.environ["SLACK_SIGNING_SECRET"]
SLACK_CHANNEL_ID = os.environ["SLACK_CHANNEL_ID"]

JIRA_BASE_URL = os.environ["JIRA_BASE_URL"].rstrip("/")
JIRA_EMAIL = os.environ["JIRA_EMAIL"]
JIRA_API_TOKEN = os.environ["JIRA_API_TOKEN"]
JIRA_PROJECT_KEY = os.environ["JIRA_PROJECT_KEY"]
JIRA_ISSUE_TYPE = os.environ["JIRA_ISSUE_TYPE"]

PORT = int(os.environ.get("PORT", "3000"))

slack = WebClient(token=SLACK_BOT_TOKEN)

DB_PATH = os.environ.get("SQLITE_PATH", "events.db")


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS processed_events (
                event_id TEXT PRIMARY KEY,
                created_at INTEGER NOT NULL
            )
        """)
        conn.commit()


def already_processed(event_id: str) -> bool:
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute("SELECT 1 FROM processed_events WHERE event_id = ?", (event_id,))
        return cur.fetchone() is not None


def mark_processed(event_id: str):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO processed_events(event_id, created_at) VALUES(?, ?)",
            (event_id, int(time.time()))
        )
        conn.commit()


def verify_slack_request(raw_body: bytes) -> bool:
    """
    Verifies X-Slack-Signature using Slack signing secret.
    """
    timestamp = request.headers.get("X-Slack-Request-Timestamp", "")
    slack_signature = request.headers.get("X-Slack-Signature", "")

    if not timestamp or not slack_signature:
        return False

    # replay protection: reject if request is older than 5 minutes
    try:
        ts = int(timestamp)
    except ValueError:
        return False

    if abs(int(time.time()) - ts) > 60 * 5:
        return False

    basestring = f"v0:{timestamp}:".encode("utf-8") + raw_body
    my_sig = "v0=" + hmac.new(
        SLACK_SIGNING_SECRET.encode("utf-8"),
        basestring,
        hashlib.sha256
    ).hexdigest()

    return hmac.compare_digest(my_sig, slack_signature)


def text_to_adf(text: str) -> dict:
    """
    Minimal Atlassian Document Format for Jira description.
    """
    lines = [ln.strip() for ln in text.splitlines()]
    content = []
    for ln in lines:
        if not ln:
            continue
        content.append({
            "type": "paragraph",
            "content": [{"type": "text", "text": ln}]
        })
    if not content:
        content = [{"type": "paragraph", "content": [{"type": "text", "text": "(empty)"}]}]
    return {"type": "doc", "version": 1, "content": content}


def create_jira_issue(summary: str, description_text: str) -> str:
    url = f"{JIRA_BASE_URL}/rest/api/3/issue"
    payload = {
        "fields": {
            "project": {"key": JIRA_PROJECT_KEY},
            "issuetype": {"name": JIRA_ISSUE_TYPE},
            "summary": summary,
            "description": text_to_adf(description_text),
            "labels": ["from-slack"]
        }
    }

    r = requests.post(
        url,
        json=payload,
        auth=HTTPBasicAuth(JIRA_EMAIL, JIRA_API_TOKEN),
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        timeout=20
    )

    if r.status_code not in (200, 201):
        raise RuntimeError(f"Jira create failed: {r.status_code} {r.text}")

    data = r.json()
    return data["key"]


def get_permalink(channel: str, ts: str) -> Optional[str]:
    resp = slack.chat_getPermalink(channel=channel, message_ts=ts)
    if resp.get("ok"):
        return resp.get("permalink")
    return None


def post_thread_reply(channel: str, thread_ts: str, text: str):
    slack.chat_postMessage(channel=channel, thread_ts=thread_ts, text=text)


def process_message_event(event_id: str, event: dict):
    """
    Runs after we already ACK Slack.
    """
    try:
        channel = event.get("channel")
        ts = event.get("ts")
        user = event.get("user")
        text = (event.get("text") or "").strip()

        # Basic sanity: don't create empty issues
        if not text:
            return

        permalink = get_permalink(channel, ts) or "(no permalink)"

        summary = text.replace("\n", " ").strip()
        if len(summary) > 120:
            summary = summary[:117] + "..."

        description = (
            f"Slack channel: {channel}\n"
            f"Slack user: {user}\n"
            f"Slack permalink: {permalink}\n\n"
            f"Message:\n{text}"
        )

        jira_key = create_jira_issue(summary=summary, description_text=description)
        jira_url = f"{JIRA_BASE_URL}/browse/{jira_key}"

        # Reply back in Slack so people can click it
        post_thread_reply(channel, ts, f"✅ Created Jira: {jira_key} — {jira_url}")

        mark_processed(event_id)

    except Exception as e:
        # Don’t crash the app; optionally post error back to Slack thread
        try:
            channel = event.get("channel")
            ts = event.get("ts")
            post_thread_reply(channel, ts, f"⚠️ Jira auto-create failed: {e}")
        except Exception:
            pass


@app.route("/slack/events", methods=["POST"])
def slack_events():
    raw_body = request.get_data()

    # Verify Slack signature (important if this endpoint is public)
    if not verify_slack_request(raw_body):
        return "invalid signature", 401

    payload = request.get_json(force=True, silent=True) or {}

    # Slack URL verification challenge (happens when you set Request URL)
    # Slack expects you to respond with the challenge value. :contentReference[oaicite:6]{index=6}
    if payload.get("type") == "url_verification":
        return jsonify({"challenge": payload.get("challenge")})

    # Normal event callback
    if payload.get("type") != "event_callback":
        return "ok", 200

    event_id = payload.get("event_id")  # best dedupe key
    event = payload.get("event", {})

    # ACK immediately (Slack expects quick response)
    # We do the work in a background thread.
    if not event_id:
        return "ok", 200

    # Dedupe (Slack can retry delivery)
    if already_processed(event_id):
        return "ok", 200

    # Filter only message events in the specific channel
    if event.get("type") != "message":
        return "ok", 200

    if event.get("channel") != SLACK_CHANNEL_ID:
        return "ok", 200

    # Skip message subtypes (bot messages, edits, joins, etc.)
    if event.get("subtype") is not None:
        return "ok", 200

    # Start processing in background
    t = threading.Thread(target=process_message_event, args=(event_id, event), daemon=True)
    t.start()

    return "ok", 200


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=PORT)
