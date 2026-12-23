import base64
import hashlib
import os
import subprocess
from pathlib import Path
import requests
from studio.config import REGIONAL_SPEAKER_MAP, SAMPLES_DIR, SARVAM_API_KEY, SARVAM_SPEAKERS

SARVAM_URL = "https://api.sarvam.ai/text-to-speech"


def _resolve_speaker(speaker_id: str, language_code: str) -> str:
    # If the user chose a regional language (e.g. ta-IN, bn-IN) and the selected speaker
    # is an en-IN/hi-IN persona, keep it for en-IN/hi-IN or map cleanly if needed.
    if language_code in ("en-IN", "hi-IN"):
        return speaker_id
    # Check if speaker already matches the language prefix (e.g., _bn_ for bn-IN)
    lang_short = language_code.split("-")[0]
    if f"_{lang_short}_" in speaker_id:
        return speaker_id
    gender = "female"
    for sp in SARVAM_SPEAKERS:
        if sp["id"] == speaker_id:
            gender = sp["gender"]
            break
    return REGIONAL_SPEAKER_MAP.get(language_code, {}).get(gender, speaker_id)


def synthesize_sarvam(
    text: str,
    out_wav: Path,
    speaker: str = "ritu_en_reels",
    language_code: str = "en-IN",
    model: str = "bulbul:v4-flash",
    pace: float = 1.05,
) -> Path:
    if not SARVAM_API_KEY:
        raise RuntimeError("SARVAM_API_KEY is not configured in .env")

    resolved_speaker = _resolve_speaker(speaker, language_code)
    payload = {
        "inputs": [text],
        "target_language_code": language_code,
        "speaker": resolved_speaker,
        "model": model,
        "pace": pace,
        "enable_preprocessing": True,
    }
    headers = {
        "api-subscription-key": SARVAM_API_KEY,
        "Content-Type": "application/json",
    }
    resp = requests.post(SARVAM_URL, headers=headers, json=payload, timeout=60)
    if resp.status_code >= 400 and model == "bulbul:v4-flash":
        # Fallback to bulbul:v3 with base name if a specific persona+lang combo isn't supported
        base_speaker = resolved_speaker.split("_")[0]
        payload["model"] = "bulbul:v3"
        payload["speaker"] = base_speaker
        resp = requests.post(SARVAM_URL, headers=headers, json=payload, timeout=60)

    if resp.status_code >= 400:
        raise RuntimeError(f"Sarvam TTS failed ({resp.status_code}): {resp.text[:300]}")

    audios = resp.json().get("audios") or []
    if not audios:
        raise RuntimeError("Sarvam TTS returned empty audio list")
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    out_wav.write_bytes(base64.b64decode(audios[0]))
    return out_wav


def get_or_create_sample(speaker: str, language_code: str, text: str | None = None) -> Path:
    sample_texts = {
        "en-IN": "Welcome to Reels Studio. Your institution deserves to be seen online.",
        "hi-IN": "रील्स स्टूडियो में आपका स्वागत है। आपका संस्थान ऑनलाइन दिखने का हकदार है।",
        "bn-IN": "রিলস স্টুডিওতে স্বাগতম। আপনার প্রতিষ্ঠান অনলাইনে সবার সামনে আসা উচিত।",
        "ta-IN": "ரீல்ஸ் ஸ்டுடியோவிற்கு வரவேற்கிறோம். உங்கள் நிறுவனம் ஆன்லைனில் பிரகாசிக்கட்டும்.",
        "te-IN": "రీల్స్ స్టూడియోకు స్వాగతం. మీ సంస్థ ఆన్‌లైన్‌లో ప్రత్యేకంగా కనిపించాలి.",
        "mr-IN": "रील्स स्टुडिओमध्ये आपले स्वागत आहे. तुमची संस्था ऑनलाइन दिसायला हवी.",
        "gu-IN": "રીલ્સ સ્ટુડિયોમાં આપનું સ્વાગત છે. તમારી સંસ્થા ઓનલાઇન દેખાવી જોઈએ.",
        "kn-IN": "ರೀಲ್ಸ್ ಸ್ಟುಡಿಯೋಗೆ ಸ್ವಾಗತ. ನಿಮ್ಮ ಸಂಸ್ಥೆ ಆನ್‌ಲೈನ್‌ನಲ್ಲಿ ಕಾಣಿಸಬೇಕು.",
        "ml-IN": "റീൽസ് സ്റ്റുഡിയോയിലേക്ക് സ്വാഗതം. നിങ്ങളുടെ സ്ഥാപനം ഓൺലൈനിൽ തിളങ്ങട്ടെ.",
        "pa-IN": "ਰੀਲਜ਼ ਸਟੂਡੀਓ ਵਿੱਚ ਤੁਹਾਡਾ ਸੁਆਗਤ ਹੈ। ਤੁਹਾਡੀ ਸੰਸਥਾ ਆਨਲਾਈਨ ਦਿਖਣੀ ਚਾਹੀਦੀ ਹੈ।",
        "od-IN": "ରିଲ୍ସ ଷ୍ଟୁଡିଓକୁ ସ୍ୱାଗତ। ଆପଣଙ୍କ ଅନୁଷ୍ଠାନ ଅନଲਾਈନରେ ଦେଖାଯିବା ଉଚିତ।",
    }
    chosen_text = (text or "").strip() or sample_texts.get(language_code, sample_texts["en-IN"])
    key = hashlib.sha1(f"{speaker}|{language_code}|{chosen_text}".encode()).hexdigest()[:12]
    mp3_path = SAMPLES_DIR / f"{speaker}_{language_code}_{key}.mp3"
    if mp3_path.exists() and mp3_path.stat().st_size > 0:
        return mp3_path

    wav_path = SAMPLES_DIR / f"{speaker}_{language_code}_{key}.wav"
    synthesize_sarvam(chosen_text, wav_path, speaker=speaker, language_code=language_code)
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(wav_path), "-c:a", "libmp3lame", "-b:a", "128k", str(mp3_path)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    wav_path.unlink(missing_ok=True)
    return mp3_path


