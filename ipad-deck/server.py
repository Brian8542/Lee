#!/usr/bin/env python3
"""아이패드 덱: 아이패드 브라우저를 맥 조종용 버튼판으로 쓰게 해 주는 서버.

파이썬 표준 라이브러리만 사용한다. 아이패드는 버튼 번호만 보내며,
실제로 실행되는 내용은 맥에 있는 deck.json에 적힌 것뿐이다.
"""
import argparse
import hashlib
import hmac
import json
import os
import plistlib
import re
import secrets
import socket
import subprocess
import sys
import threading
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
MAX_PIN_FAILURES = 5
MAX_BODY = 4096

# 글자가 아닌 키 위치로 보내야 한글 입력 상태에서도 단축키가 먹는다.
KEYCODES = dict(
    a=0, s=1, d=2, f=3, h=4, g=5, z=6, x=7, c=8, v=9, b=11, q=12, w=13, e=14,
    r=15, y=16, t=17, o=31, u=32, i=34, p=35, l=37, j=38, k=40, n=45, m=46,
    tab=48, space=49, delete=51, esc=53, left=123, right=124, down=125, up=126,
)
KEYCODES.update({
    "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25,
    "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "[": 33, "return": 36,
    "'": 39, ";": 41, "\\": 42, ",": 43, "/": 44, ".": 47, "`": 50,
})
MODIFIERS = {"cmd": "command down", "shift": "shift down",
             "alt": "option down", "ctrl": "control down"}
APP_FOLDERS = [Path(p).expanduser() for p in (
    "/Applications", "/System/Applications", "/System/Applications/Utilities",
    "/System/Library/CoreServices", "~/Applications", "~/Applications/Chrome Apps.localized")]
KNOBS = ("volume", "music", "mic")
MEDIA_KEYS = {"playpause": 16, "next": 17, "previous": 18}  # 키보드 미디어 키 번호


class DeckError(Exception):
    """화면에 그대로 보여 줄 수 있는 오류."""


def key_script(combo):
    *mods, key = [part.strip().lower() for part in combo.split("+")]
    if key not in KEYCODES or any(m not in MODIFIERS for m in mods):
        raise DeckError("Unknown shortcut: " + combo)
    using = " using {%s}" % ", ".join(MODIFIERS[m] for m in mods) if mods else ""
    return 'tell application "System Events" to key code %d%s' % (KEYCODES[key], using)


def spotify(command):
    # 실행 중일 때만 보내야 버튼 때문에 앱이 갑자기 켜지지 않는다.
    return ('if application "Spotify" is running then\n'
            'tell application "Spotify" to %s\nend if' % command)


def media_script(name):
    """키보드의 재생·이전·다음 키를 흉내 낸다. 재생 중인 앱이 무엇이든 통한다."""
    return """ObjC.import("AppKit"); ObjC.import("CoreGraphics");
[10, 11].forEach(function (phase) {
  var event = $.NSEvent.otherEventWithTypeLocationModifierFlagsTimestampWindowNumberContextSubtypeData1Data2(
    14, {x: 0, y: 0}, phase << 8, 0, 0, $(), 8, (%d << 16) | (phase << 8), -1);
  $.CGEventPost(0, event.CGEvent);
});""" % MEDIA_KEYS[name]


def validate_action(action):
    if not isinstance(action, dict) or len(action) != 1:
        raise DeckError("action needs exactly one entry")
    kind, value = next(iter(action.items()))
    if kind == "steps":
        if not isinstance(value, list) or not value:
            raise DeckError("steps must be a list of actions")
        for step in value:
            validate_action(step)
    elif kind == "run":
        if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
            raise DeckError('run must look like ["command", "argument"]')
    elif kind == "appkeys":
        if not isinstance(value, list) or len(value) != 2 or not all(isinstance(v, str) and v for v in value):
            raise DeckError('appkeys must look like ["App name", "shortcut"]')
        key_script(value[1])
    elif kind == "wait":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 10:
            raise DeckError("wait must be 0 to 10 seconds")
    elif kind in ("app", "folder", "url", "keys", "paste", "music"):
        if not isinstance(value, str) or not value:
            raise DeckError(kind + " is empty")
        if kind == "keys":
            key_script(value)
        if kind == "url" and not re.match(r"https?://", value):
            raise DeckError("url must start with http:// or https://")
        if kind == "music" and value not in MEDIA_KEYS:
            raise DeckError("music must be playpause, next or previous")
    elif kind == "mute":
        if value is not True:
            raise DeckError("mute must be true")
    else:
        raise DeckError("Unknown action: " + str(kind))


class Mac:
    def __init__(self, demo=False):
        self.demo = demo
        self.levels = {"volume": 50, "music": 65, "mic": 70}
        self.muted = False
        self.icons = {}
        self.lock = threading.Lock()

    def call(self, argv, text=None, timeout=8):
        env = dict(os.environ, LANG="en_US.UTF-8", LC_ALL="en_US.UTF-8")
        try:
            done = subprocess.run(argv, input=text, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, encoding="utf-8",
                                  errors="replace", timeout=timeout, env=env)
        except subprocess.TimeoutExpired:
            raise DeckError("Your Mac did not respond. Check it for a permission prompt")
        except OSError as error:
            raise DeckError("Could not run: %s" % error)
        if done.returncode:
            message = done.stderr.strip()
            if "1002" in message or "assistive" in message:
                message = "Allow Python in System Settings > Privacy & Security > Accessibility"
            elif "-1743" in message:
                message = "Allow Python in System Settings > Privacy & Security > Automation"
            raise DeckError(message[-200:] or "The command failed")
        return done.stdout.strip()

    def script(self, source):
        return self.call(["osascript", "-e", source])

    def app_icon(self, app):
        """맥에 설치된 앱의 아이콘을 PNG로 꺼낸다. 없으면 None."""
        if self.demo:
            return None
        if app not in self.icons:
            self.icons[app] = None
            for folder in APP_FOLDERS:
                contents = folder / (app + ".app") / "Contents"
                try:
                    name = plistlib.loads((contents / "Info.plist").read_bytes())["CFBundleIconFile"]
                    icon = contents / "Resources" / (name if name.endswith(".icns") else name + ".icns")
                    with tempfile.TemporaryDirectory() as temp:
                        png = Path(temp) / "icon.png"
                        self.call(["sips", "-s", "format", "png", "-Z", "256", str(icon), "--out", str(png)])
                        self.icons[app] = png.read_bytes()
                    break
                except (OSError, KeyError, ValueError, plistlib.InvalidFileException, DeckError):
                    continue
        return self.icons[app]

    def front(self):
        """맨 앞 앱의 경로. 알 수 없으면 None."""
        asn = self.call(["lsappinfo", "front"])
        info = self.call(["lsappinfo", "info", "-only", "bundlepath", asn])
        match = re.search(r'"(/[^"\n]+\.app)/?"', info)
        return match.group(1) if match else None

    def keys_to_app(self, app, combo):
        """앱을 잠깐 앞으로 꺼내 단축키를 누르고, 쓰던 앱으로 돌아온다."""
        with self.lock:
            before = self.front()
            self.call(["open", "-a", app])
            deadline = time.monotonic() + 4
            while Path(self.front() or "").stem != app:
                # 앱이 앞에 없으면 엉뚱한 앱에 키가 들어가므로 보내지 않는다.
                if time.monotonic() > deadline:
                    raise DeckError("Could not bring %s to the front" % app)
                time.sleep(0.05)
            time.sleep(0.2)
            # 한글 입력 상태에서는 j가 "ㅓ"로 들어가므로 누르는 동안만 영문으로 바꾼다.
            helper = [sys.executable, str(HERE / "input_source.py")]
            source = self.call(helper + ["ascii"])
            try:
                time.sleep(0.1)
                self.script(key_script(combo))
                time.sleep(0.1)
            finally:
                self.call(helper + [source])
            if before and Path(before).stem != app:
                time.sleep(0.2)
                self.call(["open", before])

    def perform(self, action):
        kind, value = next(iter(action.items()))
        if kind == "steps":
            for step in value:
                self.perform(step)
            return
        if kind == "wait":
            time.sleep(value)
            return
        if self.demo:
            print("[demo]", json.dumps(action, ensure_ascii=False), flush=True)
            if kind == "mute":
                self.muted = not self.muted
            return
        if kind == "app":
            self.call(["open", "-a", value])
        elif kind == "folder":
            path = Path(value).expanduser()
            if not path.is_dir():
                raise DeckError("No such folder: " + value)
            self.call(["open", str(path)])
        elif kind == "url":
            self.call(["open", value])
        elif kind == "keys":
            self.script(key_script(value))
        elif kind == "paste":
            self.call(["pbcopy"], text=value)
            self.script(key_script("cmd+v"))
        elif kind == "music":
            self.call(["osascript", "-l", "JavaScript", "-e", media_script(value)])
        elif kind == "appkeys":
            self.keys_to_app(*value)
        elif kind == "mute":
            self.script("set volume output muted (not (output muted of (get volume settings)))")
        elif kind == "run":
            self.call(value, timeout=60)

    def set_level(self, name, value):
        with self.lock:
            if self.demo:
                self.levels[name] = value
            elif name == "volume":
                self.script("set volume output volume %d" % value)
            elif name == "mic":
                self.script("set volume input volume %d" % value)
            else:
                self.script(spotify("set sound volume to %d" % value))

    def state(self):
        if self.demo:
            return dict(levels=dict(self.levels), muted=self.muted, front="Claude")
        state = dict(levels=dict.fromkeys(KNOBS), muted=False, front=None)
        try:
            out = self.script("set v to get volume settings\n"
                              "return ((output volume of v) as text) & \"|\" & "
                              "((input volume of v) as text) & \"|\" & ((output muted of v) as text)")
            volume, mic, muted = out.split("|")
            # HDMI 모니터처럼 음량 조절이 안 되는 출력은 숫자 대신 missing value를 준다.
            state["levels"]["volume"] = int(volume) if volume.isdigit() else None
            state["levels"]["mic"] = int(mic) if mic.isdigit() else None
            state["muted"] = muted == "true"
        except (DeckError, ValueError):
            pass
        try:
            music = self.script(spotify("return sound volume"))
            state["levels"]["music"] = int(music) if music.isdigit() else None
        except DeckError:
            pass
        try:
            state["front"] = Path(self.front() or "").stem or None
        except DeckError:
            pass
        return state


class Deck:
    """deck.json을 읽는다. 저장하면 바로 반영하고, 잘못 고치면 직전 내용을 유지한다."""

    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.raw = self.pages = self.error = None
        self.rev = ""
        self.load()
        if self.pages is None:
            raise SystemExit("deck.json error: " + self.error)

    def load(self):
        with self.lock:
            try:
                raw = self.path.read_bytes()
                if raw == self.raw:
                    return
                self.raw = raw
                pages = json.loads(raw.decode("utf-8"))["pages"]
                if not isinstance(pages, list) or not pages:
                    raise DeckError("pages is empty")
                for page in pages:
                    if not isinstance(page["name"], str) or len(page["keys"]) > 15:
                        raise DeckError("Each page needs a name and at most 15 keys")
                    for key in page["keys"]:
                        try:
                            validate_action(key["action"])
                        except DeckError as error:
                            raise DeckError("%s: %s" % (key["label"], error))
                        if not isinstance(key["label"], str):
                            raise DeckError("label must be text")
                self.pages, self.error = pages, None
                self.rev = hashlib.sha256(raw).hexdigest()[:12]
            except DeckError as error:
                self.error = str(error)
            except (OSError, ValueError, KeyError, TypeError) as error:
                self.error = "%s: %s" % (type(error).__name__, error)

    def apps(self):
        return {k["action"].get("app") for page in self.pages for k in page["keys"]} - {None}

    def public(self):
        return [dict(name=page["name"], keys=[
            dict(label=k["label"], icon=k.get("icon", "dot"), color=k.get("color", "#8fa3b8"),
                 app=k["action"].get("app"), mute="mute" in k["action"])
            for k in page["keys"]]) for page in self.pages]


class Auth:
    def __init__(self, folder):
        path = Path(folder) / "token"
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not path.exists():
            with os.fdopen(os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                f.write(secrets.token_urlsafe(32))
        self.token = path.read_text().strip()
        if not self.token:
            raise SystemExit("Empty token file. Delete it and start again: %s" % path)
        self.pin = "%06d" % secrets.randbelow(10 ** 6)
        self.failures = 0
        self.lock = threading.Lock()

    def pair(self, pin):
        with self.lock:
            if self.failures >= MAX_PIN_FAILURES:
                raise DeckError("Too many wrong codes. Restart the deck on your Mac")
            if not hmac.compare_digest(str(pin).encode(), self.pin.encode()):
                self.failures += 1
                raise DeckError("Wrong code")
            self.failures = 0
            return self.token

    def ok(self, header):
        return hmac.compare_digest((header or "").encode(), ("Bearer " + self.token).encode())


def make_server(host, port, deck, mac, auth):
    files = {"/": ("index.html", "text/html; charset=utf-8"),
             "/icon.png": ("icon.png", "image/png")}

    class Handler(BaseHTTPRequestHandler):
        timeout = 15

        def log_message(self, *args):
            pass

        def reply(self, status, body, kind="application/json; charset=utf-8"):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in files:
                name, kind = files[self.path]
                return self.reply(200, (HERE / name).read_bytes(), kind)
            if self.path.startswith("/api/icon/"):
                if not auth.ok(self.headers.get("Authorization")):
                    return self.reply(401, dict(error="Pairing required"))
                app = unquote(self.path[len("/api/icon/"):])
                png = mac.app_icon(app) if app in deck.apps() else None
                return self.reply(200, png, "image/png") if png else self.reply(404, dict(error="No icon"))
            if self.path != "/api/state":
                return self.reply(404, dict(error="Not found"))
            if not auth.ok(self.headers.get("Authorization")):
                return self.reply(401, dict(error="Pairing required"))
            deck.load()
            self.reply(200, dict(mac.state(), pages=deck.public(), rev=deck.rev,
                                 error=deck.error, demo=mac.demo))

        def do_POST(self):
            try:
                size = int(self.headers.get("Content-Length", ""))
                if not 0 < size <= MAX_BODY:
                    raise ValueError
                data = json.loads(self.rfile.read(size).decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError
            except ValueError:
                self.close_connection = True
                return self.reply(400, dict(error="Bad request"))
            try:
                if self.path == "/api/pair":
                    return self.reply(200, dict(token=auth.pair(data.get("pin", ""))))
                if not auth.ok(self.headers.get("Authorization")):
                    return self.reply(401, dict(error="Pairing required"))
                if self.path == "/api/press":
                    deck.load()
                    if data.get("rev") != deck.rev:
                        return self.reply(409, dict(error="Keys were updated. Press again"))
                    page, key = data.get("page"), data.get("key")
                    if type(page) is not int or type(key) is not int or page < 0 or key < 0:
                        raise DeckError("No such key")
                    try:
                        action = deck.pages[page]["keys"][key]["action"]
                    except IndexError:
                        raise DeckError("No such key")
                    mac.perform(action)
                elif self.path == "/api/level":
                    name, value = data.get("name"), data.get("value")
                    if name not in KNOBS or type(value) is not int or not 0 <= value <= 100:
                        raise DeckError("Invalid value")
                    mac.set_level(name, value)
                else:
                    return self.reply(404, dict(error="Not found"))
                self.reply(200, dict(ok=True))
            except DeckError as error:
                self.reply(422, dict(error=str(error)))

    return ThreadingHTTPServer((host, port), Handler)


def addresses(port):
    names = []
    try:
        names.append(subprocess.run(["scutil", "--get", "LocalHostName"], stdout=subprocess.PIPE,
                                    encoding="utf-8", timeout=3, check=True).stdout.strip() + ".local")
    except (OSError, subprocess.SubprocessError):
        pass
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))  # 실제로 보내지 않고 내 주소만 알아낸다
            names.append(probe.getsockname()[0])
        except OSError:
            pass
    return ["http://%s:%d" % (name, port) for name in names or ["localhost"]]


def main():
    parser = argparse.ArgumentParser(description="iPad deck")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--host", default="0.0.0.0", help="listen on one address only")
    parser.add_argument("--config", default=str(HERE / "deck.json"))
    parser.add_argument("--demo", action="store_true", help="show the deck without controlling the Mac")
    args = parser.parse_args()
    demo = args.demo or sys.platform != "darwin"
    auth = Auth(Path.home() / ".ipad-deck")
    server = make_server(args.host, args.port, Deck(args.config), Mac(demo), auth)
    print("\niPad deck is running." + (" (demo: the Mac is not controlled)" if demo else ""))
    print("Open in Safari on the iPad:", "  or  ".join(addresses(args.port)))
    print("Pairing code:", auth.pin, "\nPress Control+C to stop\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
