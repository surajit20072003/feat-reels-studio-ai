import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

STYLE_REF_DIR = ROOT_DIR / "style reference"
STYLE_LIB_DIR = ROOT_DIR / "style-library"
RAW_VIDEOS_DIR = ROOT_DIR / "raw videos"
EXPORT_DIR = ROOT_DIR / "export"
WORK_DIR = ROOT_DIR / "work"
SAMPLES_DIR = WORK_DIR / "sarvam-samples"
JOBS_DIR = WORK_DIR / "jobs"

for d in [STYLE_REF_DIR, STYLE_LIB_DIR, RAW_VIDEOS_DIR, EXPORT_DIR, WORK_DIR, SAMPLES_DIR, JOBS_DIR]:
    d.mkdir(parents=True, exist_ok=True)

LLM_MODE_DEFAULT = os.getenv("LLM_MODE", "free").lower()
FREELLM_BASE_URL = os.getenv("FREELLM_BASE_URL", "http://116.202.230.124:20128/v1").rstrip("/")
FREELLM_API_KEY = os.getenv("FREELLM_API_KEY", "")
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY", "")
HYPERFRAMES_CACHE_DIR = os.getenv("HYPERFRAMES_CACHE_DIR", "/tmp/hf-private-cache")
HYPERFRAMES_BROWSER_PATH = os.getenv("HYPERFRAMES_BROWSER_PATH", "/usr/bin/google-chrome")

MODEL_MATRIX = {
    "free": {
        "label": "Free Mode (FreeLLM)",
        "base_url": FREELLM_BASE_URL,
        "api_key": FREELLM_API_KEY,
        "vision": "agy/gemini-3-flash",
        "reasoning": "auto/best-reasoning",
        "coding": "no-think/cc/claude-sonnet-5-6",
        "image": "antigravity/gemini-3.1-flash-image",
    },
    "paid": {
        "label": "Paid Mode (OpenRouter)",
        "base_url": OPENROUTER_BASE_URL,
        "api_key": OPENROUTER_API_KEY,
        "vision": "google/gemini-3-flash-preview",
        "reasoning": "deepseek/deepseek-v4.1-flash",
        "coding": "anthropic/claude-sonnet-5.6",
        "image": "google/gemini-nano-banana-3",
    },
}

USD_TO_INR = 85.5

SARVAM_LANGUAGES = [
    {"code": "en-IN", "name": "English (India)"},
    {"code": "hi-IN", "name": "Hindi"},
    {"code": "bn-IN", "name": "Bengali"},
    {"code": "gu-IN", "name": "Gujarati"},
    {"code": "kn-IN", "name": "Kannada"},
    {"code": "ml-IN", "name": "Malayalam"},
    {"code": "mr-IN", "name": "Marathi"},
    {"code": "od-IN", "name": "Odia"},
    {"code": "pa-IN", "name": "Punjabi"},
    {"code": "ta-IN", "name": "Tamil"},
    {"code": "te-IN", "name": "Telugu"},
]

# 10 Indian Female + 10 Indian Male speakers verified on Sarvam bulbul:v4-flash
SARVAM_SPEAKERS = [
    # 10 Female
    {"id": "ritu_en_reels", "name": "Ritu", "gender": "female", "style": "Reels & Energetic", "langs": ["en-IN", "hi-IN"]},
    {"id": "sunny_en_social", "name": "Sunny", "gender": "female", "style": "Social & Bright", "langs": ["en-IN", "hi-IN"]},
    {"id": "ishita_en_social", "name": "Ishita", "gender": "female", "style": "Modern Commercial", "langs": ["en-IN", "hi-IN", "mr-IN"]},
    {"id": "simran_en_ads", "name": "Simran", "gender": "female", "style": "Crisp Ad Voice", "langs": ["en-IN", "hi-IN"]},
    {"id": "sanchita_en_social", "name": "Sanchita", "gender": "female", "style": "Warm & Clear", "langs": ["en-IN", "hi-IN"]},
    {"id": "aparna_en_edtech", "name": "Aparna", "gender": "female", "style": "EdTech & Explainer", "langs": ["en-IN", "hi-IN"]},
    {"id": "aditi_en_stories", "name": "Aditi", "gender": "female", "style": "Storytelling", "langs": ["en-IN"]},
    {"id": "payal_en_edtech", "name": "Payal", "gender": "female", "style": "Clear Instructor", "langs": ["en-IN"]},
    {"id": "shreya_hi_news", "name": "Shreya", "gender": "female", "style": "News & Anchor", "langs": ["hi-IN", "en-IN"]},
    {"id": "roopa_bn_conversational", "name": "Roopa", "gender": "female", "style": "Conversational", "langs": ["bn-IN", "hi-IN", "en-IN"]},
    # 10 Male
    {"id": "shubh_en_ads", "name": "Shubh", "gender": "male", "style": "Commercial Lead", "langs": ["en-IN", "hi-IN"]},
    {"id": "varun_en_ads", "name": "Varun", "gender": "male", "style": "Punchy Ad Voice", "langs": ["en-IN"]},
    {"id": "nachiket_en_ads", "name": "Nachiket", "gender": "male", "style": "Promo & Brand", "langs": ["en-IN", "hi-IN"]},
    {"id": "ojas_en_social", "name": "Ojas", "gender": "male", "style": "Social & Reels", "langs": ["en-IN"]},
    {"id": "kalpit_en_edtech", "name": "Kalpit", "gender": "male", "style": "EdTech & Tech", "langs": ["en-IN"]},
    {"id": "dev_en_conversational", "name": "Dev", "gender": "male", "style": "Conversational", "langs": ["en-IN"]},
    {"id": "sarang_en_narration", "name": "Sarang", "gender": "male", "style": "Deep Narration", "langs": ["en-IN"]},
    {"id": "girish_en_documentary", "name": "Girish", "gender": "male", "style": "Documentary", "langs": ["en-IN", "hi-IN"]},
    {"id": "ashwin_en_sports_energetic", "name": "Ashwin", "gender": "male", "style": "High Energy", "langs": ["en-IN"]},
    {"id": "rohan_en_recovery", "name": "Rohan", "gender": "male", "style": "Calm & Steady", "langs": ["en-IN"]},
]

# Regional speaker fallbacks when user picks a regional language in Sarvam
REGIONAL_SPEAKER_MAP = {
    "bn-IN": {"female": "roopa_bn_conversational", "male": "arnab_bn_conversation"},
    "gu-IN": {"female": "pooja_gu_conversational", "male": "bhavik_gu_conversation"},
    "kn-IN": {"female": "chaitra_kn_narration", "male": "chetan_kn_conversation"},
    "ml-IN": {"female": "anagha_ml_companion", "male": "midhun_ml_companion"},
    "mr-IN": {"female": "mrunal_mr_narration", "male": "nilesh_mr_conversation"},
    "od-IN": {"female": "subhashree_or_customer", "male": "debasish_or_narration"},
    "pa-IN": {"female": "harpreet_pa_narration", "male": "anand_pa_conversation"},
    "ta-IN": {"female": "meenakshi_ta_narration", "male": "aravind_ta_ads"},
    "te-IN": {"female": "lavanya_te_narration", "male": "venkat_te_narration"},
}

