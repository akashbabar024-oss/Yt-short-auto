import asyncio
import base64
import json
import os
import random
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
SESSION.headers.update({"User-Agent": "Mozilla/5.0 (compatible; AutoHorrorShort/3.0)"})

USE_GEMINI_TTS = True
USE_GTTS_FALLBACK = False
GTTS_READY = False

GHOST_STORY_TOPICS = [
    "Naale Ba (1990s Karnataka legend of the midnight spirit knocking in a loved one's voice — a late-night villager forgets to write 'Naale Ba' on his door)",
    "Pichal Peri (Himalayan and North Indian legend of a mysterious woman asking for a lift on a foggy forest road whose feet are twisted backwards)",
    "Nishi Daak (Bengal folklore of the midnight entity that calls your name twice in your mother's voice from outside the house to lure you into the dark)",
    "Munjya (Konkan and Maharashtra legend of the restless spirit trapped inside an ancient peepal tree near a lonely village well after sunset)",
    "Kalliyankattu Neeli / Yakshi (Kerala horror legend of a pale woman in a white saree waiting under pala trees on a moonless night, asking a traveler for betel lime)",
    "Chudail at the Peepal Crossroads (classic Indian rural ghost legend of a vengeful spirit lurking at a silent village chauraha at 2 AM)",
    "Brahmarakshasa (dark Indian mythology legend of a cursed ancient scholar-demon guarding an abandoned banyan tree and ruins, testing an arrogant night traveler)",
    "Vetala (Indian mythological horror story of a cremation-ground spirit hanging upside down from a dark tree who traps a lone traveler with a terrifying riddle)",
    "Pishacha (Vedic dark mythology story of a shadowy shape-shifting spirit at a desolate crossroads that creates terrifying illusions to feed on fear)",
    "Skondhokata (Bengal ghost legend of the headless phantom wandering near lonely railway tracks at midnight searching for its missing head)",
    "Dayan of the Abandoned Haveli (North Indian folklore of a sinister dark-magic spirit watching villagers from a crumbling ancestral haveli on Amavasya night)",
    "Dakini of the Smashan (dark Indian tantrik folklore of an eerie supernatural figure glimpsed near an old river cremation ground during a lunar eclipse)",
    "Gechho Bhoot (Bengal folklore of a trickster tree-dwelling ghost lurking in lonely bamboo groves and whispering to villagers walking home late)",
    "Bura Dangoria (Assam folklore of a tall white-clad spirit on a ghostly horse guarding ancient village namghars and punishing anyone who disrespects the night)",
    "Shankhchunni (Bengal horror legend of a spirit wearing white conch bangles haunting lonely village ponds and old mango orchards after dark)",
]

HORROR_FACT_TOPICS = [
    "Bhangarh Fort, Rajasthan (ASI warning forbidding entry after sunset, Tantrik Singhia's curse on Princess Ratnavati, and eerie sounds inside the ruins)",
    "Kuldhara Village, Rajasthan (how 84 Paliwal Brahmin villages vanished overnight in 1825 and the chilling curse that keeps the village uninhabited)",
    "Shaniwar Wada, Pune (the tragic murder of young Peshwa Narayanrao and why locals claim full-moon nights echo with 'Kaka mala vachva')",
    "Dumas Beach, Gujarat (the black-sand beach once used as a cremation ground where midnight walkers hear unexplained whispers warning them to leave)",
    "Begunkodor Ghost Station, West Bengal (the railway station shut down for 42 years after railway staff spotted a white-clad figure running beside night trains)",
    "Dow Hill, Kurseong (the misty Death Road in Darjeeling known for silent footsteps in the pine forest and sightings of a headless boy)",
    "Roopkund Skeleton Lake, Uttarakhand (hundreds of ancient human skeletons beneath the frozen Himalayan lake and the dark local legend of Goddess Nanda Devi's wrath)",
    "Lambi Dehar Mines, Mussoorie (abandoned foggy limestone mines where thousands of workers died and eerie cries still echo through the hills)",
    "Feroz Shah Kotla, Delhi (the 14th-century ruined fort where people leave handwritten letters in dark chambers believing ancient Jinns live inside)",
    "Agrasen ki Baoli, Delhi (the silent 108-step ancient stepwell where visitors report an eerie pull toward the dark water and footsteps following them)",
    "Aleya Ghost Lights, West Bengal (mysterious glowing orbs hovering over dark marshes that lure night fishermen deeper into the swamps)",
    "GP Block, Meerut (the abandoned two-story bungalow famous for repeated sightings of ghostly figures sitting silently by candlelight)",
]


