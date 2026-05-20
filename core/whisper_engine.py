import os
import re
import datetime
import time
import collections
import queue
import numpy as np
import torch
from core.logger import log
from core.config_manager import state, MODEL_DIR
import core.shared_state as shared_state
from core.audio_engine import SAMPLE_RATE

try:
    from faster_whisper import WhisperModel
    WHISPER_OK = True
except ImportError:
    WHISPER_OK = False
    print("faster-whisper not installed. Run: pip install faster-whisper")

# ─────────────────────────────────────────────────────────────
# AI WORD LEARNER
# ─────────────────────────────────────────────────────────────
WHISPER_HALLUCINATIONS = [
    r"(?i)thank you\.?\s*$",
    r"(?i)(like and )?subscribe\.?\s*$",
    r"(?i)please subscribe",
    r"(?i)transcribed by\b.*",
    r"(?i)amara\.org.*",
    r"(?i)www\.\S+",
    r"\s{2,}",
]

class WordLearner:
    def __init__(self):
        self.freq: collections.Counter = collections.Counter()
        self.corrections: dict[str, str] = {}
        self.lock = threading_lock = torch.multiprocessing.Lock() if hasattr(torch, 'multiprocessing') else None
        # Using a simple threading Lock is safer for UI
        import threading
        self.lock = threading.Lock()

    def process(self, text: str) -> str:
        if not text:
            return text
        for pat in WHISPER_HALLUCINATIONS:
            text = re.sub(pat, " ", text)
        text = text.strip()
        
        words = re.findall(r"\b\w+\b", text.lower())
        with self.lock:
            self.freq.update(words)
            for wrong, right in self.corrections.items():
                text = re.sub(r"\b" + re.escape(wrong) + r"\b",
                              right, text, flags=re.IGNORECASE)
        return text

    def add_correction(self, wrong: str, right: str):
        with self.lock:
            self.corrections[wrong.lower()] = right

    def top(self, n=20) -> list[tuple[str, int]]:
        with self.lock:
            return self.freq.most_common(n)

learner = WordLearner()

# ─────────────────────────────────────────────────────────────
# PROFANITY
# ─────────────────────────────────────────────────────────────
def apply_profanity(text: str) -> str:
    if not state.get("profanity_filter"):
        return text
    for w in state.get("profanity_words", []):
        if w:
            text = re.sub(r"\b" + re.escape(w) + r"\b",
                          "***", text, flags=re.IGNORECASE)
    return text

# ─────────────────────────────────────────────────────────────
# WHISPER MODEL
# ─────────────────────────────────────────────────────────────
model = None

def _best_device() -> tuple[str, str]:
    if torch.cuda.is_available():
        return "cuda", "int8"
    return "cpu", "int8"

def _get_model_path(size: str) -> str:
    """Return a local model path if available, otherwise return the model size name."""
    local_dir = os.path.join(MODEL_DIR, size)
    local_bin = os.path.join(MODEL_DIR, f"{size}.bin")
    if os.path.isdir(local_dir):
        return local_dir
    if os.path.isfile(local_bin):
        return local_bin
    return size

def load_model(size: str | None = None, on_done=None):
    global model
    sz  = size or state["model_size"]
    cfg = state.get("device", "auto")

    if cfg == "auto":
        dev, ctype = _best_device()
    elif cfg == "cuda":
        dev, ctype = ("cuda", "int8") if torch.cuda.is_available() else ("cpu", "int8")
    else:
        dev, ctype = "cpu", "int8"

    model_src = _get_model_path(sz)
    log(f"Loading '{sz}' on {dev.upper()} [{ctype}]…")
    if model_src != sz:
        log(f"Using offline model path: {model_src}")

    try:
        if not WHISPER_OK:
            raise ImportError("faster-whisper missing")
        model = WhisperModel(model_src, device=dev, compute_type=ctype)
        log(f"'{sz}' ready ({dev.upper()})", "ok")
    except Exception as e:
        log(f"Load error: {e}", "error")
        try:
            model = WhisperModel(model_src, device="cpu", compute_type="int8")
            log(f"'{sz}' loaded on CPU fallback", "ok")
        except Exception as e2:
            log(f"Fatal load error: {e2}", "error")
            model = None
    if on_done:
        on_done()

def get_model():
    return model

# ─────────────────────────────────────────────────────────────
# CAPTION ENGINE
# ─────────────────────────────────────────────────────────────
LANG_PROMPTS: dict[str, str] = {
    "si": "මෙය සිංහල කතාවකි. පහත සිංහල වචන ලියන්න.",   # Sinhala
    "ja": "以下は日本語の音声です。",
    "zh": "以下是中文语音内容。",
    "ar": "هذا نص باللغة العربية.",
    "hi": "यह हिन्दी में बोला गया है।",
}

def _preprocess(audio: np.ndarray) -> np.ndarray:
    """
    Normalise + pre-emphasis so quiet speaker-playback audio
    is as intelligible as close-mic speech.
    """
    pre = np.append(audio[0], audio[1:] - 0.97 * audio[:-1])
    rms = float(np.sqrt(np.mean(pre ** 2) + 1e-9))
    target = 0.08
    if rms > 1e-6:
        gain = min(target / rms, 8.0)
        pre = pre * gain
    return np.clip(pre, -1.0, 1.0).astype(np.float32)

def add_history(text: str):
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    with shared_state.history_lock:
        shared_state.history.append({"time": ts, "text": text})
        max_h = state.get("max_history", 80)
        if len(shared_state.history) > max_h:
            shared_state.history.pop(0)

def process_audio():
    buf_len  = SAMPLE_RATE * 6
    buffer   = np.zeros(buf_len, dtype=np.float32)
    index    = 0
    interval = max(0.5, state.get("speed", 2.0))

    while shared_state.running:
        try:
            data = shared_state.audio_q.get(timeout=0.3)
        except queue.Empty:
            continue

        n = len(data)
        rms = float(np.sqrt(np.mean(data ** 2) + 1e-9))
        if rms < state.get("noise_gate", 0.005):
            continue

        if index + n < len(buffer):
            buffer[index:index + n] = data
            index += n
        else:
            buffer[:] = np.roll(buffer, -n)
            buffer[-n:] = data

        if model and index > SAMPLE_RATE * interval:
            try:
                lang      = state.get("language") or None
                task      = state.get("task", "transcribe")
                is_si     = lang == "si"
                is_xlat   = task == "translate"
                is_noneng = lang not in (None, "en")

                beam      = 5 if (is_si or is_xlat or is_noneng) else 2
                temps     = [0.0, 0.2, 0.4] if is_si else [0.0, 0.2]
                prompt    = LANG_PROMPTS.get(lang or "", "")

                chunk = _preprocess(buffer[:index].copy())
                index = 0

                kwargs: dict = dict(
                    language              = lang,
                    task                  = task,
                    beam_size             = beam,
                    temperature           = temps,
                    condition_on_previous_text = True,
                    no_speech_threshold   = 0.5,
                    log_prob_threshold    = -1.0,
                )
                if prompt:
                    kwargs["initial_prompt"] = prompt

                segs, _ = model.transcribe(chunk, **kwargs)
                text = " ".join(s.text for s in segs).strip()

                if text:
                    text = apply_profanity(text)
                    if state.get("ai_learning"):
                        text = learner.process(text)
                    if text.strip():
                        shared_state.engine_text["value"] = text
                        add_history(text)

            except Exception as e:
                log(f"Whisper error: {e}", "error")
