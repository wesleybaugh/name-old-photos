#!/usr/bin/env python3
"""Name Old Photos: a phone-first page where family members name old scanned photos by talking.

One photo at a time. They tap a name, talk or type ("that's me and my brother at Grandma's, around 1975"),
a local AI model (Ollama) turns their words into who / year / where / story, they check it and tap Save.
Labels go to a JSON file next to your data, never into the photo files and never to the internet.

    python app.py                      run the server (reads config.toml)
    python app.py export labels.csv    write every label to a spreadsheet file
    python app.py check                check the config and the photo folder, change nothing

See README.md for setup.
"""
import asyncio, csv, fcntl, hashlib, hmac, html, io, json, os, re, secrets, sys, time, tomllib
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

HERE = Path(__file__).resolve().parent
VERSION = "1.0.0"
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".gif"}


# ---------------------------------------------------------------- config
class Config:
    def __init__(self, path):
        self.path = Path(path).resolve()
        with open(self.path, "rb") as fh:
            c = tomllib.load(fh)
        base = self.path.parent
        self.title = str(c.get("title", "Name Old Photos"))
        self.helper = str(c.get("helper", "Rosie"))
        self.owner = str(c.get("owner", "the family"))
        self.host = str(c.get("host", "0.0.0.0"))
        self.port = int(c.get("port", 8420))
        self.photos_dir = (base / c.get("photos_dir", "photos")).resolve()
        self.data_dir = (base / c.get("data_dir", "data")).resolve()
        o = c.get("ollama", {})
        self.ollama_url = str(o.get("url", "http://127.0.0.1:11434")).rstrip("/")
        self.ollama_model = str(o.get("model", "qwen3:8b"))
        self.ollama_think = bool(o.get("think", False))
        t = c.get("voice", {})
        self.tts_url = str(t.get("url", "")).strip()
        self.decades = [str(x) for x in c.get("decades", ["1930s", "1940s", "1950s", "1960s", "1970s", "1980s", "1990s", "2000s", "2010s"])]
        self.events = [str(x) for x in c.get("events", ["Holiday", "Christmas", "Birthday", "Wedding", "Vacation", "Camping", "Church", "School", "Family reunion"])]
        self.family = []
        for f in c.get("family", []):
            if not f.get("name"):
                raise SystemExit("config: every [[family]] entry needs a name")
            self.family.append({"name": str(f["name"]), "born": int(f["born"]) if f.get("born") else None,
                                "died": int(f["died"]) if f.get("died") else None,
                                "also": [str(x) for x in f.get("also", [])], "note": str(f.get("note", ""))})
        self.people = {}
        for p in c.get("people", []):
            name = str(p.get("name", "")).strip()
            if not name or not str(p.get("passcode", "")).strip():
                raise SystemExit("config: every [[people]] entry needs a name and a passcode")
            key = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            chips = []
            for ch in p.get("chips", []):
                if isinstance(ch, str):
                    ch = {"label": ch}
                label = str(ch.get("label", "")).strip()
                if not label:
                    continue
                chips.append({"label": label, "says": str(ch.get("says", label)), "person": str(ch.get("person", "")),
                              "faces": [str(x).lower() for x in ch.get("faces", [])]})
            self.people[key] = {"key": key, "name": name, "passcode": str(p["passcode"]), "is": str(p.get("is", "")),
                                "chips": chips, "admin": bool(p.get("admin", False))}
        if not self.people:
            raise SystemExit("config: add at least one [[people]] entry (who signs in)")
        secret_file = self.data_dir / ".secret"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not secret_file.exists():
            secret_file.write_text(secrets.token_hex(32))
            os.chmod(secret_file, 0o600)
        self.secret = secret_file.read_text().strip().encode()

    def person_named(self, text):
        """The family entry a typed or spoken name means, if it clearly means one."""
        t = re.sub(r"\s+", " ", str(text)).strip().lower()
        for f in self.family:
            if t == f["name"].lower() or t in [a.lower() for a in f["also"]]:
                return f
        return None


