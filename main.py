import os
import json
import asyncio
import subprocess
import urllib.request
import edge_tts
import fal_client

VOICES = {
    "narrator": "hi-IN-MadhurNeural",
    "villain": "hi-IN-MadhurNeural",   # lower pitch applied below
    "female": "hi-IN-SwaraNeural"
}

SUB_COLORS = {
    "white": "&H00FFFFFF",
    "red": "&H00303BFF",
    "blue": "&H00F6B564"
}

def download_file(url, path):
    urllib.request.urlretrieve(url, path)

async def generate_voice(text, speaker, out_mp3):
    voice = VOICES.get(speaker, "hi-IN-MadhurNeural")
    pitch = "-12Hz" if speaker == "villain" else "+0Hz"
    rate = "-8%" if speaker == "villain" else "-3%"
    communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    await communicate.save(out_mp3)

def generate_image(prompt, style_prompt, aspect_ratio):
    size = "landscape_16_9" if aspect_ratio == "16:9" else "portrait_16_9"
    result = fal_client.subscribe(
        "fal-ai/flux/schnell",
        arguments={
            "prompt": f"{prompt}, {style_prompt}",
            "image_size": size,
            "num_inference_steps": 4
        }
    )
    return result["images"][0]["url"]

def animate_scene(image_url, motion_prompt, aspect_ratio):
    # Real walking, acting & camera movement via Image-to-Video API
    result = fal_client.subscribe(
        "fal-ai/kling-video/v1.6/standard/image-to-video",
        arguments={
            "prompt": motion_prompt,
            "image_url": image_url,
            "duration": "5",
            "aspect_ratio": aspect_ratio
        }
    )
    return result["video"]["url"]

def apply_lipsync(video_url, audio_path):
    # Upload local mp3 to fal storage and run real lip-sync
    audio_url = fal_client.upload_file(audio_path)
    result = fal_client.subscribe(
        "fal-ai/latentsync",
        arguments={
            "video_url": video_url,
            "audio_url": audio_url
        }
    )
    return result["video"]["url"]

def burn_subtitle(in_video, out_video, text, color_name):
    color = SUB_COLORS.get(color_name, SUB_COLORS["white"])
    srt_path = in_video.replace(".mp4", ".srt")
    with open(srt_path, "w", encoding="utf-8") as f:
        f.write(f"1\n00:00:00,000 --> 00:00:10,000\n{text}\n")

    style = f"FontName=Arial,FontSize=20,Bold=1,PrimaryColour={color},OutlineColour=&H00000000,Outline=2,Alignment=2,MarginV=30"
    subprocess.run([
        "ffmpeg", "-y", "-i", in_video,
        "-vf", f"subtitles={srt_path}:force_style='{style}'",
        "-c:a", "copy", out_video
    ], check=True)

async def main():
    os.makedirs("build", exist_ok=True)
    with open("story.json", "r", encoding="utf-8") as f:
        story = json.load(f)

    aspect = story.get("aspect_ratio", "16:9")
    style_prompt = story["style_prompt"]
    clip_list = []

    for scene in story["scenes"]:
        sid = scene["id"]
        print(f"Processing Scene {sid}...")

        audio_path = f"build/scene_{sid}.mp3"
        raw_vid = f"build/scene_{sid}_raw.mp4"
        sub_vid = f"build/scene_{sid}_sub.mp4"

        # 1. Hindi Voiceover (Free Edge-TTS)
        await generate_voice(scene["text"], scene["speaker"], audio_path)

        # 2. Claymation Scene Image
        img_url = generate_image(scene["image_prompt"], style_prompt, aspect)

        # 3. Image-to-Video (Real Walking / Movement)
        vid_url = animate_scene(img_url, scene["motion_prompt"], aspect)

        # 4. Real Lip-Sync (if enabled for scene)
        if scene.get("lipsync", False):
            vid_url = apply_lipsync(vid_url, audio_path)
            download_file(vid_url, raw_vid)
        else:
            temp_vid = f"build/scene_{sid}_silent.mp4"
            download_file(vid_url, temp_vid)
            subprocess.run([
                "ffmpeg", "-y", "-i", temp_vid, "-i", audio_path,
                "-c:v", "copy", "-c:a", "aac", "-shortest", raw_vid
            ], check=True)

        # 5. Burn Color-Coded Hinglish Subtitle
        burn_subtitle(raw_vid, sub_vid, scene["subtitle"], scene.get("sub_color", "white"))
        clip_list.append(sub_vid)

    # 6. Merge all scenes
    concat_file = "build/list.txt"
    with open(concat_file, "w") as f:
        for clip in clip_list:
            f.write(f"file '{os.path.abspath(clip)}'\n")

    merged = "build/merged.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0",
        "-i", concat_file, "-c", "copy", merged
    ], check=True)

    # 7. Mix Horror BGM (if bgm.mp3 exists)
    bgm = story.get("bgm_file", "bgm.mp3")
    final_out = "final_video.mp4"
    if os.path.exists(bgm):
        subprocess.run([
            "ffmpeg", "-y", "-i", merged, "-stream_loop", "-1", "-i", bgm,
            "-filter_complex", "[1:a]volume=0.18[bg];[0:a][bg]amix=inputs=2:duration=first:dropout_transition=2[aout]",
            "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", final_out
        ], check=True)
    else:
        os.rename(merged, final_out)

    print("Done! Video saved as final_video.mp4")

if __name__ == "__main__":
    asyncio.run(main())
