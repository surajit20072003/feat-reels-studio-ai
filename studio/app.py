import shutil
from pathlib import Path
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from studio.config import (
    EXPORT_DIR,
    LLM_MODE_DEFAULT,
    MODEL_MATRIX,
    SARVAM_LANGUAGES,
    SARVAM_SPEAKERS,
    STYLE_LIB_DIR,
    STYLE_REF_DIR,
)
from studio.pipeline import JOBS_STATE, plan_reel_from_script, run_job_async
from studio.reference_ingestor import ingest_all_pending, ingest_video, load_index
from studio.sarvam_tts import get_or_create_sample

app = FastAPI(title="Reels Studio AI")

STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/style-library", StaticFiles(directory=str(STYLE_LIB_DIR)), name="style-library")
app.mount("/export", StaticFiles(directory=str(EXPORT_DIR)), name="export")


class VoicePreviewReq(BaseModel):
    speaker: str
    language_code: str = "en-IN"
    text: str | None = None


class PlanReq(BaseModel):
    script: str
    mode: str = LLM_MODE_DEFAULT
    pinned_ref_ids: list[str] = []
    target_duration: int = 0
    language_code: str = "en-IN"
    role_modes: dict[str, str] = {}
    max_images: int = 0


class JobCreateReq(BaseModel):
    script: str
    mode: str = LLM_MODE_DEFAULT
    speaker: str = "ritu_en_reels"
    language_code: str = "en-IN"
    pinned_ref_ids: list[str] = []
    plan: dict | None = None
    target_duration: int = 0
    role_modes: dict[str, str] = {}
    max_images: int = 0


@app.get("/", response_class=HTMLResponse)
def index():
    return (STATIC_DIR / "index.html").read_text()


@app.get("/api/config")
def get_config():
    return {
        "default_mode": LLM_MODE_DEFAULT,
        "models": {
            k: {
                "label": v["label"],
                "vision": v["vision"],
                "reasoning": v["reasoning"],
                "coding": v["coding"],
                "image": v["image"],
            }
            for k, v in MODEL_MATRIX.items()
        },
        "languages": SARVAM_LANGUAGES,
        "speakers": SARVAM_SPEAKERS,
    }


@app.get("/api/references")
def list_references():
    pending = [
        p.name
        for p in sorted(STYLE_REF_DIR.iterdir())
        if p.is_file() and p.suffix.lower() in {".mp4", ".mov", ".webm", ".mkv"}
    ]
    idx = load_index()
    return {"references": idx.get("references", []), "raw_files": pending}


@app.post("/api/references/ingest")
def ingest_pending(mode: str = LLM_MODE_DEFAULT):
    refs = ingest_all_pending(mode=mode)
    return {"ingested": len(refs), "references": load_index().get("references", [])}


@app.post("/api/references/upload")
async def upload_reference(file: UploadFile = File(...), mode: str = LLM_MODE_DEFAULT):
    if not file.filename:
        raise HTTPException(400, "Missing filename")
    dest = STYLE_REF_DIR / Path(file.filename).name
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    ref_data = ingest_video(dest, mode=mode, force=True)
    return {"reference": ref_data}


@app.post("/api/voices/preview")
def preview_voice(req: VoicePreviewReq):
    mp3_path = get_or_create_sample(req.speaker, req.language_code, req.text)
    return FileResponse(mp3_path, media_type="audio/mpeg", filename=mp3_path.name)


@app.post("/api/jobs/plan")
def generate_plan(req: PlanReq):
    if not req.script.strip():
        raise HTTPException(400, "Script cannot be empty")
    plan = plan_reel_from_script(
        req.script,
        mode=req.role_modes.get("reasoning", req.mode),
        pinned_ref_ids=req.pinned_ref_ids,
        target_duration=req.target_duration,
        language_code=req.language_code,
    )
    return {"plan": plan}


@app.post("/api/jobs/create")
def create_job(req: JobCreateReq):
    if not req.script.strip() and not req.plan:
        raise HTTPException(400, "Script or plan is required")
    job_id = run_job_async(
        script=req.script,
        mode=req.mode,
        speaker=req.speaker,
        language_code=req.language_code,
        pinned_ref_ids=req.pinned_ref_ids,
        plan_override=req.plan,
        target_duration=req.target_duration,
        role_modes=req.role_modes,
        max_images=req.max_images,
    )
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    job = JOBS_STATE.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


@app.get("/api/exports")
def list_exports():
    files = []
    for p in sorted(EXPORT_DIR.glob("*.mp4"), key=lambda x: x.stat().st_mtime, reverse=True):
        st = p.stat()
        files.append(
            {
                "name": p.name,
                "url": f"/export/{p.name}",
                "size_mb": round(st.st_size / (1024 * 1024), 2),
                "mtime": int(st.st_mtime),
            }
        )
    return {"exports": files}

