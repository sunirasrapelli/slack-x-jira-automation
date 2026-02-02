# Slack × Jira Automation (Auto-create Jira issue for every Slack message)

This project runs a small web service that listens to a specific Slack channel and **automatically creates a Jira issue for every new message** posted in that channel. After creating the issue, it replies in the Slack thread with the Jira link.

> ⚠️ Warning: “every message = Jira ticket” can create a lot of tickets. This repo implements basic safeguards (ignores edits/bots, dedupes Slack retries). If your channel is chatty, consider adding filters later.

---

## What this does

When a user posts a new message in the configured Slack channel:

1. Slack sends an event to this service (`/slack/events`)
2. The service verifies the request is from Slack
3. The service creates a Jira issue via Jira REST API
4. The service replies in Slack with the created Jira issue link

---

## Repo contents

- `app.py` — Flask service that receives Slack events and creates Jira issues
- `requirements.txt` — Python dependencies
- `.gitignore` — ensures secrets + local files aren’t committed
- `.env.example` — template for environment variables (**you must create this**)
- `README.md` — setup guide (this file)

✅ Do **not** commit a real `.env` file to GitHub.

---

## Prerequisites

- Slack workspace access where you can create and install a Slack App
- Jira Cloud access with permission to create issues
- A hosting option (Render/Railway/Fly/AWS/etc.) OR local testing via ngrok

---

## Step 1 — Create Jira API credentials

You will need:

- `JIRA_BASE_URL` (example: `https://yourcompany.atlassian.net`)
- `JIRA_EMAIL` (your Atlassian account email)
- `JIRA_API_TOKEN` (Atlassian API token)
- `JIRA_PROJECT_KEY` (example: `PLAT`)
- `JIRA_ISSUE_TYPE` (example: `Task` or `Bug`)

If Jira has required custom fields, you may need to add them in `app.py` (see Troubleshooting).

---

## Step 2 — Create Slack App (Events API)

1. Create a Slack App (From Scratch)
2. Go to **OAuth & Permissions** → **Bot Token Scopes** and add:
   - `channels:history`
   - `chat:write`
3. Go to **Event Subscriptions**
   - Enable Events
   - You’ll set the **Request URL** later after you run/deploy the service
   - Subscribe to **Bot Events**:
     - `message.channels`
4. Install the app to the workspace
5. Copy these values:
   - **Bot User OAuth Token** (`xoxb-...`)
   - **Signing Secret**
6. Invite the bot to the channel you want monitored:
   - In Slack channel: `/invite @YourBotName`

---

## Step 3 — Get the Slack Channel ID

You need the channel ID like `C012ABCDEF`.

Easy ways:

- Right-click the channel → **Copy link** → the URL contains `/archives/C012ABCDEF`
- Or open channel details in Slack and look for Channel ID

---

## Step 4 — Configure environment variables

### Create `.env.example` (safe to commit)

Create a file named `.env.example`:

```bash
# Slack
SLACK_BOT_TOKEN=xoxb-REPLACE_ME
SLACK_SIGNING_SECRET=REPLACE_ME
SLACK_CHANNEL_ID=C012ABCDEF

# Jira
JIRA_BASE_URL=https://yourcompany.atlassian.net
JIRA_EMAIL=you@company.com
JIRA_API_TOKEN=REPLACE_ME
JIRA_PROJECT_KEY=PLAT
JIRA_ISSUE_TYPE=Task

# App
PORT=3000


Copy and fill it:


cp .env.example .env
# edit .env and replace REPLACE_ME values
```

## Step 5 — Run locally (optional)

If you want to test locally (requires keys):

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

The service will run on:

* `http://localhost:3000/slack/events`

### Local testing requires a public HTTPS URL

Slack can only send events to a publicly reachable HTTPS endpoint. For local testing you can use ngrok:

```bash
ngrok http 3000
```

Then set Slack Event Subscriptions Request URL to:

* `https://<your-ngrok-domain>/slack/events`

Slack will send a URL verification challenge, and the app should verify successfully.

## Step 6 — Deploy (recommended for real usage)

For real automation, this service must run continuously at a stable public URL (HTTPS). That's why people deploy it.

Common options:

* Render / Railway / Fly.io / Heroku alternatives
* AWS / GCP / Azure
* A company VM/server

Once deployed, set Slack Event Subscriptions Request URL to:

* `https://<your-service-domain>/slack/events`

And keep the service running.

## Troubleshooting

### 1) Slack says "Your URL didn't respond with the value of the challenge"

* Make sure your deployed service route is exactly: `/slack/events`
* Ensure you're using HTTPS
* Ensure your service is reachable from the internet

### 2) Jira create issue fails: "Field X is required"

Your Jira project likely requires additional fields (priority, component, custom fields, etc.).

**Fix:**

* Update the `payload["fields"]` in `create_jira_issue()` inside `app.py` to include required fields.

Examples:

```python
"priority": {"name": "Medium"}
```

Custom fields look like:

```python
"customfield_12345": "some value"
```

### 3) Too many tickets created

This project creates a Jira ticket for every new message in the channel. If you want to reduce noise later, common approaches:

* Only create tickets when message starts with `ISSUE:`
* Only create for messages longer than N chars
* Create only for messages with a certain emoji reaction

## Security notes

* Never commit `.env`
* Keep Slack bot token, Slack signing secret, and Jira API token private
* This service verifies Slack signatures to prevent random requests from the internet

## Handoff checklist (for the person who will run it)

* Create Jira API token
* Create Slack app + install it
* Set Slack bot scopes + event subscription (`message.channels`)
* Invite the bot to the target channel
* Fill `.env` values
* Deploy service (or run with ngrok for testing)
* Set Slack Request URL to `https://<domain>/slack/events`
* Post a message in the channel and confirm a Jira issue is created
