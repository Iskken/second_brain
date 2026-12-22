# Architecture

Send a message to a Telegram bot, and it becomes a sorted, linked note in an Obsidian vault.

```
                 webhook                     sort
You → Telegram ──────────→ Vercel function ────────→ Gemini
         ↑                    │       ↑
         └── confirmation ────┤       └── every minute: cron-job.org (reminders)
             and reminders    ↓
                     GitHub: Memory_Vault → Obsidian
```

## Components

| Part | Choice | Why |
|---|---|---|
| Input | Telegram bot, webhook | Nothing has to run all the time |
| Code | Python on Vercel Hobby (this repo) | Free, provides a public URL |
| Sorting | `gemini-3.5-flash-lite`, medium thinking | Cheap, with a free tier for testing; kept behind one function so it is easy to swap |
| Storage | Private `Memory_Vault` repo, via GitHub API | Vercel keeps no files; Git gives history and undo |
| Reminder clock | cron-job.org, every minute | Vercel Hobby cron runs only once a day |

`Memory_Vault` is not connected to Vercel, so saving a note never triggers a deploy.

## Vault

Folders say what **kind** of note it is. Links say what it is **about**, and form the graph.

| Folder | Holds |
|---|---|
| `Inbox` | Anything unclear, or that failed to sort |
| `Goals` | Outcomes to work towards, and the steps to get there |
| `Ideas` | Things to make or try |
| `Inspirations` | Quotes, links, and other things worth keeping |
| `Thoughts` | Reflections, opinions, feelings |
| `Tasks` | Things to do |
| `Topics` | Hub notes that others link to, including people |
| `.brain` | Bot data; Obsidian hides dot-folders, so it stays out of the graph |

- The bot may create topics, but must reuse a matching one first.
- The bot never creates a folder without approval.

### Note format

```markdown
---
type: task
created: 2026-12-07T10:30:00+01:00
remind_at: 2026-12-08T15:00:00+01:00
source: telegram
---

Call the dentist tomorrow at 3pm

Related: [[Health]]
```

`remind_at` is optional and only for tasks. A task with a day but no time gets a 09:00 reminder. Your wording is kept as written; Gemini adds only
the title (filename), type, links, and reminder time.

## Saving a note

1. Check Telegram's secret header and the sender's ID. Ignore anyone else.
2. Commit the original message to `.brain/messages/<update_id>.json`. If it is already marked done, stop.
3. Send Gemini the message, current local time, and existing topics with their descriptions. It returns JSON:
   `type`, `title`, `topics`, `remind_at`, and how it repeats.
4. Code validates the JSON and builds safe file paths. Gemini never chooses a path.
5. In **one commit**: write the note, any new topics and reminder, and mark the message done.
6. Reply, e.g. "Saved to Tasks, linked to Health. Reminder: tomorrow 15:00".

## Asking questions

`/ask` sends the question and the whole vault to Gemini, which must answer only from the notes and name
the ones it used. `/ask` alone prompts for the question. Nothing is saved, and each question stands alone. Past about 300,000 characters,
the oldest notes are left out and the reply says so; that is the point to add search.

## Undo

Every confirmation has an Undo button. It removes the note, its reminder, the stored message, and any
topic it created that nothing else links to. A note edited in Obsidian is kept. Git history still has the rest.

## Priority

A `priority` property of `high`, `medium` or `low`; no property means none. Set by the buttons under a
confirmation, by `!high` (or `!medium`, `!low`) in the message, or in Obsidian. The bot never guesses it.

## Done

`done: true` marks a note as finished; no property means it is not. Set only in Obsidian,
usually with the checkbox on the dashboard. The note is not deleted, but its reminders are no longer sent.

To hide finished notes and repeating tasks from the graph, put `-[done:true] -[repeat]` in the graph view's Filters → Search files.
This is an Obsidian setting, not something the bot controls.

## Choosing links

Hashtags replace the guessed links: `fix the login bug #tech #digital` links only to those two.
A tag can name any topic or note, in full or in part, or an alias from its Obsidian properties.
If it fits nothing, it becomes a new topic; if it fits several, it is left off and the reply says so.

## Reminders

- Pending reminders live in `.brain/reminders.json`, so each check reads one file.
- The check endpoint requires a secret, sends everything due, then removes it from the list.
- Quick reminders due within 24 hours ("drink water in 3 minutes") are sent without saving a note.
  If in doubt, it is a task and gets one.
- A message can set several reminders.
- Reminders can repeat every N days, weeks, months or years, with an optional end date: "every Thursday at
  1 pm", "every weekday at 8 until June". Other patterns, such as hourly, are sent once and the reply says so.
- After a repeating reminder is sent, its entry moves to the next time. Missed ones are sent once, not
  once each.
- Its note has `due: 2026-12-24` and `repeat: every week at 13:00` instead of `remind_at`. When the next day
  comes, the bot moves `due` to it and clears `done`, so `done` means done for that day and skips the rest of
  that day's reminders. The dashboard lists it on its `due` day, under "Tasks for today".
- To end one, tap Stop repeating under any of its reminders: that marks the note as done and removes `repeat`.
  Undo works too. Deleting the note alone does not stop the reminders.
- The same check retries an unsorted `Inbox` note: every minute for 15 minutes, then every 15.
  If its reminder is overdue by then, it is sent marked as late.
- Times are read as `Europe/Budapest`, which handles summer and winter time.
- First-version limit: editing `remind_at` in Obsidian does not reschedule the reminder.

## Monthly cleanup

Once a month, a stronger model reviews the whole vault and opens a pull request on `Memory_Vault`.
The bot sends a summary; nothing changes until the pull request is merged.

- **May:** merge duplicate topics, split crowded ones, add missing links, file `Inbox` notes, propose folders.
- **Must not:** reword or delete notes, or touch `.brain`.
- Moves and renames must update every link to the note.

## When things fail

| Failure | Result |
|---|---|
| Gemini is overloaded or returns bad JSON | Try `gemini-3.6-flash`; if that fails too, save unsorted in `Inbox` and retry automatically |
| GitHub is down | Return an error so Telegram retries |
| Telegram sends a message twice | `update_id` prevents a second note |
| The vault changed during a save | Reload and retry the commit; never force-push |
| A reminder check is missed | The next check sends it |
| Crash between sending and marking a reminder | It may be sent twice, but is not lost |

## Secrets

Kept in a git-ignored `.env` locally and in environment variables on Vercel:
`TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, `TELEGRAM_USER_ID`, `GEMINI_API_KEY`,
`GITHUB_TOKEN`, `CRON_SECRET`.

`GITHUB_TOKEN` is fine-grained: read/write contents on `Memory_Vault` only.

Notes pass through Telegram, Vercel, Gemini, and GitHub; they are not end-to-end encrypted.

## Build order

1. **Architecture**: this document
2. **Vault**: folders, starter topics, and 20–30 sample messages with expected results
3. **Sorter**: local command, tested against the samples
4. **Bot**: Telegram webhook on Vercel, saving to `Memory_Vault`
5. **Sync**: Obsidian on laptop and phone
6. **Reminders**: cron-job.org and the check endpoint
7. **Monthly cleanup**: once there are enough notes to reorganize

Later: move buttons, folder suggestions, voice messages.
