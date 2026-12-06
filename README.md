# orchid

A blooming Phalaenopsis orchid drawn in ASCII characters that opens slowly in the dark, then reveals a short line of text.

- **Python (`app/orchid.py`)** builds the flower procedurally with NumPy: stem, leaves, bud, sepals, petals, lip, callus and column. Each part has its own soft edges, veins, shading and cast shadows, and its own timing. The engine outputs about 100 keyframes on an 84 × 77 character grid.
- **FastAPI (`app/main.py`)** serves the page and the scene (about 100 KB gzipped). The scene is computed once at startup.
- **Browser (`static/`)** plays the keyframes with `requestAnimationFrame`. It interpolates between keyframes, turns brightness into characters and colour, and adds the light, the glow and drifting dust. It also adds a gentle wind sway that bends the stalk from its base, a slow breathing of the open flower and a band of light that passes over the petals. The message is set in Italianno and is written in letter by letter behind a soft moving edge.

The whole piece runs for about 35 seconds. After that the flower keeps glowing and breathing until the page is closed. If the tab is hidden, the animation pauses, so the viewer never misses the bloom.

## Run it locally

You need Python 3.11 or newer.

```bash
cd orchids
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000 and watch the full bloom.

To test it on your phone, connect the phone to the same Wi‑Fi network. Then start the server with `--host 0.0.0.0` and open `http://<your-computer's-LAN-IP>:8000` on the phone.

Preview helpers:

- `http://localhost:8000/?t=24` jumps to second 24 of the timeline.
- `python -m app.orchid 30` prints the frame at second 30 in a true-colour terminal.

Tests:

```bash
pip install -r requirements-dev.txt
pytest -q
```

## Deploy it (Render, free)

Running it locally does **not** put it on the internet. To get a public HTTPS link:

1. **Put the code on GitHub.** Create a new repository at https://github.com/new. It can be private. Then push this folder:
   ```bash
   git init
   git add .
   git commit -m "orchid"
   git branch -M main
   git remote add origin https://github.com/<you>/orchid.git
   git push -u origin main
   ```
2. **Create a Render account** at https://render.com. Sign up with GitHub. The free plan needs no card.
3. In the Render dashboard, click **New → Blueprint**. Pick the repository. Render reads `render.yaml` and creates a free web service called `orchid`. Click **Apply**.
   - Manual alternative: choose **New → Web Service**, pick the repository, and enter these settings:
     - Runtime: Python
     - Build command: `pip install -r requirements.txt`
     - Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
4. Wait for the first build (about 2–4 minutes). Render then gives you a URL like `https://orchid-xxxx.onrender.com`. That link works on any phone or computer, and the viewer needs no account.
5. Every later `git push` to `main` redeploys the site automatically.

**Free-plan caveat:** a free Render service goes to sleep after 15 minutes with no visitors. The next visit then takes about 30–50 seconds to wake it, and the screen stays dark until it does. Before you send the link, open it yourself once to wake it up. You can also upgrade the service to the Starter plan so it never sleeps.

## Project layout

```
app/
  orchid.py      geometry, shading, timeline, keyframes (+ terminal preview)
  main.py        FastAPI app: /, /api/scene, /static, /healthz
static/
  index.html     canvas + message
  style.css      background, typography, letter fade
  orchid.js      playback, glow, particles, message reveal
tests/           scene + server checks
render.yaml      Render blueprint
requirements.txt
```

## Tuning

- Timing: `TIMELINE` in `app/orchid.py`. Keyframes cover `KEY_START`..`KEY_END`.
- Colours: `PALETTE` in `app/orchid.py`. The browser receives the palette from the server.
- Flower shape: the `SEPALS`, `PETALS` and `LEAVES` tables, plus `draw_lip`.
- Glow strength: the two `globalAlpha` values in `static/orchid.js`.
- Wind: `const sway` in `static/orchid.js` (amplitude in character widths).
