"""A stand-in Blu AOS for testing an app anywhere (docs/contract/APP-SDK.md): the same broker as Blu AOS's
(bluaos/appsdk/broker.py), with answers of its own instead of the person, Blu and the screen.

    python3 -m bluaos.appsdk.standin --run ./bin/my-app [ARGS]      start the app against it (the app's folder as /app)
    python3 -m bluaos.appsdk.standin                                 just serve: it prints the socket for BLUAOS_SDK

    --manifest APP.json   the app's manifest (its access is what the app may ask for); default: every access
    --deny ACCESS,...     the stand-in "person" says no to these when asked; everything else is allowed once
    --pick FILE           what the file picker hands over (default: none, as if cancelled); asked with
                          write: true, the app may save over it, as on Blu AOS
    --language bn|en      the person's language (default en)
    --no-blu              as if Blu were not running (work is refused: blu-not-running)
    --quiet               do not print every message

Work is answered by fixed stand-ins, so an app's handling can be tested before any Blu: summarise -> the first three
sentences, translate -> the text marked with its language, draft -> an outline, extract -> an object with the schema's
fields empty, answer -> one fixed line, transcribe -> one fixed line. Each sends one work-progress first.
"""

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from bluaos import appfiles, appkg
from bluaos.appsdk import broker

SDK_DIR = Path(__file__).resolve().parents[2] / "sdk"


class StandInBackend:
    def __init__(self, deny=(), pick=None, language="en", blu=True, say=print):
        self.deny, self.pick_file, self._language, self._blu, self.say = set(deny), pick, language, blu, say
        self.notices: list[tuple] = []
        self.asked: list[str] = []
        self.sessions = 0

    def ask(self, access, why):
        self.asked.append(access)
        answer = "never" if access in self.deny else "once"
        self.say(f"[stand-in] the app asks for {access}{f' ({why})' if why else ''}: {answer}")
        return answer

    def notice(self, title, body, level):
        self.notices.append((title, body, level))
        self.say(f"[stand-in] notice ({level}): {title}{': ' + body if body else ''}")

    def pick(self, title, kinds, write):
        return self.pick_file

    def work(self, task, data, language, progress):
        progress(f"stand-in {task}…", 50)
        text = str(data.get("text") or "")
        if data.get("file"):                    # read as Blu AOS reads it for Blu (bluaos/appfiles.py), or refused
            try:
                text = (text + "\n\n" if text else "") + appfiles.text_of(Path(str(data["file"])))
            except appfiles.FileRefused as refused:
                return {"ok": False, "text": "", "code": refused.code}
            except OSError:
                return {"ok": False, "text": "", "code": "not-granted"}
        if task == "summarise":
            return {"ok": True, "text": " ".join(re.split(r"(?<=[.!?।])\s+", text.strip())[:3]) or "(nothing to summarise)"}
        if task == "translate":
            return {"ok": True, "text": f"[{data.get('to', 'en')}] {text}"}
        if task == "draft":
            return {"ok": True, "text": f"Draft: {str(data.get('instructions', ''))[:200]}\n- one\n- two\n- three"}
        if task == "extract":
            schema = data.get("schema") or {}
            fields = (schema.get("properties") or {}) if isinstance(schema, dict) else {}
            return {"ok": True, "text": "", "data": {name: None for name in fields}}
        if task == "answer":
            return {"ok": True, "text": f"(the stand-in's answer to: {str(data.get('question', ''))[:200]})"}
        return {"ok": True, "text": "(the stand-in's transcript)"}

    def cursor(self, message, reply):
        if message["type"] == "cursor-take":
            self.sessions += 1
            reply({"type": "cursor-granted", "re": message.get("id"), "session": f"s-{self.sessions}", "desk": "screen",
                   "screens": [{"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True}]})
        elif message["type"] == "cursor-release":
            pass
        else:
            reply({"type": "ok", "re": message.get("id")})

    def language(self):
        return self._language

    def blu_running(self):
        return self._blu

    def bluaos_version(self):
        return "1.2.29.6"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="bluaos.appsdk.standin")
    parser.add_argument("--manifest")
    parser.add_argument("--deny", default="")
    parser.add_argument("--pick")
    parser.add_argument("--language", choices=("en", "bn"), default="en")
    parser.add_argument("--no-blu", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--socket")
    parser.add_argument("--run", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    manifest = json.loads(Path(args.manifest).read_text()) if args.manifest else {}
    access = manifest.get("access", sorted(appkg.ACCESS))
    folder = Path(tempfile.mkdtemp(prefix="bluaos-sdk-"))
    path = args.socket or str(folder / "app.sock")
    backend = StandInBackend([a for a in args.deny.split(",") if a], args.pick, args.language, not args.no_blu,
                             say=(lambda *_: None) if args.quiet else print)
    server = broker.serve(path, manifest.get("id", "com.example.app"), access, {}, backend)
    env = {**os.environ, "BLUAOS_SDK": path, "BLUAOS_APP_ID": manifest.get("id", "com.example.app"),
           "BLUAOS_APP_VERSION": manifest.get("version", "0.0.0"), "BLUAOS_LANGUAGE": args.language,
           "PYTHONPATH": os.pathsep.join(filter(None, [str(SDK_DIR), os.environ.get("PYTHONPATH", "")]))}
    if not args.run:
        print(f"BLUAOS_SDK={path}  PYTHONPATH={SDK_DIR}")
        try:
            signal.pause()
        except KeyboardInterrupt:
            pass
        server.close()
        return 0
    done = subprocess.run(args.run, env=env)
    time.sleep(0.2)
    server.close()
    return done.returncode


if __name__ == "__main__":
    sys.exit(main())
