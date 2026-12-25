"""Renders film.html to video. Run `node launch/soundtrack.mjs` first.

Usage: python launch/render.py [--fps 60]
       python launch/render.py --stills 1.5,20 [--stills-dir DIR]
       python launch/render.py --music TRACK.mp3 --bpm 128 [--start 30]
The last form swaps in another track, from --start seconds in, and re-times the film to its tempo.
Add --sound-only to keep the pictures already rendered at that tempo and replace just the sound.
Add --until T to render only the pictures up to film second T, silently, as out/part.mp4.
Only use music you have permission for.
"""
import argparse
import asyncio
import re
import subprocess
import tempfile
from pathlib import Path

from playwright.async_api import async_playwright

HERE = Path(__file__).parent
WORKERS = 8
BLUR = 4  # Moments averaged into each frame, across half its length, like a film camera.

# What another track does during the film, in film seconds. The film starts at -LEAD. See film.html.
LEAD = 4
SILENT = (12.0, 14.0)  # The session expires.
MUFFLED = [(33.0, 36.0), (47.0, 49.0)]  # Waiting at the gate, until the stamp lands.
# How each fitted track is cut, as (film from, film to, track from), and how much to lift its intro.
TRACKS = {
    "electro-dreams": {"start": 0.02, "intro": 3.4,
                       "cuts": [(-4, 8, 64), (8, 52, 8), (52, 62, 36), (62, 82, 62)]},
}


def music_mix(speed: float, seconds: float, intro: float = 1.7,
              cuts: list[tuple[float, float, float]] | None = None) -> str:
    """ffmpeg filters that fit a track around the story and lay the sound effects over it."""
    def at(film: float) -> str:
        return f"{(film + LEAD) / speed:.4f}"

    parts, chain = cuts or [(-LEAD, 82, 0)], ""
    for i, (a, b, track) in enumerate(parts):
        # The fades are too short to hear, but they stop clicks at the joins.
        chain += (f"[t{i}]atrim={track / speed}:{(track + b - a) / speed},asetpts=PTS-STARTPTS,"
                  f"afade=t=in:d=0.004,afade=t=out:st={(b - a) / speed - 0.004}:d=0.004[p{i}];")
    splits, joins = ("".join(f"[{k}{i}]" for i in range(len(parts))) for k in "tp")
    muffled = "+".join(f"between(t,{at(a)},{at(b)})" for a, b in MUFFLED)
    off, back = map(at, SILENT)
    quiet = f"between(t,{at(8)},{at(16)})"  # The intro, before the first drop.
    level = f"if({quiet},{intro},1)*if(lt(t,{off}),1,if(lt(t,{back}),0,min(1,(t-{back})/1.5)))"
    return (f"[1:a]aresample=48000,asplit={len(parts)}{splits};{chain}{joins}concat=n={len(parts)}:v=0:a=1,"
            f"volume='{level}':eval=frame,asplit[x][y];"
            f"[x]volume='1-0.94*min(1,{muffled})':eval=frame[open];"
            f"[y]lowpass=f=320,lowpass=f=320,volume='0.5*min(1,{muffled})':eval=frame[shut];"
            f"[open][shut]amix=2:normalize=0,afade=t=out:st={seconds - 3.5:.3f}:d=3.5[m];"
            "[2:a]volume=0.6[e];[m][e]amix=2:duration=first:normalize=0,volume=0.8,"
            "alimiter=limit=0.89:level=0,aresample=48000[a]")


async def frames(times: list[float], folder: Path) -> None:
    async with async_playwright() as p:
        browser = await p.chromium.launch(args=["--allow-file-access-from-files"])

        async def work(offset: int) -> None:
            page = await browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on("pageerror", lambda e: print("page error:", e))
            await page.goto((HERE / "film.html").as_uri())
            await page.evaluate("ready")
            for i in range(offset, len(times), WORKERS):
                await page.evaluate("t => renderAt(t)", times[i])
                await page.screenshot(path=folder / f"{i:05}.jpg", type="jpeg", quality=95)

        await asyncio.gather(*(work(n) for n in range(WORKERS)))
        await browser.close()


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--stills")
    args.add_argument("--stills-dir", type=Path, default=HERE / "out" / "stills")
    args.add_argument("--fps", type=int, default=60)
    args.add_argument("--music", type=Path)
    args.add_argument("--bpm", type=float, default=120)
    args.add_argument("--start", type=float)
    args.add_argument("--sound-only", action="store_true")
    args.add_argument("--until", type=float)
    a = args.parse_args()
    if a.bpm != 120 and not a.music:
        args.error("--bpm needs --music")
    if a.stills:
        a.stills_dir.mkdir(parents=True, exist_ok=True)
        asyncio.run(frames([float(x) for x in a.stills.split(",")], a.stills_dir))
        return
    out = HERE / "out"
    speed = a.bpm / 120
    seconds = int(re.search(r"DURATION=(\d+)", (HERE / "film.html").read_text())[1]) / speed
    sound = ["-i", out / "soundtrack.wav"]
    mix = "[1:a]anull[a]"
    if a.music:
        fitted = dict(TRACKS.get(a.music.stem, {}))
        start = fitted.pop("start", 0) if a.start is None else a.start
        subprocess.run(["node", HERE / "soundtrack.mjs", str(a.bpm)], check=True)
        sound = ["-ss", str(start), "-i", a.music, "-i", out / "effects.wav"]
        mix = music_mix(speed, seconds, **fitted)
    film = out / "tested-mcp-launch.mp4"
    if a.sound_only:
        done = film.with_suffix(".new.mp4")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", film, *sound, "-filter_complex", mix,
                        "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k",
                        "-movflags", "+faststart", "-t", str(seconds), done], check=True)
        done.replace(film)
        return
    audio = ["-map", "[a]", "-c:a", "aac", "-b:a", "256k"]
    if a.until is not None:
        seconds, film, sound, mix, audio = (a.until + LEAD) / speed, out / "part.mp4", [], "", []
    times = [(i + k / BLUR / 2) / a.fps * speed - LEAD for i in range(round(seconds * a.fps)) for k in range(BLUR)]
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(frames(times, Path(tmp)))
        video = (f"[0:v]tmix=frames={BLUR},select='eq(mod(n,{BLUR}),{BLUR - 1})',setpts=N/{a.fps}/TB,"
                 "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[v]")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(a.fps * BLUR), "-i", f"{tmp}/%05d.jpg",
                        *sound, "-filter_complex", f"{video};{mix}".rstrip(";"), "-map", "[v]", *audio, "-r", str(a.fps),
                        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                        "-c:v", "libx264", "-crf", "17", "-preset", "medium",
                        "-movflags", "+faststart", "-t", str(seconds), film], check=True)


if __name__ == "__main__":
    main()
