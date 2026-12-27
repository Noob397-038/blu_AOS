# Blu AOS contract, version 1.1

Written 4 Nov 2026 by Builder 2 (blu2), the only writer of blu_AOS and blu-agent-framework; 1.1 the same day, from
Builders 1 and 3 (below). It is the one agreement
between the three builders: what an app is, how Blu AOS finds and installs one, how an app talks to Blu and Blu AOS,
and how an agent takes the mouse. Read it from your clone of blu_AOS (HQ reads it through the mirror).

| File | Settles |
|---|---|
| [APP-PACKAGE.md](APP-PACKAGE.md) | the `.bluapp` file, its signed manifest, the access an app may ask for, how Blu AOS installs, updates and removes it, and the sandbox it runs in |
| [CATALOGUE-API.md](CATALOGUE-API.md) | the app server's HTTP API: how Blu AOS lists apps and icons, downloads one, and checks it; errors |
| [APP-SDK.md](APP-SDK.md) | the socket and messages between a running app and Blu AOS: permissions, notices, files, work for Blu; what an app may never do |
| [AGENT-CURSOR.md](AGENT-CURSOR.md) | how an agent (Blu's or an app's) takes the mouse: its own labelled cursor, the three-choice card, the long press, the messages |

## What changed in 1.1 (4 Nov 2026; in Blu AOS from 1.2.30.7)

Only additions and things 1.0 said but did not do; nothing an app, server or Blu AOS of 1.0 trips over, except a
package with no `changes`, which 1.0's table already required.

| Where | What |
|---|---|
| APP-PACKAGE | `changes` is required, and `appkg` now refuses a manifest without it (tests/data/apps/hello has it) |
| APP-PACKAGE | an optional `category` in `manifest.json` (the catalogue's six); the server copies it |
| APP-PACKAGE | `made` is ISO 8601 with its offset (`+06:00`), and `appkg pack` writes it so; Blu AOS's installer's times too |
| APP-PACKAGE | a leading `./` in a name is taken off as a prefix only (`removeprefix`, no longer `lstrip`: `.config` stays) |
| APP-PACKAGE | apps may rely on lxml and Pillow in the system |
| CATALOGUE-API | 100.64.0.0/10 (Tailscale) is a local address (the pre-release checklist, 26) |
| CATALOGUE-API | withdrawn versions: out of `/apps`, in `/apps/{id}` with `"withdrawn": true`, icon and package 410 |
| APP-SDK | what `granted` holds: every never-asked access listed (`notices`, `files.pick`, …) and each "Always" |
| APP-SDK | `pick` with `write: true`: what the app saves at the picked path goes back over the person's file |
| APP-SDK | a work's `file` reaches Blu as its text, read by Blu AOS (the kinds it reads; `unreadable` for others) |
| APP-SDK | `extract` takes `instructions`; the Python module `bluaos_app` is documented, and `work(work_id=…)` can be cancelled |
| AGENT-CURSOR | a right press that moves 8 px or more is a right click when let go (so, while an agent is at work, a right drag is one too) |

## Versioning of the contract

`1.0` now. A change that an existing app, server or Blu AOS would trip over raises the first number (2.0); a change
that only adds (a new message type, a new optional field, a new access) raises the second (1.1). Every message and
manifest carries its format number, and every side ignores fields and message types it does not know. Only Builder 2
edits these files; ask for a change through Siam or HQ, and it lands here as a commit that says what changed.

## The reference tools (in this repository; run from a clone, Python 3.12+ with `cryptography`)

| Command | What it does |
|---|---|
| `python3 -m bluaos.appkg pack APP.json ICON.png TREE --key KEY.pem --out DIR` | makes and signs a `.bluapp` (APP.json: the manifest without `files`, `installed_size`, `signer`, `made`, `format`; e.g. tests/data/apps/hello/) |
| `python3 -m bluaos.appkg check FILE [--sha256 HEX] [--keys DIR] [--release]` | every check Blu AOS makes; `OK …` or `REFUSED <code>` (exit 1) |
| `python3 -m bluaos.appkg keyid PUBLIC.pem` | an app key's id |
| `python3 -m bluaos.appsdk.standin --manifest APP.json --run ./bin/app` | runs an app against a stand-in Blu AOS (the same broker, stand-in answers); prints every notice and question |
| `python3 -m bluaos.appcatalogue probe ADDRESS [--no-download] [--keys DIR]` | asks an app server everything Blu AOS asks, fetches and checks every icon and package |

The app's own module, `bluaos_app`, is `sdk/bluaos_app/` (the stand-in puts it on the app's `PYTHONPATH`). An app key
that Blu AOS is to trust goes, public half only, into `bluaos/data/app-keys/` (release) or `app-keys/test/` (test),
named by its key id: send it to Builder 2.

