import os
import json
from core.logger import log

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(PROJECT_ROOT, "config")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
MODEL_DIR = os.path.join(PROJECT_ROOT, "models")


DEFAULT_STATE = dict(
    font_size=32, font_color="#ffffff", bg_color="#000000",
    language="en", font_family="Arial",
    speed=2.0, opacity=0.90,
    theme="dark", model_size="base",
    noise_gate=0.005,
    task="transcribe", device="auto",
    mic_device_index=None,
    loop_device_index=None,
    audio_mode="Microphone",          # Microphone | System Audio | Both
    profanity_filter=False,
    profanity_words=["badword1", "badword2"],
    show_visualizer=True,
    pause_transcription_on_hide=True,
    ai_learning=True,
    max_history=80,
    overlay_x=200, overlay_y=650,
    overlay_w=960, overlay_h=230,
)

def load_config() -> dict:
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, encoding="utf-8") as f:
                return {**DEFAULT_STATE, **json.load(f)}
        except Exception:
            pass
    return dict(DEFAULT_STATE)

def save_config(s: dict):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2, ensure_ascii=False)
    except Exception as e:
        log(f"Save error: {e}", "error")

state = load_config()
