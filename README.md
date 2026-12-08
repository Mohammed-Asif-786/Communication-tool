# Communication Improvement Tool

Use Python 3.11 or newer. Extract the archive and open a terminal in the directory containing app.py.

## Setup

On macOS or Linux:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

On Windows PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set SECRET_KEY in .env to the output of the following command to preserve logins across restarts. With it blank, practice history still persists.

```sh
python -c "import secrets; print(secrets.token_hex(32))"
```

Leave OPENAI_API_KEY blank for local scoring. Setting it enables sending submitted transcripts to OpenAI for an extra coaching note.

## Test and run

```sh
python -m pytest -q
python app.py
```

On Windows use .\.venv\Scripts\python.exe in place of python. Open http://127.0.0.1:5000 and create an account. SQLite is created in instance/communication.db. Stop the server with Ctrl+C.

## Manual checks

1. Register, log out, try an incorrect password, then log back in with the correct password.
2. Choose Interview answer. Submit three words and verify the validation message. Submit “Um, you know, I like tea and coffee.” with duration 4. Expect 120 WPM, two fillers, three tips, and one saved session.
3. In a browser with speech recognition, allow microphone access, dictate, stop, edit, and submit. Revoke microphone access and try again. Check the permission message and submit a typed response.
4. Open a daily exercise and confirm its prompt appears in Practice. Complete a writing session. Verify dashboard history, charts, streak, best and lowest sessions, and average speaking pace. Adding a writing session should leave average speaking pace unchanged.
5. Download a saved report and check its transcript, tips, and score. Restart Flask and log back in to confirm persistence. Register a second account and confirm its history is empty and requesting the first account’s report ID returns 404.

## Assumptions

The rules target English. UTC dates determine streaks and daily exercises. Typing time proxies for speaking time in spoken modes unless the user supplies a duration. Chart.js loads from a CDN. Speech recognition availability and audio processing depend on the browser.

## Future upgrades

- Personalize pace targets by audience and accessibility needs.
- Align filler timestamps with audio for replay.
- Compare revisions of the same response side by side.
- Add language-specific scoring and dictation locales.
- Track weekly goals and filler rates per 100 words.