# ---------------------------------------------------------------- photos and labels
class Library:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.labels_file = cfg.data_dir / "labels.json"
        self.turn_file = cfg.data_dir / "turns.json"
        self.hints_file = cfg.data_dir / "face-hints.json"
        self.cache = cfg.data_dir / "cache"
        self._scan = {"at": 0, "items": []}
        self._hints = {"mt": None, "data": {}}

    # files ----------------------------------------------------------
    def files(self):
        """Every photo under photos_dir (sub-folders too), re-read at most every 30 seconds."""
        if time.time() - self._scan["at"] > 30:
            out = []
            for root, dirs, names in os.walk(self.cfg.photos_dir):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                for n in sorted(names):
                    if Path(n).suffix.lower() in PHOTO_EXT and not n.startswith("."):
                        out.append(str((Path(root) / n).relative_to(self.cfg.photos_dir)))
            self._scan = {"at": time.time(), "items": out}
        return self._scan["items"]

    @staticmethod
    def pid(rel):
        return hashlib.sha1(rel.encode("utf-8")).hexdigest()[:10]

    def by_id(self, pid):
        for rel in self.files():
            if self.pid(rel) == pid:
                return rel
        raise HTTPException(status_code=404, detail="I can't find that photo.")

    @staticmethod
    def folder_note(rel):
        """A sub-folder with real words in its name ('Grandma album 3') is shown as a note on its photos."""
        parent = str(Path(rel).parent)
        if parent in ("", "."):
            return ""
        words = Path(parent).name
        return words if re.search(r"[A-Za-z]{3,}", words) else ""

    # json files -----------------------------------------------------
    def _load(self, path):
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except FileNotFoundError:
            return {}

    def _change(self, path, fn):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(str(path) + ".lock", "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                data = self._load(path)
                fn(data)
                tmp = str(path) + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, indent=1, ensure_ascii=False)
                os.replace(tmp, path)
                return data
            finally:
                fcntl.flock(lk, fcntl.LOCK_UN)

    def labels(self):
        return self._load(self.labels_file)

    def set_label(self, rel, rec):
        self._change(self.labels_file, lambda d: d.__setitem__(rel, rec))

    def drop_label(self, rel):
        self._change(self.labels_file, lambda d: d.pop(rel, None))

    def turn(self, rel, deg=90):
        out = {}
        def f(d):
            d[rel] = (int(d.get(rel, 0)) + deg) % 360
            out["t"] = d[rel]
        self._change(self.turn_file, f)
        return out["t"]

    def rotation(self, rel):
        return int(self._load(self.turn_file).get(rel, 0))

    def face_hints(self, rel):
        """Optional: names a face-matching tool of yours thinks are in a photo (data/face-hints.json). Only a suggestion."""
        try:
            mt = os.stat(self.hints_file).st_mtime
            if self._hints["mt"] != mt:
                self._hints = {"mt": mt, "data": self._load(self.hints_file)}
        except FileNotFoundError:
            return []
        v = self._hints["data"].get(rel) or {}
        return [str(x) for x in (v.get("names") if isinstance(v, dict) else v) or []][:6]

    # the picture the phone gets ---------------------------------------
    def shown(self, rel):
        """JPEG the phone can show: turned the way the family set it, at most 2400 px, cached."""
        src = self.cfg.photos_dir / rel
        t = self.rotation(rel)
        st = src.stat()
        key = hashlib.sha1(("%s|%s|%s|%s" % (rel, st.st_mtime_ns, st.st_size, t)).encode()).hexdigest()[:16]
        out = self.cache / (key + ".jpg")
        if out.exists():
            return out
        from PIL import Image, ImageOps
        self.cache.mkdir(parents=True, exist_ok=True)
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            if t:
                im = im.rotate(-t, expand=True)
            im.thumbnail((2400, 2400))
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            tmp = out.with_suffix(".tmp")
            im.save(tmp, "JPEG", quality=88, optimize=True)
            os.replace(tmp, out)
        return out

    # what each photo looks like to the page --------------------------
    def items(self):
        labs = self.labels()
        out = []
        for rel in self.files():
            l = labs.get(rel) or {}
            named = bool(l) and not l.get("skipped") and not l.get("rejected")
            out.append({"rel": rel, "id": self.pid(rel), "label": l, "named": named, "skipped": bool(l.get("skipped")),
                        "rejected": bool(l.get("rejected")), "checked": bool(l.get("checked")), "when": l.get("when", "")})
        return out

    def problems(self, label):
        """Questions worth asking about a saved label: a person in it who wasn't born yet, or had died."""
        y = re.match(r"(\d{4})", label.get("year", "") or "")
        if not y:
            return []
        y0 = int(y.group(1))
        y1 = y0 + 9 if label.get("year", "").endswith("s") else int((re.search(r"-(\d{4})", label["year"]) or y).group(1))
        out = []
        for n in label.get("people", []):
            f = self.cfg.person_named(n)
            if not f:
                continue
            if f["born"] and y1 < f["born"]:
                out.append("%s was born in %s, but this says %s. Do you know the right year?" % (n, f["born"], label["year"]))
            elif f["died"] and y0 > f["died"]:
                out.append("%s passed away in %s, but this says %s. Do you know the right year?" % (n, f["died"], label["year"]))
        return out


