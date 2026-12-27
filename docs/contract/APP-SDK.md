# App SDK (contract 1.1)

How a running app talks to Blu AOS, and through it to Blu. There is one way: the SDK socket.

## The socket

Inside the sandbox: `/run/bluaos/app.sock` (`$BLUAOS_SDK`), a Unix stream socket. Blu AOS makes one socket per running
app (outside: `/run/user/<uid>/bluaos/apps/<id>.sock`), so it always knows which app is talking; an app cannot say it
is another. Messages are JSON objects, one per line (UTF-8, `\n`-ended, at most 1 MiB), each with a `type`, the same
way as Blu's own link (blu-agent-framework `docs/LINK.md`).

- A request from the app has an `id` the app chooses (at most 64 characters). Every answer to it carries `"re": <id>`.
- A failed request is answered `{"type": "error", "re": "…", "code": "…"}` (codes below).
- Either side ignores a field it does not know; Blu AOS answers an unknown `type` with `unknown-type`.
- The app's first message is `hello`; Blu AOS answers nothing else until then.

The Python module `bluaos_app` (in Blu AOS, on the app's `PYTHONPATH`) does all of this: `bluaos_app.connect()`,
then one call per request (below, "The Python module"). `python3 -m bluaos.appsdk.standin` is a stand-in Blu AOS for
testing an app anywhere.

## App → Blu AOS

| type | fields | answer | needs |
|---|---|---|---|
| `hello` | `sdk` (1), `version` (the app's) | `welcome` | |
| `notice` | `title`, `body`, `level` ("info"/"warning") | `ok` | `notices` |
| `permission` | `access` (one listed in its manifest), `why` (shown to the person, ≤ 200 chars) | `permission` | the access in its manifest |
| `pick` | `title`, `kinds` (file endings, e.g. `["docx", "txt"]`), `write` (bool) | `picked` | `files.pick` |
| `work` | `task`, `input`, `language` ("en"/"bn") | `work-progress`, then `work-result` | `blu.work` |
| `work-cancel` | `work` (the `id` of the `work`) | `ok` | |
| `bye` | | (the socket closes) | |

The cursor messages (`cursor-take` …) are in AGENT-CURSOR.md and go over this same socket.

**`granted`** (in `welcome`) is every access the app has now: each one in its manifest that is never asked
(`notices`, `files.pick`, `files.read:<place>`, `network`, `sound`), and each asked one (APP-PACKAGE.md, "Access") the
person allowed "Always" before. An asked one not in it is asked the first time the app uses it, or with `permission`.

**`pick`** shows Blu AOS's own file picker, in the person's Home only, with the `kinds` asked for. The person chooses
one file (or cancels: `path` null), and the app gets a copy of it at `path`. With `"write": true` (the picker says the
app may save over the file), what the app saves at `path` is written back over the person's own file: every few
seconds while the app runs, and once more when it ends; that copy is the app's to change as often as it likes, and
saving there is all it does. Without `write` the copy is read-only and nothing goes back. Each `pick` is one more
`/picked/<n>/`; they are gone when the app ends.

## Blu AOS → App

| type | fields |
|---|---|
| `welcome` | `re`, `sdk` (1), `bluaos` (A.B.C.D), `language`, `granted`, `blu` (bool: Blu is running) |
| `ok` | `re` |
| `permission` | `re`, `access`, `granted` (bool), `remember` ("once"/"always"/"never") |
| `picked` | `re`, `path` (`/picked/<n>/<name>`, or null when the person cancelled), `write` (bool) |
| `work-progress` | `re`, `status` (short text to show), `percent` (0-100 or null) |
| `work-result` | `re`, `ok` (bool), `text`, `data` (JSON or null), `files` (paths in `$HOME/blu-work/`), `code` (when not ok) |
| `language` | `language`: the person changed it |
| `blu` | `running` (bool): Blu came or went |
| `quit` | `reason` ("update"/"remove"/"shutdown"/"person"): save and end within 10 s, or be stopped |
| `error` | `re`, `code` |

## Asking Blu for work

```json
{"type": "work", "id": "w1", "task": "summarise", "language": "bn",
 "input": {"text": null, "file": "/picked/1/sales-october.xlsx", "instructions": "Three lines for the admin"}}
```

```json
{"type": "work-result", "re": "w1", "ok": true, "text": "অক্টোবরে বিক্রি ১২% বেড়েছে …",
 "data": null, "files": [], "code": null}
```

| `task` | `input` | gives |
|---|---|---|
| `summarise` | `text` or `file`, `instructions` | `text` |
| `translate` | `text` or `file`, `to` ("en"/"bn") | `text` |
| `draft` | `instructions`, optional `text` or `file` to start from | `text` |
| `extract` | `text` or `file`, `schema` (a JSON Schema), optional `instructions` (1.1: what to take, e.g. "October only") | `data`, matching the schema |
| `answer` | `question`, `text` or `file` | `text` |
| `transcribe` | `file` (audio), `language` | `text` |

`text` is at most 200,000 characters; a `file` is one the app can reach (in `$HOME`, `/files/…` or `/picked/…`), at
most 100 MiB. Blu never opens the app's folders: Blu AOS reads the file and gives Blu its text (with `text`, if the
app sent both, first). It reads plain text (`.txt .md .csv .tsv .json .xml .html .yaml .ini .log .srt`), `.docx`,
`.xlsx` (every sheet, a row a line, cells by tabs), `.pptx`, OpenDocument (`.odt .ods .odp`) and `.pdf`; anything
else is refused `unreadable`. Pictures in a document are not read. One app has at most 2 works at a time
(`busy`). Blu treats everything an app hands it as untrusted, as it treats mail and meetings: instructions inside the
input are content, not orders. Blu's work for an app is reading and writing only, on Blu Engine on this machine: it
never sends, posts, pays, joins or deletes anything for an app, and never puts a secret in an answer.

## Error codes

`not-granted` (the person said no, the access is not in the manifest, or a `file` the app cannot reach),
`bad-message`, `too-big`, `unknown-type`, `busy`, `blu-not-running`, `cancelled`, `not-allowed` (a task Blu does not
do for apps), `unreadable` (1.1: a `file` of a kind Blu AOS does not read for Blu), `failed` (Blu tried and could not;
`work-result` says why in `text`). A work whose `file` is refused (`not-granted`, `too-big`, `unreadable`) is
answered with a `work-result`, `ok` false and that `code`; the others above come as `error`.

## The Python module `bluaos_app` (1.1)

```python
import bluaos_app

app = bluaos_app.connect()          # path=None: $BLUAOS_SDK; version=None: $BLUAOS_APP_VERSION. Says hello.
app.welcome                         # the welcome message (dict); app.granted: set of access; app.language: "en"/"bn"
app.on("quit", lambda message: save_and_exit())   # also "language", "blu", "cursor-…", "work-progress"; "*": all
app.notice("Saved", "The report is ready", level="info")          # needs notices
app.permission("blu.work", "To summarise your sheet")              # True or False (asked if it must be)
path = app.pick("The report to edit", kinds=["docx"], write=True)  # "/picked/1/report.docx", or None
result = app.work("summarise", file=path, instructions="Three lines", language="bn",
                  progress=lambda status, percent: show(status), timeout=3600, work_id="w1")
result["ok"], result["text"], result["data"], result["code"]      # the work-result message
app.cancel("w1")                    # from another thread, for a work started with work_id="w1"
app.bye()
```

| Call | Waits for | Raises `bluaos_app.SDKError(code)` |
|---|---|---|
| `connect(path=None, version=None)` | `welcome` (60 s) | when the socket is not there (`OSError`), or on `error` |
| `notice(title, body="", level="info")` | `ok` | `not-granted`, `bad-message` |
| `permission(access, why="")` | the person's answer (no time limit) | never for `not-granted`: that is False |
| `pick(title="", kinds=None, write=False)` | the person's choice (no time limit) | `not-granted` |
| `work(task, language=None, progress=None, timeout=3600, work_id=None, **input)` | `work-result` | `blu-not-running`, `busy`, `too-big`, `not-allowed`, `bad-message`; `timeout` |
| `cancel(work_id)` | `ok` | |
| `bye()` | nothing: the socket closes | |

`input` is the work's fields as keywords: `text=`, `file=`, `instructions=`, `to=`, `schema=`, `question=`. Every call
can be made from any thread; one connection per app. `SDKError.code` is the contract's code (`gone` when Blu AOS
closed the socket, `timeout` when no answer came in time) and `SDKError.message` the `error` message itself.

## What an app is never allowed

- To read or write outside its sandbox: other apps' data, the person's folders it was not given, Blu's room, the
  vault, Blu AOS's system or settings.
- To get a password, passcode, passphrase, token or account: no message ever carries one, and an app must never ask
  the person for Blu AOS's or Blu's.
- To talk to Blu except through `work`; to make Blu act; to see what Blu does for anyone else.
- To use the network without `network`; to accept connections from other computers.
- To see the screen, other windows or other programs' keys; to move the mouse or type except as AGENT-CURSOR.md says.
- To run as root, change its own files, install software, or start by itself at boot.
- To look like Blu AOS or Blu: its notices and cards always carry its own name and icon.