def _ffprobe_duration(path: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        text=True,
    ).strip()
    return float(out)


def _chunk_caption(text: str, start_s: float, dur_s: float, max_words: int = 6) -> list[dict]:
    words = text.split()
    if len(words) <= max_words or dur_s <= 3.2:
        return [{"start": round(start_s, 2), "end": round(start_s + dur_s, 2), "text": text}]
    chunks = [" ".join(words[i : i + max_words]) for i in range(0, len(words), max_words)]
    total_chars = max(1, sum(len(c) for c in chunks))
    cues = []
    cur = start_s
    for c in chunks:
        cdur = dur_s * (len(c) / total_chars)
        cues.append({"start": round(cur, 2), "end": round(cur + cdur, 2), "text": c})
        cur += cdur
    return cues


def prepare_sfx_bed(src_sfx: Path, out_sfx: Path, total_duration: float) -> Path:
    fade_start = max(0.0, total_duration - 1.2)
    subprocess.run(
        [
            "ffmpeg", "-y", "-stream_loop", "-1", "-i", str(src_sfx),
            "-t", f"{total_duration:.2f}",
            "-af", f"afade=t=out:st={fade_start:.2f}:d=1.2",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", str(out_sfx),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return out_sfx


def build_synced_voiceover(
    scenes: list[dict],
    out_m4a: Path,
    seg_dir: Path,
    speaker: str,
    language_code: str,
    total_duration: float | None = None,
    auto_fit_scenes: bool = True,
) -> tuple[float, list[dict]]:
    seg_dir.mkdir(parents=True, exist_ok=True)
    processed = []
    caption_cues: list[dict] = []
    cursor_s = 0.0

    for idx, sc in enumerate(scenes):
        voice_text = (sc.get("voiceover") or "").strip()
        if not voice_text:
            if auto_fit_scenes:
                dur = max(1.5, float(sc.get("end", 0)) - float(sc.get("start", 0)))
                sc["start"] = round(cursor_s, 2)
                cursor_s += dur
                sc["end"] = round(cursor_s, 2)
            continue

        raw_wav = seg_dir / f"seg_{idx:02d}_raw.wav"
        trim_wav = seg_dir / f"seg_{idx:02d}.wav"
        synthesize_sarvam(voice_text, raw_wav, speaker=speaker, language_code=language_code)
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(raw_wav),
                "-af", "silenceremove=start_periods=1:start_silence=0.04:start_threshold=-45dB,areverse,silenceremove=start_periods=1:start_silence=0.04:start_threshold=-45dB,areverse",
                "-ar", "48000", "-ac", "2", str(trim_wav),
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        dur = _ffprobe_duration(trim_wav)

        if auto_fit_scenes:
            start_s = cursor_s + 0.12
            sc["start"] = round(cursor_s, 2)
            cursor_s = start_s + dur + 0.28
            sc["end"] = round(cursor_s, 2)
            caption_cues.extend(_chunk_caption(voice_text, start_s, dur))
        else:
            start_s = float(sc["start"])
            end_s = float(sc["end"])
            window = max(0.8, end_s - start_s - 0.1)
            eff_dur = dur
            if dur > window:
                tempo = min(1.4, dur / window + 0.02)
                sped_wav = seg_dir / f"seg_{idx:02d}_sped.wav"
                subprocess.run(
                    ["ffmpeg", "-y", "-i", str(trim_wav), "-af", f"atempo={tempo:.3f}", str(sped_wav)],
                    check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                os.replace(sped_wav, trim_wav)
                eff_dur = _ffprobe_duration(trim_wav)
            caption_cues.extend(_chunk_caption(voice_text, start_s, eff_dur))

        processed.append((start_s, trim_wav))

    final_dur = round(max(cursor_s + 0.5, 4.0), 2) if auto_fit_scenes else float(total_duration or 30.0)

    if not processed:
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-t", str(final_dur), "-i", "anullsrc=r=48000:cl=stereo", "-c:a", "aac", str(out_m4a)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        return final_dur, caption_cues

    inputs = ["-f", "lavfi", "-t", str(final_dur), "-i", "anullsrc=r=48000:cl=stereo"]
    filters = []
    labels = ["[0:a]"]
    for i, (start_s, p) in enumerate(processed, start=1):
        inputs.extend(["-i", str(p)])
        ms = int(round(start_s * 1000))
        lbl = f"[a{i}]"
        filters.append(f"[{i}:a]adelay={ms}|{ms}{lbl}")
        labels.append(lbl)

    filters.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[out]")
    subprocess.run(
        [
            "ffmpeg", "-y", *inputs,
            "-filter_complex", ";".join(filters),
            "-map", "[out]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-t", str(final_dur), str(out_m4a),
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return final_dur, caption_cues

