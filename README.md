# Novatech RoboFest voice agent – prototype

## Run it
1. `pip install elevenlabs python-dotenv`
2. Create `.env` (never commit it):
   ```
   ELEVENLABS_API_KEY=your_key
   VOICE_ID=your_chosen_voice_id
   TTS_MODEL=eleven_flash_v2_5
   ```
3. `python create_agent.py` creates the agent and prints the agent ID (put it in `.env` as `AGENT_ID`).
   It already sets: the prompt, a time-aware first message, the `end_call`,
   language and voicemail tools, the six data-collection fields, and uploads `knowledge/robofest_facts.md`.
4. Changed `system_prompt.md` or `app/agent_config.py` later? Run `python update_agent.py` to push it to the
   live agent (add `--kb` to re-upload the knowledge file). Editing the file alone changes nothing live.
5. In the ElevenLabs dashboard (Agents), press **Test AI agent** and talk to it with a headset.

## Making it feel like a real voice (do these in the dashboard)
1. **Voice choice matters most.** Audition 8 to 10 Indian-accented voices from the Voice Library. Test each on a few English sentences with an Indian accent: names of schools, numbers and email addresses.
2. **Compare TTS models** on the same script: Flash (fastest) vs. a more expressive model. Pick the best balance of naturalness and response delay.
3. **Voice settings:** lower stability a little for more expressive delivery, and a speed slightly under or at 1.0 for phone calls. Change one setting at a time and re-listen.
4. **Turn-taking:** make sure interruption is enabled, and tune the turn timeout so it does not cut people off or pause too long.
5. **Test over a real phone line later** (Exotel). Phone audio is compressed and sounds different from the dashboard test.
6. **Read transcripts.** If it sounds robotic, the cause is usually the prompt: long sentences, lists, repeated phrases. Shorten the prompt rules, not just the voice.

## Test script (20 conversations before any real calls)
Receptionist asks "what is this about", "we already have a robotics club", "send details to our principal", "not interested", "stop calling me", a question not in the knowledge base (it must NOT guess), someone replying in Hindi or Kannada (it must stay in English and offer a callback), long silence, background noise.

## Note on AI disclosure
The agent says it is an AI assistant in the first message and never claims to be human. Keep this even if the voice sounds very natural.

## Step 2: lead database (new)
Files: `app/leads_db.py`, `import_leads.py`, `data/sample_leads.csv`, `tests/test_leads.py`.

Your CSV needs these columns: `institution_name, institution_type, city, state, phone, contact_person, language_pref, consent_source, consent_evidence`.

```
python import_leads.py data/sample_leads.csv     # import and see the summary
pip install pytest
python -m pytest -q                              # run the tests
```
What it enforces: valid Indian numbers only, duplicates merged, rejected rows listed with a reason,
no calls without permission evidence, suppressed numbers never callable, calls only 9:00 to 20:00 IST
(confirm the window with Exotel), max 2 attempts, 24-hour wait after no answer.
Tip: save phone numbers as Text in Excel so numbers are not turned into 9.87E+9.

## Step 3: campaign server (new)
Files: `app/main.py`, `campaign.py`, `dialer.py`, `outcomes.py`, `webhook_security.py`, `config.py`, `.env.example`.

Run locally:
```
pip install -r requirements.txt
copy .env.example .env        (then fill it in; set ADMIN_KEY to a long random value)
uvicorn app.main:app --reload
```
- Dashboard: http://127.0.0.1:8000/dashboard?key=YOUR_ADMIN_KEY
- API docs and buttons: http://127.0.0.1:8000/docs  (use the X-Admin-Key header)
- `POST /campaign/run-once?limit=2` lists who would be called. Nothing dials while `DRY_RUN=true`.

Before going live:
1. Scripted (done by `create_agent.py` / `update_agent.py`): data-collection fields, languages, tools, knowledge base.
2. **Manual, in ElevenLabs:** Settings > Webhooks: create a post-call webhook pointing to
   `https://YOUR_PUBLIC_URL/webhooks/elevenlabs` (use ngrok while testing), copy its secret into `WEBHOOK_SECRET`,
   and select it as the post-call webhook in the Conversational AI settings. The API cannot create it for you.
3. Connect your Exotel number: fill the `EXOTEL_*` values in `.env`, then run `python connect_exotel.py`. It prints
   `AGENT_PHONE_NUMBER_ID` for `.env`. (Or add the number by hand under Agents > Phone numbers.)
4. Put the agent id from `create_agent.py` into `AGENT_ID`.
Pilot: set `DRY_RUN=false`, `MAX_CONCURRENT=1`, import a handful of leads you own, call yourself first.

Each call sends two dynamic variables to the agent: `school_name` (so a receptionist knows what the call is about)
and `greeting` (good morning / afternoon / evening, by IST time). The agent speaks **English only**. If someone answers in another language it says so politely, offers a callback
from the Novatech team in their language, and records the language it heard in `language_used`.

## Step 4: sending the details people ask for (new)
Files: `app/notifier.py`, `tests/test_notifier.py`.

When someone asks for details, the call is queued as "to send". The dashboard's **Send requested details** button
(or `POST /notifications/send-pending`) emails them. Set the `SMTP_*` values in `.env`. `NOTIFY_DRY_RUN=true` by
default, so first it only shows what it would send; set it to `false` when you are ready.
- The email only contains facts from `knowledge/robofest_facts.md` (no date, venue, fee or deadline).
- Text and WhatsApp are **not** automated (India SMS needs DLT-registered templates; WhatsApp Business needs an
  approved template). Those rows stay "to send" on the dashboard: send by hand, then press **Mark sent**.
- Suppressed numbers are never contacted. A failed email stays pending and is retried on the next press.

## Tests
`python -m pytest -q` (47 tests: lead rules, campaign, webhook, dialer, scheduler, notifier, agent config).
