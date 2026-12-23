import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from studio.config import STYLE_LIB_DIR, STYLE_REF_DIR
from studio.llm_client import extract_json_block, vision_analyze_image

INDEX_FILE = STYLE_LIB_DIR / "index.json"
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv"}


def load_index() -> dict:
    if INDEX_FILE.exists():
        return json.loads(INDEX_FILE.read_text())
    return {"references": []}


def save_index(data: dict) -> None:
    INDEX_FILE.write_text(json.dumps(data, indent=2))


def _file_sha1(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()[:16]


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", name.lower()).strip("-")
    return s or "ref"


def _probe_video(path: Path) -> dict:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate:format=duration",
            "-of", "json", str(path),
        ],
        text=True,
    )
    info = json.loads(out)
    stream = (info.get("streams") or [{}])[0]
    dur = float((info.get("format") or {}).get("duration") or 0)
    return {
        "width": stream.get("width", 1080),
        "height": stream.get("height", 1920),
        "duration_s": round(dur, 2),
    }


def _extract_contact_sheet(video_path: Path, out_jpg: Path, duration_s: float) -> Path:
    # Sample 16 evenly spaced frames into a 4x4 grid
    fps_val = max(0.1, 16.0 / max(duration_s, 1.0))
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(video_path),
            "-vf", f"fps={fps_val:.4f},scale=270:480,tile=4x4",
            "-frames:v", "1", "-q:v", "3", str(out_jpg),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return out_jpg


def _detect_cut_count(video_path: Path) -> int:
    proc = subprocess.run(
        [
            "ffmpeg", "-i", str(video_path),
            "-vf", "select='gt(scene,0.32)',showinfo",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
    )
    return proc.stderr.count("pts_time:")


def ingest_video(video_path: Path, mode: str = "free", force: bool = False) -> dict:
    idx = load_index()
    sha = _file_sha1(video_path)
    if not force:
        for existing in idx["references"]:
            if existing.get("sha1") == sha:
                return existing

    slug = _slugify(video_path.stem)
    ref_dir = STYLE_LIB_DIR / slug
    ref_dir.mkdir(parents=True, exist_ok=True)

    meta = _probe_video(video_path)
    contact_jpg = ref_dir / "contact_sheet.jpg"
    _extract_contact_sheet(video_path, contact_jpg, meta["duration_s"])
    cuts = _detect_cut_count(video_path)
    avg_shot = round(meta["duration_s"] / max(cuts + 1, 1), 2)

    prompt = f"""Analyze this 4x4 contact sheet from a vertical reel ({meta['duration_s']}s, ~{cuts} scene cuts, avg {avg_shot}s/shot).
Return ONLY valid JSON with this exact schema:
{{
  "title": "Short descriptive title of this reel style",
  "category": "e.g. commercial | edtech | saas | storytelling | product-demo",
  "mood": "e.g. bright-corporate | dark-tech | energetic | luxury",
  "palette": {{
    "hook_bg": "#hex (background of opening 0-4s hook)",
    "bg": "#hex (main stage background — bright/white if video switches to bright studio after hook!)",
    "surface": "#hex",
    "primary": "#hex",
    "accent": "#hex",
    "text": "#hex"
  }},
  "has_bright_main_stage": true,
  "typography": "Short description of font weight, case, headline style",
  "hook_pattern": "What happens in the first 3 seconds (e.g. dark attention + 2x3 photo grid -> flash wipe)",
  "transitions": ["list", "of", "transition styles"],
  "device_mockups": ["laptop" | "phone" | "cards" | "none"],
  "caption_style": "Position, size, and highlight style of captions",
  "sfx_style": "Suggested sound/music vibe",
  "best_for": ["2-4 use cases this style excels at"]
}}"""

    raw_resp = vision_analyze_image(contact_jpg, prompt, mode=mode)
    style_data = extract_json_block(raw_resp)
    style_data.update(
        {
            "id": slug,
            "source_file": video_path.name,
            "sha1": sha,
            "duration_s": meta["duration_s"],
            "width": meta["width"],
            "height": meta["height"],
            "cuts": cuts,
            "avg_shot_s": avg_shot,
            "contact_sheet": f"/style-library/{slug}/contact_sheet.jpg",
            "ingested_at": datetime.now(timezone.utc).isoformat(),
        }
    )

    (ref_dir / "style.json").write_text(json.dumps(style_data, indent=2))
    idx["references"] = [r for r in idx["references"] if r.get("id") != slug]
    idx["references"].append(style_data)
    save_index(idx)
    return style_data


def ingest_all_pending(mode: str = "free") -> list[dict]:
    results = []
    for p in sorted(STYLE_REF_DIR.iterdir()):
        if p.is_file() and p.suffix.lower() in VIDEO_EXTS:
            results.append(ingest_video(p, mode=mode, force=False))
    return results