def build_prompt() -> tuple[str, str, str]:
    is_story = random.random() < 0.65
    if is_story:
        mode = "GHOST STORY"
        topic = random.choice(GHOST_STORY_TOPICS)
        prompt = f"""
Create one spine-chilling, cinematic Hindi YouTube Short **HORROR STORY** (40-50 seconds) based on this Indian ghost legend:
LEGEND & STORY SEED: {topic}

Return ONLY valid JSON with this exact structure:
{{
  "title": "Catchy Hindi or Hinglish horror story title mentioning the ghost legend #shorts #horror",
  "description": "2 short chilling lines in Hinglish teasing this Indian ghost story + 4 hashtags (#indianhorror #ghoststory #horrorstories #shorts)",
  "scenes": [
    {{
      "narration_hi": "Gripping Hindi horror story narration in pure Devanagari script (16-22 words)",
      "image_prompt": "Detailed English prompt for a vertical 9:16 dark cinematic 3D animated / dark anime Indian horror illustration, eerie moonlight, fog, authentic Indian rural/haveli setting, scary shadows, no text, no watermark"
    }}
  ]
}}

Rules:
- Exactly 5 scenes telling ONE continuous scary story (do NOT write like a textbook or Wikipedia list).
- Scene 1: Instant hook setting the eerie night moment (grab attention in 3 seconds).
- Scenes 2-4: Build real tension as the character realizes which Indian legend ghost they are facing.
- Scene 5: Shocking, goosebumps-inducing twist ending.
- narration_hi must be natural spoken storytelling Hindi in pure Devanagari script (short dramatic sentences, zero English words).
- Keep the character, ghost appearance, and night setting consistent across all 5 image_prompts.
"""
    else:
        mode = "HORROR FACTS"
        topic = random.choice(HORROR_FACT_TOPICS)
        prompt = f"""
Create one chilling, high-retention Hindi YouTube Short **HORROR FACTS / MYSTERY** script (40-50 seconds) based on this real Indian haunted legend:
TOPIC: {topic}

Return ONLY valid JSON with this exact structure:
{{
  "title": "Catchy Hindi or Hinglish horror fact title mentioning the place/legend #shorts #horror",
  "description": "2 short mysterious lines in Hinglish about this Indian horror mystery + 4 hashtags (#horrorfacts #indianhorror #hauntedindia #shorts)",
  "scenes": [
    {{
      "narration_hi": "Punchy mysterious Hindi narration in pure Devanagari script (16-22 words)",
      "image_prompt": "Detailed English prompt for a vertical 9:16 dark cinematic 3D animated / dark anime Indian horror illustration, eerie moonlight, mist, authentic Indian monument/village atmosphere, no text, no watermark"
    }}
  ]
}}

Rules:
- Exactly 5 scenes.
- Scene 1: Jaw-dropping mystery hook ("Kya aap jaante hain..." or shocking eerie fact right away).
- Scenes 2-4: Reveal 3 real eerie facts, local folklore, and unexplained incidents linked to this place/legend.
- Scene 5: Unsettling closing twist or haunting warning that makes viewers comment.
- narration_hi must be natural spoken Hindi in pure Devanagari script (crisp dramatic lines, zero English words).
- Keep visual atmosphere consistent across all 5 image_prompts.
"""
    return mode, topic, prompt


def run_cmd(cmd: list[str], step_name: str):
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "Unknown error").strip()
        raise RuntimeError(f"{step_name} failed: {err[-600:]}")
    return res.stdout.strip()


def fetch_available_gemini_models() -> list[dict]:
    try:
        r = SESSION.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": GEMINI_KEY},
            timeout=(10, 20),
        )
        if r.ok:
            return r.json().get("models", [])
    except Exception as e:
        print(f"Model lookup skipped: {e}")
    return []