# ---------------------------------------------------------------- helpers
def norm_year(txt):
    """'about 1975' -> '1975'; '70s' / '1970s' -> '1970s'; '1975-76' -> '1975-1976'; unusable -> ''."""
    t = (txt or "").strip()
    m = re.search(r"\b(1[89]\d\d|20[0-4]\d)\s*(?:-|–|to)\s*(\d{2,4})\b", t)
    if m:
        a, b = m.group(1), m.group(2)
        b = a[:2] + b if len(b) == 2 else b
        return "%s-%s" % (a, b) if a <= b else a
    m = re.search(r"\b(1[89]\d0|20[0-4]0)'?s\b", t)
    if m:
        return m.group(1) + "s"
    m = re.search(r"\b'?([2-9]0)'?s\b", t)
    if m:
        return "19" + m.group(1) + "s"
    m = re.search(r"\b(1[89]\d\d|20[0-4]\d)\b", t)
    return m.group(1) if m else ""


def clean_people(lst):
    out, seen = [], set()
    for x in lst or []:
        x = re.sub(r"\s+", " ", str(x)).strip(" ,.;")
        if x and x.lower() not in ("unknown", "someone", "nobody", "?") and x.lower() not in seen:
            seen.add(x.lower())
            out.append(x[:80])
    return out[:30]


SCHEMA = {"type": "object", "properties": {
    "people": {"type": "array", "items": {"type": "string"}},
    "year": {"type": "string"}, "place": {"type": "string"}, "note": {"type": "string"},
    "cant_tell": {"type": "boolean"}, "ask": {"type": "string"}},
    "required": ["people", "year", "place", "note", "cant_tell", "ask"]}


def family_sheet(cfg, person):
    """What the model knows about the family, so 'my mom' or 'Grandpa Joe' becomes a full name."""
    lines = []
    for f in cfg.family:
        bits = [f["name"]]
        if f["born"]:
            bits.append("born %s" % f["born"])
        if f["died"]:
            bits.append("died %s" % f["died"])
        if f["also"]:
            bits.append("also called " + ", ".join(f["also"]))
        if f["note"]:
            bits.append(f["note"])
        lines.append("- " + "; ".join(bits))
    words = ["- '%s' means %s" % (c["says"], c["person"]) for c in person["chips"] if c["person"] and c["says"].lower() != c["person"].lower()]
    me = person["is"] or person["name"]
    return ("The speaker is %s.\nPeople in this family:\n%s%s" % (
        me, "\n".join(lines) or "- (no family list given)",
        ("\nWhen THIS speaker says these words, they mean:\n" + "\n".join(words)) if words else ""))


# ---------------------------------------------------------------- the web app
class Interpret(BaseModel):
    id: str
    text: str
    draft: dict | None = None
    question: str = ""


class Save(BaseModel):
    id: str
    people: list[str] = []
    year: str = ""
    place: str = ""
    note: str = ""
    checked: bool = False


