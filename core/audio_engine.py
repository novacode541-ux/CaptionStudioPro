import threading
import numpy as np
import sounddevice as sd
from core.logger import log
import core.shared_state as shared_state
from core.config_manager import state

SAMPLE_RATE = 16000
BLOCKSIZE = 2048

def list_input_devices() -> list[dict]:
    """Return all input-capable devices."""
    devs = []
    try:
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0:
                devs.append({"index": i, "name": d["name"]})
    except Exception as e:
        log(f"Error listing input devices: {e}", "error")
    return devs

def find_loopback_device() -> int | None:
    """Try to find a loopback / monitor / stereo-mix device."""
    keywords = ["stereo mix", "what u hear", "loopback",
                "monitor", "wave out mix", "record what"]
    for d in list_input_devices():
        n = d["name"].lower()
        if any(k in n for k in keywords):
            return d["index"]
    return None

def device_label(index: int | None) -> str:
    if index is None:
        return "Default"
    try:
        return sd.query_devices(index)["name"]
    except Exception:
        return str(index)

# ─────────────────────────────────────────────────────────────
# AUDIO CALLBACKS — one per source type
# ─────────────────────────────────────────────────────────────
_smoothed_rms = 0.0

def _push(data: np.ndarray):
    global _smoothed_rms
    mono = data[:, 0] if data.ndim > 1 else data
    rms  = float(np.sqrt(np.mean(mono ** 2) + 1e-9))
    shared_state.audio_rms["v"] = rms
    _smoothed_rms = (_smoothed_rms * 0.7) + (rms * 0.3)
    amp = _smoothed_rms * 8

    shared_state.waveform_buf.append(min(amp, 1.0))
    if len(shared_state.waveform_buf) > shared_state.WAVEFORM_BUFFER_SIZE:
        shared_state.waveform_buf.pop(0)

    if not shared_state.audio_q.full():
        shared_state.audio_q.put_nowait(mono.copy())

def cb_mic(indata, frames, t, status):
    _push(indata)

def cb_loop(indata, frames, t, status):
    _push(indata)

mix_buf_mic:  list[np.ndarray] = []
mix_buf_loop: list[np.ndarray] = []
mix_lock = threading.Lock()

def cb_mix_mic(indata, frames, t, status):
    with mix_lock:
        mix_buf_mic.append(indata[:, 0].copy())
    _flush_mix()

def cb_mix_loop(indata, frames, t, status):
    with mix_lock:
        mix_buf_loop.append(indata[:, 0].copy())
    _flush_mix()

def _flush_mix():
    with mix_lock:
        while mix_buf_mic and mix_buf_loop:
            a = mix_buf_mic.pop(0)
            b = mix_buf_loop.pop(0)
            n = min(len(a), len(b))
            mixed = np.clip((a[:n] + b[:n]) * 0.5, -1.0, 1.0)
            _push(mixed.reshape(-1, 1))

# ─────────────────────────────────────────────────────────────
# STREAM MANAGER
# ─────────────────────────────────────────────────────────────
class StreamManager:
    """Opens the correct sounddevice stream(s) for the chosen mode."""

    def __init__(self):
        self._streams: list[sd.InputStream] = []

    def start(self, mode: str, mic_idx: int | None, loop_idx: int | None):
        self.stop()
        with mix_lock:
            mix_buf_mic.clear()
            mix_buf_loop.clear()

        def mk(device, callback):
            s = sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="float32",
                blocksize=BLOCKSIZE,
                device=device,
                callback=callback,
            )
            s.start()
            return s

        try:
            if mode == "Microphone":
                self._streams.append(mk(mic_idx, cb_mic))
                log(f"Mic open: {device_label(mic_idx)}", "ok")

            elif mode == "System Audio":
                if loop_idx is None:
                    log("No loopback device found — enable Stereo Mix in Windows Sound settings", "warn")
                    self._streams.append(mk(mic_idx, cb_mic))   # fallback to mic
                else:
                    self._streams.append(mk(loop_idx, cb_loop))
                    log(f"Loopback open: {device_label(loop_idx)}", "ok")

            elif mode == "Both":
                self._streams.append(mk(mic_idx, cb_mix_mic))
                log(f"Mic open: {device_label(mic_idx)}", "ok")
                if loop_idx is not None:
                    self._streams.append(mk(loop_idx, cb_mix_loop))
                    log(f"Loopback open: {device_label(loop_idx)}", "ok")
                else:
                    log("No loopback device — only mic active", "warn")

        except Exception as e:
            log(f"Stream error: {e}", "error")
            self.stop()

    def stop(self):
        for s in self._streams:
            try:
                s.stop()
                s.close()
            except Exception:
                pass
        self._streams.clear()

stream_mgr = StreamManager()
