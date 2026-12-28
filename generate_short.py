import asyncio
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

import requests

try:
    import edge_tts
except ImportError:
    edge_tts = None


def clean_env(name: str) -> str:
    val = os.environ.get(name, "")
    cleaned = re.sub(r"\s+", "", val)
    if not cleaned:
        raise RuntimeError(f"Missing or empty GitHub Secret: {name}")
    return cleaned


GEMINI_KEY = clean_env("GEMINI_API_KEY")
CF_ACCOUNT_ID = clean_env("CF_ACCOUNT_ID")
CF_API_TOKEN = clean_env("CF_API_TOKEN")
TG_BOT_TOKEN = clean_env("TELEGRAM_BOT_TOKEN")
TG_CHAT_ID = clean_env("TELEGRAM_CHAT_ID")

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mozilla/5.0 (compatible; AutoHorrorShort/1.0)"})

USE_GTTS_FALLBACK = False
GTTS_READY = False

PROMPT = """
Create one original, spine-chilling Hindi rural/folklore horror story for a 40-50 second YouTube Short (inspired by Indian haunted village mysteries, eerie night roads, or cursed havelis).
Return ONLY valid JSON with this exact structure:
{
  "title": "Catchy Hindi or Hinglish horror title #shorts #horror",
  "description": "2 short lines in Hinglish + 4 hashtags",
  "scenes": [
    {
      "narration_hi": "Short scary Hindi line in Devanagari script (18-24 words)",
      "image_prompt": "Detailed English prompt for a vertical 9:16 dark atmospheric 3D animated horror illustration, eerie moonlight, fog, cinematic lighting, no text, no watermark"
    }
  ]
}
Rules:
- Exactly 5 scenes.
- Scene 1 must be a strong hook. Scene 5 must be a creepy twist ending.
- narration_hi must be pure Devanagari Hindi (natural spoken style, no English words).
- image_prompt must be in English, horror mood, consistent village/haveli setting across scenes.
"""


def run_cmd(cmd: list[str], step_name: str):
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "Unknown error").strip()
        raise RuntimeError(f"{step_name} failed: {err[-600:]}")
    return res.stdout.strip()


def get_gemini_models() -> list[str]:
    preferred = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.5-flash"]
    try:
        r = SESSION.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": GEMINI_KEY},
            timeout=(10, 20),
        )
        if r.ok:
            found = []
            for m in r.json().get("models", []):
                name = m.get("name", "").replace("models/", "")
                low = name.lower()
                methods = m.get("supportedGenerationMethods", [])
                if (
                    "generateContent" in methods
                    and "gemini" in low
                    and "flash" in low
                    and not any(x in low for x in ["tts", "image", "audio", "embedding", "live", "2.5", "2.0", "1.5"])
                ):
                    found.append(name)
            found.sort(key=lambda n: ("preview" in n.lower() or "exp" in n.lower(), n))
            avail = set(found)
            ordered = [m for m in preferred if m in avail]
            for m in found:
                if m not in ordered:
                    ordered.append(m)
            if ordered:
                return ordered
    except Exception as e:
        print(f"Model lookup skipped: {e}")
    return preferred


def extract_json(text: str) -> dict:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def validate_story(data: dict) -> dict | None:
    scenes = data.get("scenes")
    if not isinstance(scenes, list) or len(scenes) < 3:
        return None
    valid_scenes = []
    for s in scenes:
        if not isinstance(s, dict):
            continue
        nar = str(s.get("narration_hi") or "").strip()
        prm = str(s.get("image_prompt") or "").strip()
        if nar and prm:
            valid_scenes.append({"narration_hi": nar, "image_prompt": prm})
    if len(valid_scenes) < 3:
        return None
    return {
        "title": str(data.get("title") or "Raat Ka Rahasya #shorts #horror").strip(),
        "description": str(data.get("description") or "Asli horror kahani #shorts #horror #hindistory").strip(),
        "scenes": valid_scenes[:5],
    }