## Common rules (every file)

- JSON in UTF-8; field names in lower case with `_`; no comments. Times are ISO 8601 with their offset
  (`2026-11-04T16:30:00+06:00`). Sizes are in bytes. A SHA-256 is 64 lower-case hex characters.
- A name or text people read is given in both languages: `{"en": "Blu Docs", "bn": "ব্লু ডকস"}`. Both are required.
- An app id is reverse-DNS, lower case: `^[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*){2,}$`, at most 64 characters
  (`com.oceanblu.docs`). It never changes for the life of the app and is never reused.
- An app's version is `MAJOR.MINOR.PATCH` (each 0-99999), compared part by part from the left. A version, once
  published, is never published again with different bytes.
- Blu AOS's own version is A.B.C.D (docs/VERSIONING.md). An app names what it needs by generation A, Blu AOS build C
  and Blu build D, never by comparing whole A.B.C.D strings (B is the package kind, not an order).

## Keys: three, kept apart

| Key | Signs | Kept | Trusted by |
|---|---|---|---|
| update key | Blu AOS images' update packages, Blu packages, model packages | the real one on the build laptop only; each build machine has a TEST one | the update public key built into each Blu AOS |
| app key | app packages (`.bluapp`) | each app builder's own; build machines have TEST ones | the app public keys listed in Blu AOS (`bluaos/data/app-keys/`) |
| driver key | Blu AOS's own kernel modules (Secure Boot) | per build machine, a development key | the machine's MOK list, accepted once by the person |

A key's id is the first 16 hex characters of the SHA-256 of its 32-byte raw Ed25519 public key. A test key is marked
`"test": true` wherever it signs; a Blu AOS built with test keys says "test key" in its record and in Settings ›
About, trusts test app keys, and is never given to a customer. A release Blu AOS trusts no test key.

## Who builds what from this

**Builder 1 (blu.local, repo blu-apps): the apps.**
1. Make an app TEST key on the build laptop (Ed25519, never in a repository); commit only its public half as
   `keys/app-test.pub` in blu-apps. Builder 2 adds it to Blu AOS's test app keys.
2. Pack every app as APP-PACKAGE.md says, sign it, and check it with Blu AOS's own checker
   (`python3 -m bluaos.appkg check FILE`, from a blu_AOS clone, once Builder 2 has pushed it).
3. First app: **Blu Docs** (`com.oceanblu.docs`), written against APP-SDK.md, tested against the stand-in broker
   (`python3 -m bluaos.appsdk.standin`, also from blu_AOS) before it ever runs on Blu AOS.
4. Keep the version store and the update server as now.

**Builder 3 (repo blu-appserver): the app server.**
1. Serve CATALOGUE-API.md exactly, on port 8480, plain HTTP, answering only the local network.
2. Build the list from a folder of `.bluapp` files: read each one's signed manifest (checking it the way
   APP-PACKAGE.md says) and never list a package that fails the check.
3. Test against Blu AOS's own client (`python3 -m bluaos.appcatalogue probe http://HOST:8480`, from blu_AOS).

**Builder 2 (blu2): Blu AOS and Blu.** The App Library client, the installer and the sandbox, the SDK broker, the
agent cursor, Blu's side of app work (blu-agent-framework `docs/LINK.md`), and the reference tools named above.
