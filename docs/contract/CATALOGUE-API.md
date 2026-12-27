# Catalogue API (contract 1.1)

How Blu AOS's App Library talks to an app server. Phase 1: plain HTTP on the local network only
(the pre-release checklist, "Apps"). Integrity does not rest on the connection: every package is checked by its
signature and checksum before anything of it is installed (APP-PACKAGE.md).

## Finding the server

The person types the server's address in **Settings › Apps › App server**: an IP address or a `name.local` name,
optionally with `:port` (default **8480**; Blu AOS's update server is 8470). Blu AOS resolves `name.local` by mDNS.
It takes only an address on a local network (10/8, 172.16/12, 192.168/16, 169.254/16, 100.64/10, fc00::/7,
fe80::/10, or a `.local` name); anything else is refused (`not-local`). 100.64/10 is there from 1.1 for Tailscale,
over which the office's machines reach each other (it is also ISPs' carrier-grade NAT range: the pre-release checklist). There is no discovery in phase 1. "Check" in Settings calls
`/server` and shows the server's name, or the error.

Base: `http://<address>:<port>/catalogue/v1`. Every answer that is not a file is JSON (`application/json`).
Blu AOS sends `User-Agent: BluAOS/<A.B.C.D>` and `Accept-Language: en` or `bn`.

## GET /server

```json
{"api": 1, "product": "Blu App Server", "name": "OceanBlu office", "version": "1.0.0",
 "time": "2026-11-04T18:05:00+06:00"}
```

Blu AOS uses a server only when `product` is "Blu App Server" (`not-a-server`) and `api` is 1 (`api-unsupported`).

## GET /apps?bluaos=A.B.C.D

The newest version of every app the server holds; with `bluaos`, only those that version can run.

```json
{
 "api": 1,
 "updated": "2026-11-04T18:00:00+06:00",
 "apps": [
  {
   "id": "com.oceanblu.docs",
   "version": "1.0.0",
   "name": {"en": "Blu Docs", "bn": "ব্লু ডকস"},
   "summary": {"en": "Write documents with Blu's help", "bn": "Blu-এর সাহায্যে লেখা তৈরি করুন"},
   "changes": {"en": "First version.", "bn": "প্রথম সংস্করণ।"},
   "category": "documents",
   "publisher": {"id": "oceanblu", "name": "OceanBlu Technologies & Ventures Ltd."},
   "access": ["blu.work", "files.pick", "files.write:Documents", "notices"],
   "bluaos": {"generation": 1, "min_build": 29, "needs_blu": true, "min_blu": 6},
   "size": 2170880,
   "installed_size": 2097152,
   "sha256": "e3b0…64 hex…",
   "signer": "9f3c2a71d0e4b856",
   "test": true,
   "icon": {"path": "/apps/com.oceanblu.docs/1.0.0/icon.png", "sha256": "5b1e…64 hex…"},
   "package": "/apps/com.oceanblu.docs/1.0.0/package",
   "made": "2026-11-04T18:00:00+06:00"
  }
 ]
}
```

Every field but `category`, `size`, `sha256`, `icon` and `package` is copied from the package's signed manifest; the
server lists a package only after checking its signature and members as APP-PACKAGE.md says. `size` and `sha256` are
the whole `.bluapp` file's. `category` is one of: `documents`, `communication`, `meetings`, `finance`, `operations`,
`tools`: the manifest's own when it has one (1.1), otherwise the server's choice. Paths are relative to the base.

`/apps` never lists a withdrawn version (below): an app whose newest version was withdrawn is listed with its newest
version that was not, or not at all.

## GET /apps/{id}

Every version of one app, newest first: `{"api": 1, "id": "…", "versions": [<the same objects>]}`. A withdrawn
version is in this list too, with `"withdrawn": true` (1.1); no other answer carries that field.

## Withdrawn versions (1.1)

A publisher can take a version back. The server then leaves it out of `/apps`, lists it in `/apps/{id}` with
`"withdrawn": true`, and answers its `icon.png` and `package` with **410** `withdrawn`. Blu AOS installs and updates
to it no more, never offers an older version as an "update" in its place, and shows an installed copy of it as
"Withdrawn by its publisher" in the App Library (it keeps running; Remove and Roll back stay).

## GET /apps/{id}/{version}/icon.png

`image/png`, the package's own `icon.png` (Blu AOS checks its SHA-256 against the list's `icon.sha256`).

## GET /apps/{id}/{version}/package

`application/vnd.oceanblu.bluapp`, with `Content-Length`; `Range` requests are answered (206) so a broken download
resumes. Blu AOS checks the whole file's SHA-256 against the list's `sha256`, then everything APP-PACKAGE.md says.

## Errors

The server answers an error with its HTTP status and:

```json
{"error": {"code": "not-found", "message": "No app com.oceanblu.docs 9.9.9 here"}}
```

| Status | `code` | When |
|---|---|---|
| 400 | `bad-request` | a malformed path or query |
| 403 | `not-local` | the asking computer is not on the local network |
| 404 | `not-found` | no such app or version |
| 410 | `withdrawn` | the version was taken back; Blu AOS offers no install of it and shows installed copies as withdrawn |
| 503 | `busy` | try again after `Retry-After` seconds |

What the App Library shows for each failure (`library.error.<code>`): `server-unreachable` (no connection within 5 s,
or nothing for 30 s mid-answer), `not-a-server`, `api-unsupported`, `not-local`, `not-found`, `withdrawn`, `busy`,
`bad-answer` (not the JSON above, or over 1 MiB), `interrupted`, and every refusal code of APP-PACKAGE.md.

Blu AOS keeps the last list and icons, so installed apps still show with no server; installing and updating need
the server, removing and rolling back do not.
