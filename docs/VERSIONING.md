# Blu AOS — Version numbering standard

Owner: Sikhon (OceanBlu). Decided 21 Oct 2026. This file is the single rule for naming and numbering every Blu AOS and Blu build. It applies to the builder, the task log, the version archive, and anything shown to people.

## 1. The name

- The product is always written **Blu AOS**. Never "BluOS", "Blu OS" or "BluAOS" in anything people see.
- The version always comes after the name: **Blu AOS 1.1.3.0**.

## 2. The four parts: A.B.C.D

This works like Windows (`10.0.22631.4317`) and Chrome (`130.0.6723.91`): four numbers, and every one of them means something.

| Part | Name | Meaning | When it changes |
|---|---|---|---|
| **A** | Generation | The big generation of the system. | Only when the owner decides. Raise it for a change that breaks compatibility: a new disk layout, a new update format, or anything an older system can't update to. Like Windows 10 → 11. |
| **B** | Package | What the build contains. **1** = Blu AOS only. **2** = Blu AOS with Blu (the agent) inside. **3** = Blu (the agent) only, as a standalone package. | Set by what is being built. |
| **C** | Blu AOS build | Counts every Blu AOS build ever made. | +1 for every Blu AOS image built, working or failed. It never resets, not even when A changes, and a number is never reused. It is **0** when the package has no Blu AOS (B = 3). |
| **D** | Blu build | Counts every Blu (agent) build ever made. | +1 for every Blu build, working or failed. It never resets, and a number is never reused. It is **0** when the package has no Blu (B = 1). |

**Why C and D never reset:** Windows and Chrome keep their build numbers running across generations. That way a build number alone always identifies exactly one build, and a higher number always means newer.

## 3. Channel: a label, not part of the number

| Channel | Meaning |
|---|---|
| **Internal** | OceanBlu's own use. Blu AOS is built for OceanBlu first. It runs internally for about 30 days while the issues are found and fixed. |
| **Release** | Approved for outside use. This starts only on the owner's decision, after the internal period. |

The channel label is shown next to the version: **Blu AOS 1.1.3.0 · Internal**.

## 4. Build ID: for exact tracing

Every build also carries a build ID: the short commit and the build date, e.g. `e6e3621 · 18 Oct 2026`. It appears in Settings › About, in the build's archive notes, and in the logs.

## 5. Where each form is shown

| Place | What is shown |
|---|---|
| Boot screen | Blu AOS 1 (name and generation only, kept clean) |
| Installer, first and last screen | Blu AOS 1.1.3.0 · Internal |
| Settings › About | Blu AOS 1.1.3.0 · Internal, plus the build ID |
| UEFI boot menu entry | Blu AOS (never "ubuntu") |
| Logs, archive, task log, reports | the full A.B.C.D, plus the build ID |

## 6. Examples

| Version | Means |
|---|---|
| `1.1.3.0` | Generation 1, Blu AOS only, Blu AOS build 3, no Blu inside |
| `1.1.9.0` | The same generation, six Blu AOS builds later |
| `1.2.14.1` | Generation 1, Blu AOS build 14 with Blu build 1 inside |
| `1.3.0.5` | Generation 1, Blu (agent) build 5 on its own, no Blu AOS image |
| `2.2.40.12` | Generation 2 (owner decided), Blu AOS build 40 with Blu build 12 inside |

**Comparing two versions:** compare part by part, from left to right. The first part that differs decides which is newer.

## 7. The images that already exist

| Version | Image | SHA-256 | Note |
|---|---|---|---|
| 1.1.1.0 | the setup 01 image (commit 6d692b6, 17 Oct) | ce386b3b93a66bb5c5dbf645d7574bbe037ad9cf8f1915ed0cc0350b84ec8aec | first image installed on real hardware; works in Legacy mode |
| 1.1.2.0 | the UEFI fix and Avro image (commit e6e3621, 18 Oct) | ef4e9d856dfaf42ce8f2576a380848d91eddb70463036cf84b676d0e0031f4ca | under test (setup 02) |
| 1.1.3.0 | the next build | — | first build to show its version on screen |