def get_gemini_text_models(all_models: list[dict]) -> list[str]:
    preferred = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.5-flash"]
    found = []
    for m in all_models:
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
    return ordered or preferred


def get_gemini_tts_models(all_models: list[dict]) -> list[str]:
    found = []
    for m in all_models:
        name = m.get("name", "").replace("models/", "")
        low = name.lower()
        methods = m.get("supportedGenerationMethods", [])
        if "generateContent" in methods and "gemini" in low and "tts" in low:
            found.append(name)
    found.sort(key=lambda n: ("flash" not in n.lower(), "pro" in n.lower(), n))
    return found or ["gemini-2.5-flash-preview-tts"]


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
        "title": str(data.get("title") or "Bharat Ka Darawna Rahasya #shorts #horror").strip(),
        "description": str(data.get("description") or "Asli Indian horror legend #shorts #horror #indianhorror").strip(),
        "scenes": valid_scenes[:5],
    }


def generate_story(text_models: list[str]) -> dict:
    mode, topic, prompt = build_prompt()
    print(f"Selected mode: {mode} | Topic: {topic.split('(')[0].strip()}")
    last_err = None

    for round_no in range(2):
        for model in text_models:
            print(f"Trying Gemini model: {model} (round {round_no + 1})")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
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

    print(f"Cloudflare failed for scene {idx + 1}, trying backup image generator...")
    encoded = urllib.parse.quote(prompt[:400], safe="")
    backup_url = f"https://image.pollinations.ai/prompt/{encoded}?width=768&height=1344&nologo=true&seed={random.randint(1, 9999)}"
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


def get_duration(media_path: Path) -> float:
    out = run_cmd(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        "ffprobe duration",
    )
    dur = float(out)
    if dur <= 0.4:
        raise RuntimeError(f"Media duration too short ({dur}s)")
    return dur


def try_gemini_tts(text: str, out_path: Path, tts_models: list[str]) -> bool:
    global USE_GEMINI_TTS
    if not USE_GEMINI_TTS or not tts_models:
        return False

    hard_failures = 0
    for model in tts_models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [
                {
                    "parts": [
                        {
                            "text": f"Say in a deep, natural, slow suspenseful Hindi horror storytelling voice: {text}"
                        }
                    ]
                }
            ],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {
                            "voiceName": "Charon"
                        }
                    }
                },
            },
        }

        for attempt in range(2):
            try:
                r = SESSION.post(
                    url,
                    headers={"x-goog-api-key": GEMINI_KEY, "Content-Type": "application/json"},
                    json=payload,
                    timeout=(15, 45),
                )
            except requests.RequestException as e:
                print(f"Gemini TTS network warning ({model}): {e}")
                time.sleep(2)
                continue

            if not r.ok:
                print(f"Gemini TTS warning ({model}, {r.status_code}): {r.text[:200]}")
                if r.status_code in (429, 500, 502, 503, 504):
                    time.sleep(4)
                    continue
                hard_failures += 1
                break

            try:
                parts = r.json()["candidates"][0]["content"]["parts"]
                inline = next((p["inlineData"] for p in parts if "inlineData" in p), None)
                if not inline or not inline.get("data"):
                    print(f"Gemini TTS warning ({model}): no audio data returned")
                    break

                raw = base64.b64decode(inline["data"])
                mime = str(inline.get("mimeType") or "audio/L16;rate=24000").lower()
                raw_file = out_path.with_suffix(".gemini_raw")
                raw_file.write_bytes(raw)

                try:
                    if "pcm" in mime or "l16" in mime:
                        rate_match = re.search(r"rate=(\d+)", mime)
                        rate = rate_match.group(1) if rate_match else "24000"
                        run_cmd(
                            [
                                "ffmpeg", "-y", "-loglevel", "error",
                                "-f", "s16le", "-ar", rate, "-ac", "1",
                                "-i", str(raw_file),
                                "-af", "aresample=44100,dynaudnorm",
                                "-c:a", "libmp3lame", "-b:a", "128k", "-ar", "44100", "-ac", "1",
                                str(out_path),
                            ],
                            "ffmpeg gemini pcm to mp3",
                        )
                    else:
                        run_cmd(
                            [
                                "ffmpeg", "-y", "-loglevel", "error",
                                "-i", str(raw_file),
                                "-af", "aresample=44100,dynaudnorm",
                                "-c:a", "libmp3lame", "-b:a", "128k", "-ar", "44100", "-ac", "1",
                                str(out_path),
                            ],
                            "ffmpeg gemini audio to mp3",
                        )
                finally:
                    raw_file.unlink(missing_ok=True)

                if out_path.exists() and out_path.stat().st_size > 1000 and get_duration(out_path) > 0.4:
                    print(f"Voice generated via Gemini Native TTS ({model})")
                    time.sleep(1.5)
                    return True
            except Exception as e:
                print(f"Gemini TTS decode warning ({model}): {e}")
                out_path.unlink(missing_ok=True)
                break

    if hard_failures >= len(tts_models):
        USE_GEMINI_TTS = False
        print("Gemini TTS unavailable on this key, falling back to Edge/gTTS.")
    return False


