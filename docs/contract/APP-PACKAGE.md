# App package (contract 1.1)

An app comes to Blu AOS as one file, `<id>-<version>.bluapp`: an uncompressed tar (POSIX/PAX), its members in
exactly this order, nothing else:

| Member | What |
|---|---|
| `manifest.json` | what the app is (below); at most 64 KiB; its exact bytes are what is signed |
| `manifest.sig` | the Ed25519 signature of `manifest.json`'s bytes: 64 raw bytes, made with an app key |
| `icon.png` | 256 × 256 PNG, at most 256 KiB |
| `app.tar` | the app's own files, an uncompressed tar (rules below) |

The whole file is at most 1 GiB. `manifest.json` is written with sorted keys, so the same app always gives the same
bytes (the same way Blu AOS's update packages are made: `bluaos/updatepkg.py`).

## manifest.json

```json
{
 "access": ["blu.work", "files.pick", "files.write:Documents", "notices"],
 "bluaos": {"generation": 1, "min_build": 29, "needs_blu": true, "min_blu": 6},
 "category": "documents",
 "changes": {"en": "First version.", "bn": "প্রথম সংস্করণ।"},
 "entry": {"run": "bin/blu-docs", "args": []},
 "files": [
  {"name": "icon.png", "sha256": "5b1e…64 hex…", "size": 18342},
  {"name": "app.tar", "sha256": "c0ff…64 hex…", "size": 2140160}
 ],
 "format": 1,
 "id": "com.oceanblu.docs",
 "installed_size": 2097152,
 "kind": "app",
 "made": "2026-11-04T18:00:00+06:00",
 "name": {"en": "Blu Docs", "bn": "ব্লু ডকস"},
 "publisher": {"id": "oceanblu", "name": "OceanBlu Technologies & Ventures Ltd."},
 "signer": "9f3c2a71d0e4b856",
 "summary": {"en": "Write documents with Blu's help", "bn": "Blu-এর সাহায্যে লেখা তৈরি করুন"},
 "test": true,
 "version": "1.0.0"
}
```

| Field | Rule |
|---|---|
| `kind` | `"app"` (the App Library's other kinds, `agent` and `department`, are not in this contract) |
| `format` | `1` |
| `id`, `version` | as README.md says; the file name repeats them |
| `name`, `summary`, `changes` | all three required, each with `en` and `bn`; name ≤ 40 characters, summary ≤ 120, changes ≤ 2000 (`changes`: what is new in this version; "First version." for the first) |
| `category` | optional (1.1): one of `documents`, `communication`, `meetings`, `finance`, `operations`, `tools`; the App Library groups apps by it |
| `publisher` | `id` (`^[a-z][a-z0-9-]{1,31}$`) and `name` (shown as "From …") |
| `bluaos` | `generation` = A it runs on; `min_build` = lowest Blu AOS build C; `needs_blu` = needs Blu inside (B = 2); `min_blu` = lowest Blu build D (only with `needs_blu`) |
| `entry` | `run`: a path inside `app.tar`, executable; `args`: fixed arguments. Started with `/app` as its working folder |
| `access` | what the app may ever ask for, from the table below; nothing else |
| `files` | `icon.png` then `app.tar`, each with its exact size and SHA-256 |
| `installed_size` | the total size of `app.tar`'s files once unpacked |
| `signer` | the id of the app key that made `manifest.sig` |
| `test` | `true` when that key is a test key |
| `made` | when the package was made: ISO 8601 with its offset, `2026-11-04T18:00:00+06:00` (1.1: required in this form; `appkg pack` writes the packing machine's own time so) |

## Access

An app gets nothing it did not list. The person sees the list before installing, in plain words, and the ones marked
"asked" are asked again the first time the app uses them (Allow once / Always / Don't allow). Settings › Apps shows
and takes back every one.

| Access | Gives | Asked at first use |
|---|---|---|
| `files.pick` | the person may hand the app a file through Blu AOS's own file picker (APP-SDK `pick`); no standing access | no |
| `files.read:<place>` | read the person's folder `<place>` (Documents, Downloads, Pictures, Music, Videos, Desktop), at `/files/<place>` | no |
| `files.write:<place>` | read and write it | yes |
| `network` | the internet and the local network | no |
| `sound` | play sound | no |
| `microphone` | record from the microphone (the top bar shows it while it does) | yes |
| `camera` | the camera | yes |
| `notices` | show notices (APP-SDK `notice`) | no |
| `blu.work` | ask Blu for work (APP-SDK `work`) | yes |
| `cursor` | take the mouse as an agent (AGENT-CURSOR.md) | yes |

An unknown access refuses the package (`access-unknown`). Accounts, passwords, the vault and Blu's own room are no
access at all: an app never reaches them.

## app.tar

Regular files and folders only: no links, devices, sockets or FIFOs; relative paths, no `..`, no path over 255 bytes;
modes 0644 or 0755 (folders 0755), nothing setuid or setgid. A name may begin with `./`, which is taken off as a
prefix only (1.1: `./bin/app` is `bin/app`, and `.config/x` stays `.config/x`); `entry.run` is read the same way. It
is unpacked owned by root, read-only to the app. What an app may rely on in Blu AOS: Python 3.14, PyQt6 (with
QtWebEngine), lxml and Pillow (1.1, from Blu AOS 1.2.30.7), the SDK module `bluaos_app`, and the system's libraries,
all from Blu AOS's read-only system. Pure-Python libraries go in the app's own `lib/` (on `PYTHONPATH`); its own
binaries are x86-64, linked against the system's libraries only. There are no install scripts: nothing of the app
runs while it is installed, updated or removed.

## How Blu AOS installs an app

1. The person presses Install in the App Library and accepts the access list (from the catalogue).
2. Blu AOS downloads the file and refuses it, with the code in brackets, unless every check passes, in this order:
   the file's SHA-256 is the catalogue's (`checksum-mismatch`); the first two members are `manifest.json` and a
   64-byte `manifest.sig` (`bad-package`); the signature is good for the trusted app key named by `signer`
   (`signature-invalid`, `untrusted-signer`; a test key on a release Blu AOS: `test-signed`); `kind`, `format`
   (`bad-package`); `id` and `version` are the catalogue's (`wrong-package`); this Blu AOS meets `bluaos`
   (`needs-newer-bluaos`, `needs-blu`); every access is known (`access-unknown`) and the same as the catalogue
   showed (`access-mismatch`); the other members are exactly `files`, in order, each its size and SHA-256
   (`bad-package`); `app.tar` keeps its rules (`unsafe-files`); there is room (`no-space`).
3. It unpacks `app.tar` into `/var/lib/bluaos/apps/<id>/<version>/`, makes the app's own data folder, records the
   app, and puts it in the start menu. Nothing is unpacked before every check has passed.

**Update**: the same checks, and only to a newer version. If the new version lists access the old one did not, the
person is asked before it goes in. The running app is told to quit (APP-SDK `quit`, reason `update`), then started
again. The version it replaced is kept, so Settings › Apps can roll back to it; the data folder is kept.

**Remove**: the app is told to quit, then stopped; its versions, its start-menu entry and its grants are removed. Its
data folder goes too, unless the person ticks "Keep its data" (used again if it is installed again).

## The sandbox an app runs in

Each app runs as the person's account inside its own sandbox (bubblewrap), in its own processes, network and memory
limits, and sees only this:

| Inside | What it is |
|---|---|
| `/usr`, `/etc` (fonts, certificates, time zone) | Blu AOS's, read-only |
| `/app` | the app's own files, read-only |
| `$HOME` (`/home/app`) | the app's data folder, writable; the only place it keeps anything |
| `/tmp` | its own, emptied when it stops |
| `/files/<place>` | only with `files.read:` or `files.write:` |
| `/picked/<n>/<name>` | a file the person handed it (`files.pick`) |
| `/run/bluaos/app.sock` | the SDK socket (`$BLUAOS_SDK`), always |
| the network | only with `network`; otherwise none at all (not even the local network) |
| sound, microphone, camera | only with their access |
| the display | its own windows; it cannot read other windows, the screen, or other programs' keys |

Its environment: `BLUAOS_APP_ID`, `BLUAOS_APP_VERSION`, `BLUAOS_SDK`, `BLUAOS_LANGUAGE` (`en` or `bn`), `LANG`,
`HOME`, `PYTHONPATH` (the SDK and `/app/lib`). An app runs while the person has it open; it is not started at boot.
Blu AOS stops an app that goes over its memory limit, and says so.
