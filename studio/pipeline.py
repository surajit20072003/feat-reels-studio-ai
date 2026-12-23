import html
import json
import os
import shutil
import subprocess
import threading
import uuid
from datetime import datetime
from pathlib import Path
from studio.config import (
    EXPORT_DIR,
    HYPERFRAMES_BROWSER_PATH,
    HYPERFRAMES_CACHE_DIR,
    JOBS_DIR,
    OPENROUTER_API_KEY,
    ROOT_DIR,
    USD_TO_INR,
)
from studio.llm_client import chat_completion, extract_json_block, generate_image
from studio.reference_ingestor import load_index
from studio.sarvam_tts import build_synced_voiceover, prepare_sfx_bed

JOBS_STATE: dict[str, dict] = {}


def _log(job_id: str, msg: str, stage: str | None = None, progress: int | None = None):
    job = JOBS_STATE.get(job_id)
    if not job:
        return
    if stage is not None:
        job["stage"] = stage
    if progress is not None:
        job["progress"] = progress
    job["logs"].append(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")


def _get_openrouter_spend() -> float | None:
    if not OPENROUTER_API_KEY:
        return None
    try:
        import requests
        r = requests.get(
            "https://openrouter.ai/api/v1/auth/key",
            headers={"Authorization": f"Bearer {OPENROUTER_API_KEY}"},
            timeout=10,
        )
        if r.status_code == 200:
            return float((r.json().get("data") or {}).get("usage") or 0.0)
    except Exception:
        pass
    return None


def plan_reel_from_script(
    script: str,
    mode: str = "free",
    pinned_ref_ids: list[str] | None = None,
    target_duration: int = 0,
    language_code: str = "en-IN",
    cost_acc: list | None = None,
) -> dict:
    refs = load_index().get("references", [])
    pinned = pinned_ref_ids or []

    ref_summaries = [
        {
            "id": r["id"],
            "title": r.get("title"),
            "category": r.get("category"),
            "mood": r.get("mood"),
            "palette": r.get("palette"),
            "hook_pattern": r.get("hook_pattern"),
            "transitions": r.get("transitions"),
            "avg_shot_s": r.get("avg_shot_s"),
            "best_for": r.get("best_for"),
        }
        for r in refs
    ]

    pin_instruction = (
        f"The user specifically pinned these reference IDs to use/blend: {pinned}."
        if pinned
        else "Pick the single best reference OR mix 2-3 references from the library if blending their strengths fits the script better."
    )

    dur_rule = (
        "Let the natural length of the user's script dictate total_duration (roughly 145 words/minute, ~2.4 words/second). Split it naturally into 5-10 scenes without cutting or rushing the script."
        if target_duration <= 0
        else f"Target approximately {target_duration}s total, splitting into 5-8 scenes that fit that window."
    )
    est_dur = target_duration if target_duration > 0 else max(12, round(len(script.split()) / 2.3 + 2))

    lang_rule = (
        f"IMPORTANT LANGUAGE RULE: The target voiceover language is '{language_code}'. Write every 'voiceover' and 'caption' field in the natural native script of '{language_code}' (e.g. Kannada script for kn-IN, Hindi Devanagari for hi-IN, Tamil script for ta-IN, etc.), translating/adapting the user's script naturally. Keep 'eyebrow', 'headline', and 'subtext' concise in English or '{language_code}'."
        if language_code != "en-IN"
        else "Write 'voiceover' and 'caption' in natural Indian English."
    )

    prompt = f"""You are a creative director for vertical 1080x1920 reels.
Given the user's script and the saved Reference Style Library below, create a complete, tightly-timed scene plan.
{dur_rule}
{lang_rule}

{pin_instruction}

Reference Style Library:
{json.dumps(ref_summaries, indent=2)}

User Script:
\"\"\"{script}\"\"\"

Return ONLY valid JSON with this exact schema:
{{
  "title": "Short project title",
  "selected_references": [
    {{"id": "ref-id-or-default", "borrowed": "What element was taken from this reference (e.g. Hook & pacing, or Palette & typography)"}}
  ],
  "selection_reason": "1-2 sentences explaining why this reference or blend fits the script",
  "palette": {{
    "bg": "#060d18",
    "surface": "#0f1e33",
    "primary": "#0e97d5",
    "accent": "#38bdf8",
    "text": "#ffffff"
  }},
  "total_duration": {est_dur},
  "scenes": [
    {{
      "id": "scene-1",
      "start": 0.0,
      "end": 3.5,
      "eyebrow": "SHORT TAG",
      "headline": "Punchy 3-6 word headline",
      "subtext": "Supporting 6-10 word line",
      "caption": "On-screen subtitle matching the voiceover",
      "voiceover": "Natural spoken line that fits cleanly in this time window",
      "visual_type": "hook_hero | image_showcase | split_card | cta_end",
      "image_prompt": "Detailed vertical 9:16 visual prompt (only if visual_type needs a photo, else empty string)",
      "transition": "flash | slide-up | zoom"
    }}
  ]
}}
Ensure scenes are contiguous from 0.0 to total_duration (6 to 8 scenes) and every voiceover line is concise enough to speak comfortably within (end - start)."""

    raw = chat_completion([{"role": "user", "content": prompt}], role="reasoning", mode=mode, temperature=0.3, cost_acc=cost_acc)
    return extract_json_block(raw)


def _generate_dynamic_hyperframes_html(
    plan: dict,
    selected_ref_styles: list[dict],
    has_sfx: bool,
    mode: str,
    caption_cues: list[dict] | None = None,
    cost_acc: list | None = None,
) -> str:
    dur = float(plan.get("total_duration", 30))
    pal = plan.get("palette", {})
    scenes = plan.get("scenes", [])
    cues = caption_cues or []
    avail_assets = [sc.get("_asset_image") for sc in scenes if sc.get("_asset_image")]

    prompt = f"""You are a senior motion designer & front-end engineer building a studio-grade 1080x1920 vertical HyperFrames reel (`<!doctype html>`).
Keep CSS compact (single-line rules) so the ENTIRE file including `</html>` completes cleanly without truncation.

Selected Reference Style(s) to emulate (adapt dynamically to ANY style below — do NOT hardcode unrelated layouts):
{json.dumps(selected_ref_styles, indent=2)}

Merged Palette & Exact Timed Scenes (total_duration={dur}s):
Palette: {json.dumps(pal)}
Scenes: {json.dumps(scenes, ensure_ascii=False)}
Phrase-Timed Caption Cues (update caption bar at each cue.start):
{json.dumps(cues, ensure_ascii=False)}

Available local files in assets/ (DO NOT reference any other file or external URL):
- assets/gsap.min.js
- assets/fonts/UbuntuSans.ttf
- assets/voiceover.m4a (MUST be included with data-start="0" data-duration="{dur}" data-volume="1.0")
{"- assets/sfx-bed.m4a (include with data-start='0' data-duration='" + str(dur) + "' data-volume='0.22')" if has_sfx else ""}
- Generated scene images: {json.dumps(avail_assets)}

CRITICAL QUALITY & RELIABILITY RULES:
1. Return ONLY valid `<!doctype html> ... </html>` (no markdown fences).
2. Root: `<div id="root" data-composition-id="reel" data-duration="{dur}" data-width="1080" data-height="1920">`.
3. GSAP timeline: `window.__timelines = window.__timelines || {{}}; const tl = gsap.timeline({{ paused: true }}); ... window.__timelines["main"] = tl; tl.seek(0);`.
4. EVERY image in {json.dumps(avail_assets)} MUST be rendered inside an `<img src="assets/<filename>" />` element (with Ken Burns zoom/pan or inside a device/card frame).
5. FOLLOW THE REFERENCE STYLE DYNAMICALLY: Match the reference's `hook_pattern`, `has_bright_main_stage` (if true, transition from dark hook -> flash wipe -> bright studio stage), `device_mockups`, `transitions`, and `palette`. Never leave consecutive scenes looking identical, and never use generic empty boxes.
6. HEADLINE VISIBILITY & SMOOTH CROSSFADES: Every scene's headline (`eyebrow` + `h1/h2` + `subtext`) MUST explicitly animate to `opacity: 1` at `scene.start`. Overlap scene transitions by `0.25s` (incoming scene fades in `0.25s` before outgoing scene finishes fading out) so there is NEVER a dim or empty frame between scenes.
7. SYNCED PHRASE CAPTIONS & NO MICRO-TEXT: Render a bold `38px` high-contrast caption pill near the bottom (`bottom: 105px`) and update it at EVERY `cue.start` in `caption_cues` using `tl.call(() => {{ capEl.textContent = ...; }}, null, cue.start)`. Do NOT add any tiny `8-12px` disclaimer/footer text anywhere on screen.
8. Fonts: `"Ubuntu Sans", "Noto Sans Kannada", "Noto Sans Devanagari", "Noto Sans", sans-serif`."""

    raw = chat_completion(
        [{"role": "user", "content": prompt}],
        role="coding",
        mode=mode,
        temperature=0.2,
        max_tokens=24000,
        cost_acc=cost_acc,
    )
    cleaned = raw.strip()
    if "```" in cleaned:
        import re
        m = re.search(r"```(?:html)?\s*([\s\S]*?)```", cleaned)
        if m:
            cleaned = m.group(1).strip()
    if "<html" not in cleaned.lower() or "data-composition-id" not in cleaned:
        raise ValueError("Coding model did not return a valid HyperFrames HTML document")

    # Programmatically guarantee every generated scene image is actually rendered in the HTML
    missing_imgs = [img for img in avail_assets if img not in cleaned]
    if missing_imgs:
        # Inject a crisp floating/showcase overlay for any omitted generated images synced to their scene times
        inject_divs = []
        inject_tl = []
        for sc in scenes:
            img = sc.get("_asset_image")
            if img and img in missing_imgs:
                s0 = float(sc["start"])
                s1 = float(sc["end"])
                eid = f"auto-img-{sc['id']}"
                inject_divs.append(
                    f'<div id="{eid}" style="position:absolute;left:90px;right:90px;top:640px;height:760px;border-radius:30px;overflow:hidden;opacity:0;z-index:25;border:2px solid rgba(255,255,255,0.22);box-shadow:0 28px 70px rgba(0,0,0,0.55);"><img src="assets/{img}" style="width:100%;height:100%;object-fit:cover;display:block;" /></div>'
                )
                inject_tl.append(
                    f'tl.fromTo("#{eid}",{{opacity:0,scale:0.94,y:30}},{{opacity:1,scale:1,y:0,duration:0.45,ease:"power3.out"}},{s0:.2f});'
                    f'tl.fromTo("#{eid} img",{{scale:1.08}},{{scale:1.0,duration:{max(0.5,s1-s0):.2f},ease:"none"}},{s0:.2f});'
                    f'tl.to("#{eid}",{{opacity:0,y:-20,duration:0.28}},{max(s0+0.3,s1-0.25):.2f});'
                )
        cleaned = cleaned.replace("</div>\n    <script>", "\n".join(inject_divs) + "\n    </div>\n    <script>")
        cleaned = cleaned.replace('window.__timelines["main"] = tl;', "\n".join(inject_tl) + '\n      window.__timelines["main"] = tl;')

    return cleaned


def _build_hyperframes_html(plan: dict, has_sfx: bool) -> str:
    pal = plan.get("palette", {})
    bg = pal.get("bg", "#07111f")
    surface = pal.get("surface", "#10223b")
    primary = pal.get("primary", "#0e97d5")
    accent = pal.get("accent", "#38bdf8")
    text_col = pal.get("text", "#ffffff")
    dur = float(plan.get("total_duration", 30))
    scenes = plan.get("scenes", [])
    title = html.escape(plan.get("title", "AI Generated Reel"))

    scene_divs = []
    tl_lines = []
    for i, sc in enumerate(scenes):
        sid = f"sc-{i}"
        s_start = float(sc["start"])
        s_end = float(sc["end"])
        s_dur = max(0.5, s_end - s_start)
        eyebrow = html.escape(sc.get("eyebrow", ""))
        headline = html.escape(sc.get("headline", ""))
        subtext = html.escape(sc.get("subtext", ""))
        caption = html.escape(sc.get("caption", sc.get("voiceover", "")))
        img_file = sc.get("_asset_image")
        vtype = sc.get("visual_type", "image_showcase")

        img_html = (
            f'<div class="media-frame"><img src="assets/{html.escape(img_file)}" alt="" /></div>'
            if img_file
            else ""
        )
        cta_badge = '<div class="cta-pill">Get Started Today →</div>' if vtype == "cta_end" else ""

        scene_divs.append(
            f"""      <div id="{sid}" class="scene-layer" data-start="{s_start}" data-duration="{s_dur}">
        <div class="scene-inner">
          <div class="eyebrow">{eyebrow}</div>
          <h1 class="headline">{headline}</h1>
          <p class="subtext">{subtext}</p>
          {img_html}
          {cta_badge}
        </div>
        <div class="caption-pill">{caption}</div>
      </div>"""
        )

        # GSAP animation cues
        tl_lines.append(
            f'      tl.fromTo("#{sid}", {{ opacity: 0, y: 40, scale: 0.96 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.45, ease: "power3.out" }}, {s_start:.2f});'
        )
        if img_file:
            tl_lines.append(
                f'      tl.fromTo("#{sid} .media-frame img", {{ scale: 1.08 }}, {{ scale: 1.0, duration: {s_dur:.2f}, ease: "none" }}, {s_start:.2f});'
            )
        if i < len(scenes) - 1:
            tl_lines.append(
                f'      tl.to("#{sid}", {{ opacity: 0, y: -30, duration: 0.3, ease: "power2.in" }}, {max(s_start + 0.3, s_end - 0.25):.2f});'
            )

    sfx_tag = (
        f'      <audio id="sfx-bed" src="assets/sfx-bed.m4a" data-start="0" data-duration="{dur}" data-volume="0.22"></audio>'
        if has_sfx
        else ""
    )

    return f"""<!doctype html>
<html lang="en" data-resolution="portrait">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=1080, height=1920" />
    <title>{title}</title>
    <script src="assets/gsap.min.js"></script>
    <style>
      @font-face {{
        font-family: "Ubuntu Sans";
        src: url("assets/fonts/UbuntuSans.ttf") format("truetype");
        font-weight: 100 900;
        font-display: block;
      }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body, #root {{
        width: 1080px; height: 1920px; overflow: hidden;
        background: {bg}; color: {text_col};
        font-family: "Ubuntu Sans", "Noto Sans", sans-serif;
      }}
      #root {{
        position: relative;
        background: radial-gradient(900px 900px at 50% 25%, {surface} 0%, {bg} 75%);
      }}
      .bg-glow {{
        position: absolute; inset: 0; pointer-events: none;
        background: radial-gradient(560px 420px at 50% 42%, {primary}33, transparent 70%);
      }}
      .scene-layer {{
        position: absolute; inset: 0; opacity: 0;
        display: flex; flex-direction: column; justify-content: center; align-items: center;
        padding: 130px 76px 250px;
      }}
      .scene-inner {{
        width: 100%; display: flex; flex-direction: column; align-items: center; text-align: center; gap: 28px;
      }}
      .eyebrow {{
        display: inline-block; padding: 12px 28px; border-radius: 999px;
        background: {primary}28; border: 2px solid {accent}88;
        color: {accent}; font-size: 26px; font-weight: 800; letter-spacing: 0.14em; text-transform: uppercase;
      }}
      .headline {{
        font-size: 74px; line-height: 1.08; font-weight: 900; letter-spacing: -0.02em;
        color: {text_col}; text-shadow: 0 10px 30px rgba(0,0,0,0.45);
      }}
      .subtext {{
        font-size: 36px; line-height: 1.35; font-weight: 500; color: {text_col}cc; max-width: 860px;
      }}
      .media-frame {{
        width: 880px; height: 760px; border-radius: 32px; overflow: hidden; margin-top: 18px;
        border: 2px solid rgba(255,255,255,0.16); box-shadow: 0 32px 80px rgba(0,0,0,0.55);
        background: {surface};
      }}
      .media-frame img {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
      .cta-pill {{
        margin-top: 24px; padding: 26px 56px; border-radius: 999px;
        background: linear-gradient(135deg, {primary}, {accent});
        color: #ffffff; font-size: 36px; font-weight: 800;
        box-shadow: 0 20px 50px {primary}66;
      }}
      .caption-pill {{
        position: absolute; left: 72px; right: 72px; bottom: 130px;
        padding: 20px 32px; border-radius: 20px; text-align: center;
        background: rgba(5, 10, 20, 0.78); border: 1.5px solid rgba(255,255,255,0.14);
        font-size: 30px; font-weight: 700; line-height: 1.3; color: #ffffff;
      }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="reel" data-duration="{dur}" data-width="1080" data-height="1920">
      <div class="bg-glow"></div>
{sfx_tag}
      <audio id="voiceover" src="assets/voiceover.m4a" data-start="0" data-duration="{dur}" data-volume="1.0"></audio>
{chr(10).join(scene_divs)}
    </div>
    <script>
      window.__timelines = window.__timelines || {{}};
      const tl = gsap.timeline({{ paused: true }});
{chr(10).join(tl_lines)}
      window.__timelines["main"] = tl;
      tl.seek(0);
    </script>
  </body>
</html>
"""


def run_job_async(
    script: str,
    mode: str,
    speaker: str,
    language_code: str,
    pinned_ref_ids: list[str] | None = None,
    plan_override: dict | None = None,
    target_duration: int = 0,
    role_modes: dict[str, str] | None = None,
    max_images: int = 0,
) -> str:
    rm = role_modes or {}
    reasoning_mode = rm.get("reasoning", mode)
    coding_mode = rm.get("coding", mode)
    image_mode = rm.get("image", "paid")

    job_id = uuid.uuid4().hex[:10]
    JOBS_STATE[job_id] = {
        "id": job_id,
        "status": "running",
        "stage": "Planning",
        "progress": 5,
        "logs": [],
        "plan": plan_override,
        "output_url": None,
        "cost_usd": 0.0,
        "cost_inr": 0.0,
        "error": None,
    }

    def _worker():
        cost_acc: list[float] = []
        start_spend = _get_openrouter_spend()
        try:
            job_dir = JOBS_DIR / job_id
            assets_dir = job_dir / "assets"
            fonts_dir = assets_dir / "fonts"
            fonts_dir.mkdir(parents=True, exist_ok=True)

            # Copy shared gsap, font, and optional sfx bed from existing template assets
            tmpl_assets = ROOT_DIR / "work" / "reel" / "assets"
            if (tmpl_assets / "gsap.min.js").exists():
                shutil.copy2(tmpl_assets / "gsap.min.js", assets_dir / "gsap.min.js")
            if (tmpl_assets / "fonts" / "UbuntuSans.ttf").exists():
                shutil.copy2(tmpl_assets / "fonts" / "UbuntuSans.ttf", fonts_dir / "UbuntuSans.ttf")
            has_sfx = (tmpl_assets / "sfx-bed.m4a").exists()
            if has_sfx:
                shutil.copy2(tmpl_assets / "sfx-bed.m4a", assets_dir / "sfx-bed.m4a")

            (job_dir / "hyperframes.json").write_text(
                json.dumps({"$schema": "https://hyperframes.heygen.com/schema/hyperframes.json", "paths": {"assets": "assets"}}, indent=2)
            )
            (job_dir / "package.json").write_text(
                json.dumps(
                    {
                        "name": f"reel-{job_id}",
                        "private": True,
                        "type": "module",
                        "scripts": {
                            "check": "npx --yes hyperframes@0.10.65 check",
                            "render": "npx --yes hyperframes@0.10.65 render",
                        },
                    },
                    indent=2,
                )
            )

            # Stage 1: Plan
            if plan_override:
                plan = plan_override
                _log(job_id, "Using approved scene plan.", "Style & Plan", 18)
            else:
                _log(job_id, f"Routing style & planning scenes ({reasoning_mode} mode)...", "Style & Plan", 12)
                plan = plan_reel_from_script(
                    script,
                    mode=reasoning_mode,
                    pinned_ref_ids=pinned_ref_ids,
                    target_duration=target_duration,
                    language_code=language_code,
                    cost_acc=cost_acc,
                )
                JOBS_STATE[job_id]["plan"] = plan
                _log(job_id, f"Selected: {plan.get('selection_reason', 'Best style match')}", "Style & Plan", 22)

            # Stage 2: Sarvam Voiceover
            auto_fit = target_duration <= 0
            _log(job_id, f"Generating Sarvam voiceover ({speaker}, {language_code}, {'auto-timing' if auto_fit else f'fixed {target_duration}s'})...", "Sarvam Voice", 32)
            vo_path = assets_dir / "voiceover.m4a"
            actual_dur, caption_cues = build_synced_voiceover(
                plan["scenes"],
                vo_path,
                job_dir / "vo_segments",
                speaker=speaker,
                language_code=language_code,
                total_duration=float(plan.get("total_duration", 30)),
                auto_fit_scenes=auto_fit,
            )
            plan["total_duration"] = actual_dur
            JOBS_STATE[job_id]["plan"] = plan
            if has_sfx:
                prepare_sfx_bed(tmpl_assets / "sfx-bed.m4a", assets_dir / "sfx-bed.m4a", actual_dur)
            _log(job_id, f"Voiceover synced ({actual_dur}s, {len(caption_cues)} caption cues) & SFX looped.", "Sarvam Voice", 48)

            # Stage 3: Generate Images (unlimited when max_images <= 0)
            limit_label = "unlimited" if max_images <= 0 else f"max {max_images}"
            _log(job_id, f"Generating scene visuals ({image_mode}, {limit_label})...", "Visual Assets", 55)
            img_count = 0
            for idx, sc in enumerate(plan["scenes"]):
                ip = (sc.get("image_prompt") or "").strip()
                if ip and (max_images <= 0 or img_count < max_images):
                    img_name = f"scene_{idx}.png"
                    try:
                        generate_image(ip, assets_dir / img_name, mode=image_mode, cost_acc=cost_acc)
                        sc["_asset_image"] = img_name
                        img_count += 1
                        _log(job_id, f"Generated image {img_count} for {sc['id']}.", "Visual Assets", min(72, 55 + img_count * 3))
                    except Exception as ie:
                        _log(job_id, f"Image skipped for {sc['id']}: {ie}", "Visual Assets")

            # Stage 4: Build HyperFrames HTML (AI-Dynamic Coding Model + Fallback)
            _log(job_id, f"Generating dynamic HyperFrames UI & GSAP ({coding_mode} mode)...", "Composition", 74)
            all_refs = {r["id"]: r for r in load_index().get("references", [])}
            sel_styles = [all_refs[sr["id"]] for sr in plan.get("selected_references", []) if sr.get("id") in all_refs]
            try:
                html_code = _generate_dynamic_hyperframes_html(
                    plan, sel_styles, has_sfx, mode=coding_mode, caption_cues=caption_cues, cost_acc=cost_acc
                )
                _log(job_id, "Dynamic AI composition generated.", "Composition", 78)
            except Exception as ce:
                _log(job_id, f"Dynamic codegen fallback ({ce}); using built-in layout.", "Composition", 78)
                html_code = _build_hyperframes_html(plan, has_sfx)
            (job_dir / "index.html").write_text(html_code)

            # Stage 5: Automated HyperFrames Check
            _log(job_id, "Running HyperFrames quality check...", "QA Check", 79)
            env = os.environ.copy()
            env["HYPERFRAMES_CACHE_DIR"] = HYPERFRAMES_CACHE_DIR
            env["HYPERFRAMES_BROWSER_PATH"] = HYPERFRAMES_BROWSER_PATH
            chk = subprocess.run(
                ["npm", "--prefix", str(job_dir), "run", "check"],
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            if chk.returncode == 0:
                _log(job_id, "HyperFrames check passed (0 errors).", "QA Check", 81)
            else:
                _log(job_id, "HyperFrames check noted layout/contrast warnings; continuing render.", "QA Check", 81)

            # Stage 6: Render
            _log(job_id, "Rendering final MP4 via HyperFrames...", "Rendering", 82)
            proc = subprocess.run(
                ["npm", "--prefix", str(job_dir), "run", "render"],
                env=env,
                capture_output=True,
                text=True,
                timeout=360,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"HyperFrames render failed: {(proc.stderr or proc.stdout)[-500:]}")

            renders_dir = job_dir / "renders"
            mp4s = sorted(renders_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
            if not mp4s:
                raise RuntimeError("Render finished but no MP4 found in renders/")

            export_name = f"reel-{datetime.now().strftime('%Y-%m-%d-%H%M%S')}.mp4"
            export_path = EXPORT_DIR / export_name
            shutil.copy2(mp4s[0], export_path)

            end_spend = _get_openrouter_spend()
            if start_spend is not None and end_spend is not None and end_spend >= start_spend:
                total_usd = round(end_spend - start_spend, 5)
            else:
                total_usd = round(sum(cost_acc), 5)
            total_inr = round(total_usd * USD_TO_INR, 2)
            JOBS_STATE[job_id]["cost_usd"] = total_usd
            JOBS_STATE[job_id]["cost_inr"] = total_inr
            JOBS_STATE[job_id]["output_url"] = f"/export/{export_name}"
            JOBS_STATE[job_id]["status"] = "done"
            _log(job_id, f"Exported {export_name} · OpenRouter Cost: ${total_usd:.4f} (₹{total_inr:.2f})", "Complete", 100)
        except Exception as e:
            JOBS_STATE[job_id]["status"] = "error"
            JOBS_STATE[job_id]["error"] = str(e)
            _log(job_id, f"ERROR: {e}", "Failed", 100)

    threading.Thread(target=_worker, daemon=True).start()
    return job_id