async def try_edge_tts(text: str, out_path: Path) -> bool:
    global USE_GTTS_FALLBACK
    if USE_GTTS_FALLBACK or edge_tts is None:
        return False

    attempts = [
        ("hi-IN-MadhurNeural", "-5%", "-4Hz"),
        ("hi-IN-SwaraNeural", "-4%", None),
    ]
    for voice, rate, pitch in attempts:
        try:
            out_path.unlink(missing_ok=True)
            kwargs = {"rate": rate}
            if pitch:
                kwargs["pitch"] = pitch
            comm = edge_tts.Communicate(text, voice, **kwargs)
            await asyncio.wait_for(comm.save(str(out_path)), timeout=20)
            if out_path.exists() and out_path.stat().st_size > 1000 and get_duration(out_path) > 0.4:
                print(f"Voice generated via edge-tts ({voice})")
                return True
        except Exception as e:
            print(f"edge-tts warning ({voice}): {e}")
            out_path.unlink(missing_ok=True)

    USE_GTTS_FALLBACK = True
    print("edge-tts blocked/unavailable, switching to clean gTTS fallback.")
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


def make_gtts_clean(text: str, out_path: Path):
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

    af = "aresample=44100,atempo=0.96,equalizer=f=220:width_type=o:width=1.5:g=3,lowpass=f=7500,dynaudnorm"
    try:
        run_cmd(
            [
                "ffmpeg", "-y", "-loglevel", "error",
                "-i", str(raw_mp3),
                "-af", af,
                "-c:a", "libmp3lame", "-b:a", "128k", "-ar", "44100", "-ac", "1",
                str(out_path),
            ],
            "ffmpeg clean gTTS polish",
        )
        get_duration(out_path)
    except Exception as e:
        print(f"Audio polish skipped, using raw gTTS: {e}")
        out_path.write_bytes(raw_mp3.read_bytes())
    finally:
        raw_mp3.unlink(missing_ok=True)


def make_tts(text: str, out_path: Path, tts_models: list[str]):
    if try_gemini_tts(text, out_path, tts_models):
        return
    if asyncio.run(try_edge_tts(text, out_path)):
        return
    make_gtts_clean(text, out_path)
    print("Voice generated via clean gTTS fallback")


def render_scene(img_path: Path, audio_path: Path, out_mp4: Path, idx: int):
    dur = get_duration(audio_path) + 0.40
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


def generate_horror_bgm(total_dur: float, out_bgm: Path):
    fade_out = max(total_dur - 2.2, 0.5)
    fc = (
        "[0:a]volume=0.45[d1];"
        "[1:a]volume=0.35[d2];"
        "[2:a]volume=0.07,tremolo=f=0.18:d=0.70[d3];"
        "[3:a]highpass=f=90,lowpass=f=360,tremolo=f=0.22:d=0.65,volume=0.32[wind];"
        "[d1][d2][d3][wind]amix=inputs=4:duration=first:dropout_transition=0,"
        "aecho=0.8:0.85:120|240:0.35|0.25,lowpass=f=1200,"
        f"afade=t=in:st=0:d=1.5,afade=t=out:st={fade_out:.2f}:d=2.2,"
        "volume=1.6[bgm]"
    )
    run_cmd(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "lavfi", "-t", f"{total_dur:.2f}", "-i", "sine=frequency=55:sample_rate=44100",
            "-f", "lavfi", "-t", f"{total_dur:.2f}", "-i", "sine=frequency=56.5:sample_rate=44100",
            "-f", "lavfi", "-t", f"{total_dur:.2f}", "-i", "sine=frequency=155.56:sample_rate=44100",
            "-f", "lavfi", "-t", f"{total_dur:.2f}", "-i", "anoisesrc=color=pink:sample_rate=44100",
            "-filter_complex", fc,
            "-map", "[bgm]",
            "-c:a", "libmp3lame", "-b:a", "128k", "-ar", "44100", "-ac", "2",
            str(out_bgm),
        ],
        "ffmpeg horror bgm synth",
    )