def generate_story() -> dict:
    models = get_gemini_models()
    last_err = None
    for round_no in range(2):
        for model in models:
            print(f"Trying Gemini model: {model} (round {round_no + 1})")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            payload = {
                "contents": [{"parts": [{"text": PROMPT}]}],
                "generationConfig": {
                    "temperature": 0.9,
                    "maxOutputTokens": 2048,
                    "responseMimeType": "application/json",
                },
            }
            try:
                r = SESSION.post(
                    url,
                    headers={"x-goog-api-key": GEMINI_KEY, "Content-Type": "application/json"},
                    json=payload,
                    timeout=(15, 45),
                )
            except requests.RequestException as e:
                last_err = f"{model} network error: {e}"
                print(f"Gemini warning -> {last_err}")
                continue

            if not r.ok:
                last_err = f"{model} ({r.status_code}): {r.text[:250]}"
                print(f"Gemini warning -> {last_err}")
                continue

            try:
                text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                parsed = validate_story(extract_json(text))
                if parsed:
                    return parsed
                last_err = f"{model}: missing valid scenes in JSON"
            except Exception as e:
                last_err = f"{model} parse error: {e}"
                print(f"Gemini warning -> {last_err}")

        if round_no == 0:
            print("Waiting 5s before Gemini retry round...")
            time.sleep(5)

    raise RuntimeError(f"All Gemini models failed. Last error: {last_err}")


def detect_image_ext(raw: bytes) -> str | None:
    if len(raw) < 4000:
        return None
    if raw[:2] == b"\xff\xd8":
        return ".jpg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return ".webp"
    return None


def generate_image(prompt: str, out_dir: Path, idx: int) -> Path:
    cf_models = [
        "@cf/black-forest-labs/flux-1-schnell",
        "@cf/bytedance/stable-diffusion-xl-lightning",
        "@cf/stabilityai/stable-diffusion-xl-base-1.0",
    ]
    last_err = None

    for model in cf_models:
        url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{model}"
        for attempt in range(2):
            try:
                r = SESSION.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {CF_API_TOKEN}",
                        "Content-Type": "application/json",
                    },
                    json={"prompt": prompt},
                    timeout=(15, 60),
                )
            except requests.RequestException as e:
                last_err = f"{model} network error: {e}"
                print(f"Cloudflare warning -> {last_err}")
                time.sleep(2)
                continue

            if not r.ok:
                last_err = f"{model} ({r.status_code}): {r.text[:250]}"
                print(f"Cloudflare warning -> {last_err}")
                if r.status_code in (429, 500, 502, 503, 504):
                    time.sleep(3)
                    continue
                break

            try:
                ctype = r.headers.get("Content-Type", "").lower()
                if "application/json" in ctype:
                    img_b64 = r.json().get("result", {}).get("image")
                    if not img_b64:
                        last_err = f"{model}: missing base64 image in JSON"
                        break
                    raw = base64.b64decode(img_b64)
                else:
                    raw = r.content
            except Exception as e:
                last_err = f"{model} decode error: {e}"
                break

            ext = detect_image_ext(raw)
            if not ext:
                last_err = f"{model}: invalid image bytes ({len(raw)})"
                break

            out_path = out_dir / f"scene_{idx}{ext}"
            out_path.write_bytes(raw)
            print(f"Scene {idx + 1} image generated via {model}")
            return out_path

    # Backup fallback if all Cloudflare models fail temporarily
    print(f"Cloudflare failed for scene {idx + 1}, trying backup image generator...")
    encoded = urllib.parse.quote(prompt[:400], safe="")
    backup_url = f"https://image.pollinations.ai/prompt/{encoded}?width=768&height=1344&nologo=true&seed={idx + 42}"
    for attempt in range(2):
        try:
            r = SESSION.get(backup_url, timeout=(15, 60))
            if r.ok:
                ext = detect_image_ext(r.content)
                if ext:
                    out_path = out_dir / f"scene_{idx}{ext}"
                    out_path.write_bytes(r.content)
                    print(f"Scene {idx + 1} image generated via Pollinations backup")
                    return out_path
        except requests.RequestException as e:
            last_err = f"Pollinations backup error: {e}"
            time.sleep(3)

    raise RuntimeError(f"Image generation failed for scene {idx + 1}. Last error: {last_err}")