class One(BaseModel):
    id: str


class Say(BaseModel):
    text: str


class SignIn(BaseModel):
    who: str
    passcode: str


def make_app(cfg: Config):
    lib = Library(cfg)
    app = FastAPI(title=cfg.title, docs_url=None, redoc_url=None, openapi_url=None)
    gpu = asyncio.Semaphore(1)
    claims = {}      # photo -> (person key, time), so two people don't get the same photo at once
    tries = {}       # person key -> [times of wrong passcodes]
    page = (HERE / "static" / "page.html").read_text(encoding="utf-8")
    login = (HERE / "static" / "login.html").read_text(encoding="utf-8")
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    # sign-in: one signed cookie per person ------------------------------
    def sign(key):
        t = str(int(time.time()))
        mac = hmac.new(cfg.secret, ("%s|%s" % (key, t)).encode(), hashlib.sha256).hexdigest()
        return "%s|%s|%s" % (key, t, mac)

    def who(request: Request):
        c = request.cookies.get("nop", "")
        try:
            key, t, mac = c.split("|")
        except ValueError:
            raise HTTPException(status_code=401, detail="Please sign in.")
        good = hmac.new(cfg.secret, ("%s|%s" % (key, t)).encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(mac, good) or key not in cfg.people or time.time() - int(t) > 180 * 86400:
            raise HTTPException(status_code=401, detail="Please sign in.")
        return cfg.people[key]

    @app.get("/", response_class=HTMLResponse)
    async def home(request: Request):
        try:
            p = who(request)
        except HTTPException:
            names = "".join('<button type="button" class="who" data-k="%s">%s</button>' % (html.escape(k), html.escape(v["name"])) for k, v in cfg.people.items())
            return login.replace("{{TITLE}}", html.escape(cfg.title)).replace("{{PEOPLE}}", names)
        boot = {"title": cfg.title, "helper": cfg.helper, "owner": cfg.owner, "me": p["name"], "voice": bool(cfg.tts_url),
                "chips": [{"label": c["label"], "says": c["says"], "faces": c["faces"] or [c["label"].lower()]} for c in p["chips"]],
                "decades": cfg.decades, "events": cfg.events}
        return page.replace("{{TITLE}}", html.escape(cfg.title)).replace("{{HELPER}}", html.escape(cfg.helper)).replace(
            "{{OWNER}}", html.escape(cfg.owner)).replace("/*{{BOOT}}*/null", json.dumps(boot, ensure_ascii=False).replace("</", "<\\/"))

    @app.post("/api/signin")
    async def signin(body: SignIn, response: Response):
        key = body.who
        if key not in cfg.people:
            raise HTTPException(status_code=401, detail="Pick your name first.")
        now = time.time()
        recent = [t for t in tries.get(key, []) if now - t < 600]
        if len(recent) >= 8:
            raise HTTPException(status_code=429, detail="Too many tries. Please wait ten minutes and try again.")
        if not hmac.compare_digest(body.passcode.strip().encode(), cfg.people[key]["passcode"].encode()):
            tries[key] = recent + [now]
            await asyncio.sleep(1)
            raise HTTPException(status_code=401, detail="That passcode isn't right. Try again.")
        tries.pop(key, None)
        response.set_cookie("nop", sign(key), max_age=180 * 86400, httponly=True, samesite="lax")
        return {"ok": True}

    @app.post("/api/logout")
    async def logout(response: Response):
        response.delete_cookie("nop")
        return {"ok": True}

    # photos -------------------------------------------------------------
    def stats(items):
        live = [i for i in items if not i["rejected"]]
        return len([i for i in live if not i["named"]]), len(live), len([i for i in live if i["named"]])

    def item_json(it, items, p):
        left, total, done = stats(items)
        l = it["label"]
        j = {"id": it["id"], "hint": lib.folder_note(it["rel"]), "year": "", "left": left, "total": total, "labeled": done,
             "name": p["name"], "skipped": it["skipped"], "rejected": it["rejected"], "turn": lib.rotation(it["rel"]),
             "faces": [] if it["named"] else lib.face_hints(it["rel"])}
        if it["named"]:
            j["draft"] = {k: l.get(k, [] if k == "people" else "") for k in ("people", "year", "place", "note")}
            pr = [] if it["checked"] else lib.problems(l)
            j["question"] = pr[0] if pr else ("" if l.get("year") else "Do you know about what year this was?")
        return j

    @app.get("/api/photos/next")
    async def nxt(request: Request, skip: str = ""):
        p = who(request)
        now = time.time()
        for f, (k, t) in list(claims.items()):
            if now - t > 600:
                del claims[f]
        items = lib.items()
        todo = [i for i in items if not i["named"] and not i["rejected"] and i["id"] != skip and claims.get(i["rel"], (p["key"], 0))[0] == p["key"]]
        todo.sort(key=lambda i: i["skipped"])
        if not todo:
            left, total, done = stats(items)
            return {"done": True, "left": left, "total": total, "labeled": done, "name": p["name"]}
        claims[todo[0]["rel"]] = (p["key"], now)
        return item_json(todo[0], items, p)

    @app.get("/api/photos/item")
    async def item(request: Request, id: str):
        p = who(request)
        items = lib.items()
        it = next((i for i in items if i["id"] == id), None)
        if not it:
            raise HTTPException(status_code=404, detail="I can't find that photo.")
        claims[it["rel"]] = (p["key"], time.time())
        return item_json(it, items, p)

    @app.get("/api/photos/lists")
    async def lists(request: Request):
        who(request)
        again, done = [], []
        for it in lib.items():
            if not it["named"] or it["rejected"]:
                continue
            done.append((it["when"], it["id"]))
            if not it["checked"] and lib.problems(it["label"]):
                again.append((it["when"], it["id"]))
        again.sort()
        done.sort(reverse=True)
        return {"again": [{"id": a[1]} for a in again], "done": [d[1] for d in done]}

    @app.get("/api/photos/img/{pid}")
    async def img(pid: str, request: Request):
        who(request)
        rel = lib.by_id(pid)
        try:
            path = await asyncio.to_thread(lib.shown, rel)
        except Exception:
            raise HTTPException(status_code=422, detail="This picture would not open.")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    @app.post("/api/photos/turn")
    async def turn(body: One, request: Request):
        who(request)
        return {"turn": lib.turn(lib.by_id(body.id), 90)}

    def stamp(p):
        return {"by": p["name"], "when": time.strftime("%Y-%m-%d %H:%M:%S")}

    @app.post("/api/photos/save")
    async def save(body: Save, request: Request):
        p = who(request)
        rel = lib.by_id(body.id)
        people = clean_people(body.people)
        year = norm_year(body.year)
        if body.year.strip() and not year:
            raise HTTPException(status_code=422, detail="Please write the year like 1975 or 1970s.")
        place, note = body.place.strip()[:120], body.note.strip()[:1500]
        if not (people or year or place or note):
            raise HTTPException(status_code=422, detail="There's nothing to save yet. Tell %s about the photo, or tap Skip." % cfg.helper)
        rec = {"people": people, "year": year, "place": place, "note": note, **stamp(p)}
        if body.checked:
            rec["checked"] = True
        lib.set_label(rel, rec)
        claims.pop(rel, None)
        return {"ok": True}

    @app.post("/api/photos/fine")
    async def fine(body: One, request: Request):
        p = who(request)
        rel = lib.by_id(body.id)
        rec = dict(lib.labels().get(rel) or {})
        if not rec or rec.get("skipped") or rec.get("rejected"):
            raise HTTPException(status_code=404, detail="That photo has no names yet.")
        rec["checked"] = True
        rec["checked_by"] = p["name"]
        lib.set_label(rel, rec)
        return {"ok": True}

    @app.post("/api/photos/skip")
    async def skip(body: One, request: Request):
        p = who(request)
        rel = lib.by_id(body.id)
        old = lib.labels().get(rel) or {}
        if old and not old.get("skipped") and not old.get("rejected"):
            return {"ok": True}   # never let Skip wipe a photo that already has names
        lib.set_label(rel, {"skipped": True, **stamp(p)})
        claims.pop(rel, None)
        return {"ok": True}

    @app.post("/api/photos/reject")
    async def reject(body: One, request: Request):
        """'Set aside': hidden from everyone. The photo file is never touched, so this can be undone."""
        p = who(request)
        rel = lib.by_id(body.id)
        old = lib.labels().get(rel) or {}
        lib.set_label(rel, {**{k: v for k, v in old.items() if k not in ("skipped",)}, "rejected": True, "rejected_by": p["name"],
                            "rejected_when": stamp(p)["when"]})
        claims.pop(rel, None)
        return {"ok": True}

    @app.post("/api/photos/restore")
    async def restore(body: One, request: Request):
        who(request)
        rel = lib.by_id(body.id)
        old = lib.labels().get(rel) or {}
        if old.get("rejected"):
            rest = {k: v for k, v in old.items() if k not in ("rejected", "rejected_by", "rejected_when")}
            if any(rest.get(k) for k in ("people", "year", "place", "note")):
                lib.set_label(rel, rest)
            else:
                lib.drop_label(rel)
        return {"ok": True}

    @app.post("/api/photos/interpret")
    async def interpret(body: Interpret, request: Request):
        p = who(request)
        lib.by_id(body.id)
        text = body.text.strip()[:3000]
        if not text:
            raise HTTPException(status_code=422, detail="Tell me a little about the photo first.")
        system = (
            "You help %s label old family photographs. They talk in plain speech and you write down the label. "
            "Reply ONLY with the JSON.\n%s\n"
            "Rules:\n"
            "- people: everyone they say is IN the photo, one full name each. Turn 'my mom', 'Dad', 'Grandpa', 'my sister' into the full name "
            "from the family list when it clearly matches. If they say 'me' or 'I', use the speaker's own name. If they give only a first name "
            "and it clearly matches one person, use that full name; otherwise write the name exactly as said. Never invent a name or add someone "
            "they did not mention. 'Unknown' people are left out.\n"
            "- year: just the year (1975), a decade (1970s) or a range (1975-1976), only if they said or clearly implied one. Otherwise ''.\n"
            "- place: where it was taken, as they said it. Otherwise ''.\n"
            "- note: what is going on in the photo and any story worth keeping (the occasion, what was happening, who took it), "
            "in plain sentences close to their own words; keep every detail they gave. Otherwise ''.\n"
            "- cant_tell: true only if they said they don't know or gave nothing usable.\n"
            "- ask: ONE short, warm follow-up question only if something important is unclear (for example two people could both be meant). Otherwise ''.\n"
            "A face guess (if given below) was shown to them as a question; use those names ONLY if they confirm it, and drop any name they say is wrong."
        ) % (p["name"], family_sheet(cfg, p))
        user = ""
        d = body.draft or {}
        if d and any(d.get(k) for k in ("people", "year", "place", "note")):
            user += "The label so far: " + json.dumps({k: d.get(k) for k in ("people", "year", "place", "note")}, ensure_ascii=False) + \
                    "\nThey now add or correct this. Give the whole updated label.\n"
        if body.question:
            user += "You had just asked them: " + body.question[:300] + "\nTheir answer fixes the label; keep everything else as it was.\n"
        guess = lib.face_hints(lib.by_id(body.id))
        if guess and not d.get("people"):
            user += "Face guess, shown to them as a question: " + ", ".join(guess) + "\n"
        user += "They said: " + text
        payload = {"model": cfg.ollama_model, "stream": False, "think": cfg.ollama_think, "format": SCHEMA,
                   "options": {"temperature": 0.1}, "keep_alive": "30m",
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        try:
            async with gpu:
                async with httpx.AsyncClient(timeout=420.0) as c:
                    r = await c.post(cfg.ollama_url + "/api/chat", json=payload)
                    r.raise_for_status()
            out = json.loads(r.json()["message"]["content"])
        except Exception:
            raise HTTPException(status_code=502, detail="%s couldn't work that out just now. You can type it in yourself with Fix, or try again in a minute." % cfg.helper)
        return {"people": clean_people(out.get("people")), "year": norm_year(out.get("year", "")),
                "place": str(out.get("place", ""))[:120].strip(), "note": str(out.get("note", ""))[:1500].strip(),
                "cant_tell": bool(out.get("cant_tell")), "ask": str(out.get("ask", ""))[:300].strip()}

    @app.post("/api/photos/say")
    async def say(body: Say, request: Request):
        """Optional: your own text-to-speech server reads the helper's lines. Without one, the phone's own voice is used."""
        who(request)
        if not cfg.tts_url:
            raise HTTPException(status_code=404, detail="no voice server")
        text = re.sub(r"\s+", " ", body.text).strip()[:700]
        try:
            async with httpx.AsyncClient(timeout=40.0) as c:
                r = await c.post(cfg.tts_url, json={"text": text})
                r.raise_for_status()
        except Exception:
            raise HTTPException(status_code=502, detail="voice off")
        return Response(content=r.content, media_type=r.headers.get("content-type", "audio/mpeg"), headers={"Cache-Control": "no-store"})

    @app.get("/api/export.csv")
    async def export_csv(request: Request):
        p = who(request)
        if not p["admin"]:
            raise HTTPException(status_code=403, detail="Only an admin can download the labels.")
        return Response(content=export_text(lib), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="photo-labels.csv"'})

    return app


def export_text(lib):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["file", "people", "year", "place", "story", "named_by", "when", "checked", "set_aside", "skipped"])
    labs = lib.labels()
    for rel in lib.files():
        l = labs.get(rel) or {}
        w.writerow([rel, "; ".join(l.get("people", [])), l.get("year", ""), l.get("place", ""), l.get("note", ""), l.get("by", ""),
                    l.get("when", ""), "yes" if l.get("checked") else "", "yes" if l.get("rejected") else "", "yes" if l.get("skipped") else ""])
    return buf.getvalue()


def main():
    args = sys.argv[1:]
    cfg_path = os.environ.get("NOP_CONFIG", str(HERE / "config.toml"))
    if "--config" in args:
        i = args.index("--config")
        cfg_path = args[i + 1]
        del args[i:i + 2]
    if not Path(cfg_path).exists():
        raise SystemExit("No config file at %s. Copy config.example.toml to config.toml and edit it." % cfg_path)
    cfg = Config(cfg_path)
    cmd = args[0] if args else "run"
    if cmd == "check":
        lib = Library(cfg)
        n = len(lib.files())
        print("Photos folder: %s (%d photos)" % (cfg.photos_dir, n))
        print("Data folder:   %s (%d labels)" % (cfg.data_dir, len(lib.labels())))
        print("People who sign in: %s" % ", ".join(p["name"] for p in cfg.people.values()))
        print("Family list: %d people" % len(cfg.family))
        try:
            r = httpx.get(cfg.ollama_url + "/api/tags", timeout=5)
            names = [m["name"] for m in r.json().get("models", [])]
            print("Ollama: %s (%s)" % ("model found" if cfg.ollama_model in names or cfg.ollama_model + ":latest" in names else
                                         "running, but model %s is not pulled: run  ollama pull %s" % (cfg.ollama_model, cfg.ollama_model), cfg.ollama_url))
        except Exception:
            print("Ollama: NOT reachable at %s. Start it, or fix [ollama] url." % cfg.ollama_url)
        if not n:
            print("Put your scanned photos in the photos folder (sub-folders are fine).")
        return
    if cmd == "export":
        out = args[1] if len(args) > 1 else "photo-labels.csv"
        Path(out).write_text(export_text(Library(cfg)), encoding="utf-8")
        print("Wrote %s" % out)
        return
    if cmd != "run":
        raise SystemExit(__doc__)
    import uvicorn
    print("%s %s on http://%s:%d  (photos: %s)" % (cfg.title, VERSION, cfg.host, cfg.port, cfg.photos_dir))
    uvicorn.run(make_app(cfg), host=cfg.host, port=cfg.port, log_level="warning")


if __name__ == "__main__":
    main()