def add_bgm(video_in: Path, video_out: Path, work_dir: Path) -> Path:
    try:
        total_dur = get_duration(video_in)
        fade_out = max(total_dur - 2.2, 0.5)
        custom_bgm = Path("bgm.mp3")

        if custom_bgm.exists() and custom_bgm.stat().st_size > 10000:
            print("Mixing custom bgm.mp3 from repo...")
            fc = (
                "[0:a]aresample=44100,volume=2.0[v];"
                f"[1:a]aresample=44100,afade=t=in:st=0:d=1.5,afade=t=out:st={fade_out:.2f}:d=2.2,volume=0.40[b];"
                "[v][b]amix=inputs=2:duration=first:dropout_transition=0,alimiter=limit=0.95[aout]"
            )
            cmd = [
                "ffmpeg", "-y", "-loglevel", "error",
                "-i", str(video_in),
                "-stream_loop", "-1", "-i", str(custom_bgm),
                "-filter_complex", fc,
                "-map", "0:v:0", "-map", "[aout]",
                "-t", f"{total_dur:.3f}",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
                "-movflags", "+faststart",
                str(video_out),
            ]
        else:
            print("Generating built-in dark horror drone & night wind BGM...")
            bgm_path = work_dir / "horror_bgm.mp3"
            generate_horror_bgm(total_dur, bgm_path)
            fc = (
                "[0:a]aresample=44100,volume=2.0[v];"
                "[1:a]aresample=44100,volume=0.55[b];"
                "[v][b]amix=inputs=2:duration=first:dropout_transition=0,alimiter=limit=0.95[aout]"
            )
            cmd = [
                "ffmpeg", "-y", "-loglevel", "error",
                "-i", str(video_in),
                "-i", str(bgm_path),
                "-filter_complex", fc,
                "-map", "0:v:0", "-map", "[aout]",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
                "-movflags", "+faststart",
                str(video_out),
            ]

        run_cmd(cmd, "ffmpeg mix horror bgm")
        return video_out
    except Exception as e:
        print(f"BGM mix skipped (using narration only): {e}")
        return video_in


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
        all_models = fetch_available_gemini_models()
        text_models = get_gemini_text_models(all_models)
        tts_models = get_gemini_tts_models(all_models)

        print("Step 1/5: Generating Indian ghost story / horror facts script...")
        story = generate_story(text_models)
        scenes = story["scenes"]
        print(f"Title: {story['title']} ({len(scenes)} scenes)")

        clips = []
        for i, scene in enumerate(scenes):
            print(f"Step 2/5: Scene {i + 1}/{len(scenes)} (image + voice + clip)...")
            img = generate_image(scene["image_prompt"], work, i)
            aud = work / f"scene_{i}.mp3"
            make_tts(scene["narration_hi"], aud, tts_models)
            clip = work / f"clip_{i}.mp4"
            render_scene(img, aud, clip, i)
            clips.append(clip)

        print("Step 3/5: Merging final 9:16 horror video...")
        merged_mp4 = work / "merged_no_bgm.mp4"
        concat_scenes(clips, merged_mp4, work)

        print("Step 4/5: Adding dark horror BGM...")
        final_mp4 = add_bgm(merged_mp4, work / "horror_short.mp4", work)

        print("Step 5/5: Sending to Telegram bot...")
        caption = f"{story['title']}\n\n{story['description']}"
        send_to_telegram(final_mp4, caption)


if __name__ == "__main__":
    main()