def get_duration(audio_path: Path) -> float:
    out = run_cmd(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        "ffprobe duration",
    )
    dur = float(out)
    if dur <= 0.4:
        raise RuntimeError(f"Audio too short ({dur}s)")
    return dur


async def try_edge_tts(text: str, out_path: Path) -> bool:
    global USE_GTTS_FALLBACK
    if USE_GTTS_FALLBACK or edge_tts is None:
        return False

    attempts = [
        ("hi-IN-MadhurNeural", "-6%", "-6Hz"),
        ("hi-IN-SwaraNeural", None, None),
    ]
    for voice, rate, pitch in attempts:
        try:
            out_path.unlink(missing_ok=True)
            if rate and pitch:
                comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
            else:
                comm = edge_tts.Communicate(text, voice)
            await asyncio.wait_for(comm.save(str(out_path)), timeout=20)
            if out_path.exists() and out_path.stat().st_size > 1000 and get_duration(out_path) > 0.4:
                print(f"Voice generated via edge-tts ({voice})")
                return True
        except Exception as e:
            print(f"edge-tts warning ({voice}): {e}")
            out_path.unlink(missing_ok=True)

    USE_GTTS_FALLBACK = True
    print("Switching to gTTS horror voice for all scenes.")
    return False


def ensure_gtts():
    global GTTS_READY
    if GTTS_READY:
        return
    try:
        import gtts  # noqa: F401
    except ImportError:
        print("Installing gTTS fallback once...")
        run_cmd([sys.executable, "-m", "pip", "install", "--quiet", "gTTS"], "pip install gTTS")
    GTTS_READY = True


def make_gtts_horror(text: str, out_path: Path):
    ensure_gtts()
    from gtts import gTTS

    raw_mp3 = out_path.with_suffix(".raw.mp3")
    last_err = None
    for attempt in range(3):
        try:
            raw_mp3.unlink(missing_ok=True)
            gTTS(text=text, lang="hi", slow=False).save(str(raw_mp3))
            if raw_mp3.exists() and raw_mp3.stat().st_size > 1000 and get_duration(raw_mp3) > 0.4:
                break
        except Exception as e:
            last_err = e
            print(f"gTTS retry {attempt + 1}/3 failed: {e}")
            time.sleep(2)
    else:
        raise RuntimeError(f"gTTS fallback failed: {last_err}")

    af = "aresample=44100,asetrate=38808,aresample=44100,atempo=1.05,lowpass=f=7000,dynaudnorm"
    try:
        run_cmd(
            [
                "ffmpeg", "-y", "-loglevel", "error",
                "-i", str(raw_mp3),
                "-af", af,
                "-c:a", "libmp3lame", "-b:a", "128k", "-ar", "44100", "-ac", "1",
                str(out_path),
            ],
            "ffmpeg horror voice filter",
        )
        get_duration(out_path)
    except Exception as e:
        print(f"Horror audio filter skipped, using clean gTTS: {e}")
        out_path.write_bytes(raw_mp3.read_bytes())
    finally:
        raw_mp3.unlink(missing_ok=True)


def make_tts(text: str, out_path: Path):
    if asyncio.run(try_edge_tts(text, out_path)):
        return
    make_gtts_horror(text, out_path)
    print("Voice generated via gTTS horror fallback")


