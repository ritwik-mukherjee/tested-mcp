# Launch film

`film.html` draws every frame from the time alone: `renderAt(t)`. Open `film.html#play` in a browser to
preview it without sound. The film runs from -4 to 82 seconds at 120 bpm, so cuts sit on half-second beats.

| File | Job |
|---|---|
| `film.html` | All scenes, in order |
| `run.json`, `run.js` | The recorded runs, and the parts of them the film shows |
| `demo.py` | Records the runs. **Costs a few cents.** `demo.py film` only rebuilds `run.js`, for free |
| `shots.py` | Takes the licence portal screenshots in `shots/` |
| `soundtrack.mjs` | Makes the sound effects. It can also compose a plain backing track, which the film no longer uses |
| `render.py` | Renders the video with ffmpeg. Its docstring lists the options |

## Render it

Needs ffmpeg, Node and macOS fonts (Avenir Next, Menlo). A full render takes about 15 minutes.

```bash
python launch/render.py --music launch/music/electro-dreams.mp3
```

Two things are left out of the repository on purpose:

- **The music.** `music/README.md` says where to download it and what the licence allows.
- **`shots/real/`**, screenshots of 12 real public portals used in the opening, with emblems and
  photos of people blurred. The file names are in `film.html`. Without them those scenes show blank
  pages. To publish without the legal grey area, replace them with invented sites.

## Keep it honest

- The booking is a real Claude Opus 5.6 run. The gullible agent is a script, and a script approved the
  booking. The film says all of this on screen, and `demo.py` refuses to build it from a run that
  wouldn't support its claims.
- Real sites are shown only for context, and every problem shown was visible on them. Keep them clearly
  apart from the made-up portal, whose notice tries to con an AI.
- Use cases are labelled as ideas. Cost figures come from the Invoice Ninja benchmark.