Older images built only for testing on the build laptop (the round-1 image, 1219 MiB) are not numbered. If one still exists, it is archived as `pre-1.1.1.0`.

## 8. The version archive

All archived versions sit in a separate 100 GB space on the build laptop (`/srv/bluaos`, made once by `version-store.sh` with the owner's sudo). That space is outside the repository and outside every image and build:

Each version's folder holds **the image, its update package and a `docs` folder** with everything else about that
version. Versions built before there were update packages (1.1.1.0 to 1.1.11.0) are given one later, made from their
own stored image (`image/store.sh --package A.B.C.D`); a build whose image never came holds its `docs` only.

```
Versions/
  BluAOS-1.1.1.0/
    bluaos-1.1.1.0.iso          ← the image
    bluaos-1.1.1.0.update       ← its update package, signed (what a machine updates to)
    docs/                       ← everything else about this version
      CHANGES.md
      bluaos-1.1.1.0.iso.sha256
      bluaos-1.1.1.0.update.sha256
      version.json              ← what the build wrote about itself
      tests/                    ← test reports, photos, videos, logs
        setup-01/
  BluAOS-1.1.12.0/
    bluaos-1.1.12.0.iso
    bluaos-1.1.12.0.update
    docs/
      CHANGES.md
      bluaos-1.1.12.0.iso.sha256
      bluaos-1.1.12.0.update.sha256
      version.json
      build.log
      tests/
```

**The update package** (`bluaos-A.B.C.D.update`, `bluaos/updatepkg.py`) is the version's system copy as a machine
installs it beside the one it runs: a manifest (version, channel, build, system root hash, each file's size and
SHA-256), the manifest's signature with the update signing key, and the kernel, the start-up system, the system
image's hash tree and the system image itself. The signing key is the build laptop's alone (`image/update-key.py`
made it, in `~/bluaos-build/keys`, readable only by its owner, never in any repository); its public half is built
into Blu AOS. `image/build.sh` makes the package beside the image (its `update` stage), and `image/store.sh` stores
both. The update server (`image/update-server.py`, local network only: `the pre-release checklist`) offers the packages
in this store that check as a Blu AOS checks them.

**Each version's docs/CHANGES.md contains:**
- the version, channel, build ID, size and SHA-256
- **What changed:** what is new, better or fixed compared with the previous version
- **Status:** works / doesn't work / untested / under test, with the reason and the test it comes from (for example setup 02, run A)
- **Known issues**

**docs/tests/** holds one folder per test, for example `setup-02`, with that test's report, its photos and video, and copies of its logs. Any other documents about the version also go in `docs`.

**Rules for the archive:**
- Every build goes in, working or failed.
- Nothing is ever deleted or overwritten without the owner's say-so.

**The second store, on the portable SSD.** The portable SSD keeps a second copy of the archive in its own
128 GiB partition (exFAT, label `BLU_VERSION`), mounted on the build laptop at `/srv/bluaos-ssd`, in the same
layout: `/srv/bluaos-ssd/Versions/BluAOS-A.B.C.D/`. A version goes across only when asked:
`image/store.sh --to-ssd A.B.C.D` copies its whole folder from the laptop's store. exFAT has no owners and no
read-only locks, so neither store's rules depend on them: a version that is on the SSD already is never copied
over (it gets only what it lacks: records added since, a package made later, and a record that was only added to,
such as a CHANGES.md with new notes, by `image/store-sync.py`; an image, a package or a sum is never replaced, and any
other file that differs is reported and left as it is), and the image's SHA-256 is checked before the copy and read back after it.
A copy that stops halfway stays in a `.part` folder and is never taken for a stored version. The laptop's 100 GB store stays the main one.
