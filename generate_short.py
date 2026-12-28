import asyncio
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import edge_tts
import requests

def clean_env(name: str) -> str:
    return re.sub(r"\s+", "", os.environ[name])

GEMINI_KEY = clean_env("GEMINI_API_KEY")
CF_ACCOUNT_ID = clean_env("CF_ACCOUNT_ID")
CF_API_TOKEN = clean_env("CF_API_TOKEN")
TG_BOT_TOKEN = clean_env("TELEGRAM_BOT_TOKEN")
TG_CHAT_ID = clean_env("TELEGRAM_CHAT_ID")

USE_GTTS_FALLBACK = False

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
- narration_hi must be pure Devanagari Hindi (natural spoken style).
- image_prompt must be in English, horror mood, consistent setting across scenes.
"""

def get_gemini_models() -> list[str]:
    preferred = ["gemini-3.6-flash", "gemini-3.5-flash"]
    try:
        r = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": GEMINI_KEY},
            timeout=20,
        )
        if r.ok:
            found = []
            for m in r.json().get("models", []):
                name = m["name"].replace("models/", "")
                low = name.lower()
                methods = m.get("supportedGenerationMethods", [])
                if (
                    "generateContent" in methods
                    and "gemini" in low
                    and "flash" in low
                    and not any(x in low for x in ["tts", "image", "audio", "embedding", "live", "2.5"])
                ):
                    found.append(name)
            found.sort(key=lambda n: ("preview" in n.lower() or "exp" in n.lower(), "lite" in n.lower(), n))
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

def generate_story() -> dict:
    models = get_gemini_models()
    last_err = None
    for model in models:
        print(f"Trying Gemini model: {model}")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [{"parts": [{"text": PROMPT}]}],
            "generationConfig": {
                "temperature": 0.9,
                "responseMimeType": "application/json",
            },
        }
        r = requests.post(
            url,
            headers={"x-goog-api-key": GEMINI_KEY, "Content-Type": "application/json"},
            json=payload,
            timeout=60,
        )
        if not r.ok:
            last_err = f"{model} ({r.status_code}): {r.text[:250]}"
            print(f"Gemini warning -> {last_err}")
            continue
        try:
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            data = extract_json(text)
            if isinstance(data.get("scenes"), list) and len(data["scenes"]) >= 3:
                data["scenes"] = data["scenes"][:5]
                return data
            last_err = f"{model}: invalid JSON scenes"
        except Exception as e:
            last_err = f"{model} parse error: {e}"
            print(f"Gemini warning -> {last_err}")
    raise RuntimeError(f"All Gemini models failed. Last error: {last_err}")

def generate_image(prompt: str, out_dir: Path, idx: int) -> Path:
    models = [
        "@cf/black-forest-labs/flux-1-schnell",
        "@cf/bytedance/stable-diffusion-xl-lightning",
        "@cf/stabilityai/stable-diffusion-xl-base-1.0",
    ]
    last_err = None
    for model in models:
        url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{model}"
        r = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {CF_API_TOKEN}",
                "Content-Type": "application/json",
            },
            json={"prompt": prompt},
            timeout=90,
        )
        if not r.ok:
            last_err = f"{model} ({r.status_code}): {r.text[:250]}"
            print(f"Cloudflare warning -> {last_err}")
            continue

        ctype = r.headers.get("Content-Type", "").lower()
        if "application/json" in ctype:
            img_b64 = r.json().get("result", {}).get("image")
            if not img_b64:
                last_err = f"{model}: missing image in JSON"
                continue
            raw = base64.b64decode(img_b64)
        else:
            raw = r.content

        if len(raw) < 1000:
            last_err = f"{model}: image bytes too small ({len(raw)})"
            continue

        ext = ".jpg" if raw[:2] == b"\xff\xd8" else ".png"
        out_path = out_dir / f"scene_{idx}{ext}"
        out_path.write_bytes(raw)
        print(f"Scene {idx + 1} image generated via {model}")
        return out_path

    raise RuntimeError(f"Cloudflare image generation failed. Last error: {last_err}")

async def try_edge_tts(text: str, out_path: Path) -> bool:
    global USE_GTTS_FALLBACK
    if USE_GTTS_FALLBACK:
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
            await comm.save(str(out_path))
            if out_path.exists() and out_path.stat().st_size > 1000:
                print(f"Voice generated via edge-tts ({voice})")
                return True
        except Exception as e:
            print(f"edge-tts warning ({voice}): {e}")
            out_path.unlink(missing_ok=True)
    USE_GTTS_FALLBACK = True
    print("Switching to gTTS fallback for remaining scenes.")
    return False

def make_gtts_horror(text: str, out_path: Path):
    try:
        from gtts import gTTS
    except ImportError:
        print("Installing gTTS fallback...")
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet", "gTTS"],
            check=True,
        )
        from gtts import gTTS

    raw_mp3 = out_path.with_suffix(".raw.mp3")
    last_err = None
    for attempt in range(2):
        try:
            gTTS(text=text, lang="hi", slow=False).save(str(raw_mp3))
            if raw_mp3.exists() and raw_mp3.stat().st_size > 1000:
                break
        except Exception as e:
            last_err = e
            print(f"gTTS retry {attempt + 1}/2 failed: {e}")
    else:
        raise RuntimeError(f"gTTS fallback failed: {last_err}")

    af = "aresample=44100,asetrate=38808,aresample=44100,atempo=1.05,lowpass=f=7000"
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-loglevel", "error",
                "-i", str(raw_mp3),
                "-af", af,
                "-c:a", "libmp3lame", "-b:a", "128k", "-ar", "44100", "-ac", "1",
                str(out_path),
            ],
            check=True,
        )
    except Exception as e:
        print(f"Horror audio filter skipped, using raw gTTS: {e}")
        out_path.write_bytes(raw_mp3.read_bytes())
    finally:
        raw_mp3.unlink(missing_ok=True)

def make_tts(text: str, out_path: Path):
    ok = asyncio.run(try_edge_tts(text, out_path))
    if not ok:
        make_gtts_horror(text, out_path)
        print("Voice generated via gTTS horror fallback")

def get_duration(audio_path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        text=True,
    ).strip()
    return float(out)

def render_scene(img_path: Path, audio_path: Path, out_mp4: Path):
    dur = get_duration(audio_path) + 0.35
    fps = 25
    frames = max(int(round(dur * fps)), fps)
    vf = (
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,"
        f"zoompan=z='min(zoom+0.0007,1.15)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps={fps},"
        "format=yuv420p"
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-i", str(img_path),
            "-i", str(audio_path),
            "-vf", vf,
            "-af", "apad=pad_dur=0.35",
            "-t", f"{dur:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-r", str(fps),
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
            str(out_mp4),
        ],
        check=True,
    )

def concat_scenes(clips: list[Path], out_mp4: Path, work_dir: Path):
    list_file = work_dir / "concat.txt"
    list_file.write_text("\n".join(f"file '{c.resolve()}'" for c in clips), encoding="utf-8")
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
            "-movflags", "+faststart",
            str(out_mp4),
        ],
        check=True,
    )

def send_to_telegram(video_path: Path, caption: str):
    size_mb = video_path.stat().st_size / (1024 * 1024)
    print(f"Uploading {size_mb:.2f} MB video to Telegram...")
    with video_path.open("rb") as f:
        r = requests.post(
            f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendVideo",
            data={
                "chat_id": TG_CHAT_ID,
                "caption": caption[:1000],
                "supports_streaming": "true",
                "width": "1080",
                "height": "1920",
            },
            files={"video": (video_path.name, f, "video/mp4")},
            timeout=120,
        )
    if not r.ok:
        raise RuntimeError(f"Telegram sendVideo failed ({r.status_code}): {r.text[:300]}")
    print("Video sent to Telegram successfully!")

def main():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        print("Step 1/4: Generating Hindi horror script...")
        story = generate_story()
        scenes = story["scenes"]
        print(f"Title: {story.get('title')} ({len(scenes)} scenes)")

        clips = []
        for i, scene in enumerate(scenes):
            print(f"Step 2/4: Scene {i + 1}/{len(scenes)} (image + voice)...")
            img = generate_image(scene["image_prompt"], work, i)
            aud = work / f"scene_{i}.mp3"
            make_tts(scene["narration_hi"], aud)
            clip = work / f"clip_{i}.mp4"
            render_scene(img, aud, clip)
            clips.append(clip)

        print("Step 3/4: Merging final 9:16 video...")
        final_mp4 = work / "horror_short.mp4"
        concat_scenes(clips, final_mp4, work)

        print("Step 4/4: Sending to Telegram bot...")
        caption = f"{story.get('title', 'Horror Short')}\n\n{story.get('description', '')}"
        send_to_telegram(final_mp4, caption)

if __name__ == "__main__":
    main()
