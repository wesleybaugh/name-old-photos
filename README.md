# Name Old Photos

**A phone page that lets grandparents put names on old family photos by just talking.**

You scan the old albums. They open one page on their phone, see one photo at a time, tap **Talk** and say
*"That's me and my brother at Grandma's house, about 1975, right after church."*
A local AI model turns that into **who / when / where / story**, they check it, tap **Save & Next**, and the next photo comes up.

Everything runs on your own computer. The photos, the names and the stories never go to the internet.

![The page on a phone: photo, the helper's question, name buttons, Talk button and the Save row, all on one screen](docs/screenshots/phone.png)

## Why it is built this way

It was made for parents in their 60s and 70s on Samsung phones, and every choice follows from that:

- **One screen, no scrolling.** The photo, the helper's question, the name buttons, the Talk button and the Save row always fit, on any phone from a small Galaxy to a Fold. Opening the keyboard shrinks the photo instead of scrolling the page.
- **Big, far-apart buttons.** Every button is at least 56 px tall with 12 px between them, so a thumb can't hit two at once.
- **Tap instead of type.** Each person gets their own name buttons, in their own words ("my husband Joe", "my grandson Sam"), plus decade and event buttons. Tap a few, then **Tell Rosie** (you pick the helper's name).
- **Or talk.** The Talk button uses the phone's own speech recognition. Saying "yes" saves.
- **Nothing is lost by a stray tap.** Saved, Skipped and Set aside each show an **Undo** for 8 seconds. Set aside asks first. A double tap can't save twice. Half-typed words survive the phone going to sleep.
- **Tap the photo to zoom.** Full screen, pinch, drag, double-tap, or **+** and **−**. **Turn** is in there for photos scanned sideways.
- **It asks good questions.** If a photo says 1975 but someone in it was born in 1992, the helper asks about it later ("Rosie has 1 question" in Menu).
- **Easy on the eyes.** Atkinson Hyperlegible (a font made for low vision), 7:1 contrast, light and dark, and a **Bigger letters** button in Menu.

| Answer card | Zoom | Fold opened / tablet |
|---|---|---|
| ![Answer card](docs/screenshots/card.png) | ![Zoom](docs/screenshots/zoom.png) | ![Wide screen](docs/screenshots/wide.png) |

## What you need

- A computer that stays on at home (Linux, Mac, or Windows with WSL) with **Python 3.11+**.
- **[Ollama](https://ollama.com)** with a chat model. `qwen3:8b` works on most graphics cards with 8 GB or more; bigger models are better with names. No graphics card works too, just slower.
- Your scanned photos in a folder (JPEG, PNG, TIFF, WebP). Sub-folders are fine.
- The phones on the same Wi-Fi (or on a private network like Tailscale when away from home).

## Set it up

```bash
git clone https://github.com/wesleybaugh/name-old-photos.git
cd name-old-photos
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
ollama pull qwen3:8b
cp config.example.toml config.toml
```

Open `config.toml` and change it for your family:

1. **`photos_dir`**: where your scans are.
2. **`[[family]]`**: everyone who might be in the photos, with birth years if you know them. The AI uses this to turn "my mom" into a full name.
3. **`[[people]]`**: who signs in, each with a **passcode** and their own name buttons.

Then check it and start it:

```bash
.venv/bin/python app.py check
.venv/bin/python app.py
```

Open `http://THIS-COMPUTER'S-IP:8420` on a phone, tap your name, type your passcode.
On Android, Chrome's menu **⋮ → Add to Home screen** makes it an app icon.

### The microphone on a home network

Phones only allow the microphone on secure (https) pages. On plain `http://` at home, the **Talk** button tells people to use the microphone key on their keyboard instead, which works everywhere. To get the big Talk button working, either:

- put it behind https (for example `tailscale serve --bg 8420` gives you an https address on your tailnet), or
- in Chrome on each phone, open `chrome://flags`, find **Insecure origins treated as secure**, add `http://THIS-COMPUTER'S-IP:8420`, and restart Chrome.

### Keep it running

An example systemd service is in [`docs/name-old-photos.service`](docs/name-old-photos.service).

## Where the names go

- `data/labels.json` holds one entry per photo: `people`, `year`, `place`, `note` (the story), who named it and when. Your photo files are never changed.
- `data/turns.json` remembers photos that were turned.
- `python app.py export labels.csv` writes everything to a spreadsheet. People marked `admin = true` can also download it at `/api/export.csv`.

Back up the `data` folder with your photos.

## Optional extras

- **Your own voice for the helper.** Set `[voice] url` to a text-to-speech server that takes `POST {"text": "..."}` and answers with audio. Without one, the phone's own voice reads the lines (people can switch it off in Menu).
- **Face guesses.** If you run face matching (Immich, digiKam and so on), write `data/face-hints.json` as `{"folder/photo.jpg": {"names": ["Ann Hale"]}}`. Those people's buttons move to the front with a star, and the helper asks "I think I see Ann here. Is that right?" It only ever suggests; people confirm.
- **Notes on photos.** A sub-folder with words in its name (`Grandma album 3`) shows that name on its photos. Folders named like scanner numbers (`20240101_001`) are ignored.
- **Inside a home-screen portal.** The page also fits inside another app's frame (it hides its own header there) and offers `window.hhReadText()` so a portal's "read this to me" button reads the helper's line instead of every button.

## Privacy and safety

- Runs entirely on your computer. The only outside requests are the ones *you* configure (Ollama and the optional voice server, normally on the same machine).
- Passcodes live in `config.toml` in plain text. Keep that file private, and don't put the app on the open internet; use your home network or a private one like Tailscale.
- Sign-in cookies are signed with a random key kept in `data/.secret`. Eight wrong passcodes in ten minutes locks that name for ten minutes.

## Tests

```bash
.venv/bin/python -m pip install pytest && .venv/bin/python -m pytest tests     # the Python parts
npm install && npx playwright install chromium && npm test                     # the phone page, in a real browser
```

The browser tests start the app with pretend photos and a stand-in AI, then check on nine screen sizes (small phones, a Fold front and opened, a phone on its side, a PC) that the page never scrolls, every button is at least 56 px and nothing covers anything, and walk every button: chips, Tell, Fix, Save, Undo, Skip, Set aside, Talk, "yes", zoom, pinch, Turn, the phone's Back button, the questions, sign-in and export.

## License

MIT. The bundled Atkinson Hyperlegible font is under the SIL Open Font License.