def render_scene(img_path: Path, audio_path: Path, out_mp4: Path, idx: int):
    dur = get_duration(audio_path) + 0.35
    fps = 25
    frames = max(int(round(dur * fps)), fps)
    fade_out = max(dur - 0.30, 0.10)

    if idx % 2 == 0:
        zp = f"zoompan=z='min(zoom+0.0007,1.15)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps={fps}"
    else:
        zp = f"zoompan=z='if(lte(on,1),1.15,max(1.0,zoom-0.0007))':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps={fps}"

    vf = (
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,"
        f"{zp},"
        "vignette=PI/5,"
        f"fade=t=in:st=0:d=0.30,fade=t=out:st={fade_out:.2f}:d=0.30,"
        "format=yuv420p"
    )
    run_cmd(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-i", str(img_path),
            "-i", str(audio_path),
            "-vf", vf,
            "-af", "apad",
            "-t", f"{dur:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
            "-r", str(fps), "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
            str(out_mp4),
        ],
        f"ffmpeg render scene {idx + 1}",
    )


def concat_scenes(clips: list[Path], out_mp4: Path, work_dir: Path):
    list_file = work_dir / "concat.txt"
    list_file.write_text("\n".join(f"file '{c.resolve()}'" for c in clips), encoding="utf-8")
    try:
        run_cmd(
            [
                "ffmpeg", "-y", "-loglevel", "error",
                "-f", "concat", "-safe", "0", "-i", str(list_file),
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
                "-movflags", "+faststart",
                str(out_mp4),
            ],
            "ffmpeg concat copy",
        )
    except RuntimeError as e:
        print(f"Fast concat fallback to re-encode: {e}")
        run_cmd(
            [
                "ffmpeg", "-y", "-loglevel", "error",
                "-f", "concat", "-safe", "0", "-i", str(list_file),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
                "-movflags", "+faststart",
                str(out_mp4),
            ],
            "ffmpeg concat re-encode",
        )


def send_to_telegram(video_path: Path, caption: str):
    size_mb = video_path.stat().st_size / (1024 * 1024)
    print(f"Uploading {size_mb:.2f} MB video to Telegram...")
    url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendVideo"
    last_err = None

    for attempt in range(3):
        try:
            with video_path.open("rb") as f:
                r = SESSION.post(
                    url,
                    data={
                        "chat_id": TG_CHAT_ID,
                        "caption": caption[:1000],
                        "supports_streaming": "true",
                        "width": "1080",
                        "height": "1920",
                    },
                    files={"video": (video_path.name, f, "video/mp4")},
                    timeout=(15, 120),
                )
            if r.ok:
                print("Video sent to Telegram successfully!")
                return
            last_err = f"HTTP {r.status_code}: {r.text[:300]}"
            if r.status_code in (429, 500, 502, 503, 504):
                print(f"Telegram retry {attempt + 1}/3 -> {last_err}")
                time.sleep(3)
                continue
            break
        except requests.RequestException as e:
            last_err = str(e)
            print(f"Telegram network retry {attempt + 1}/3 -> {last_err}")
            time.sleep(3)

    raise RuntimeError(f"Telegram sendVideo failed: {last_err}")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        print("Step 1/4: Generating Hindi horror script...")
        story = generate_story()
        scenes = story["scenes"]
        print(f"Title: {story['title']} ({len(scenes)} scenes)")

        clips = []
        for i, scene in enumerate(scenes):
            print(f"Step 2/4: Scene {i + 1}/{len(scenes)} (image + voice + clip)...")
            img = generate_image(scene["image_prompt"], work, i)
            aud = work / f"scene_{i}.mp3"
            make_tts(scene["narration_hi"], aud)
            clip = work / f"clip_{i}.mp4"
            render_scene(img, aud, clip, i)
            clips.append(clip)

        print("Step 3/4: Merging final 9:16 horror video...")
        final_mp4 = work / "horror_short.mp4"
        concat_scenes(clips, final_mp4, work)

        print("Step 4/4: Sending to Telegram bot...")
        caption = f"{story['title']}\n\n{story['description']}"
        send_to_telegram(final_mp4, caption)


if __name__ == "__main__":
    main()
