import queue
import threading

WAVEFORM_BUFFER_SIZE = 80

audio_q: queue.Queue = queue.Queue(maxsize=500)
running: bool = False
engine_text = {"value": "Ready — press START"}
waveform_buf: list[float] = [0.0] * WAVEFORM_BUFFER_SIZE
audio_rms = {"v": 0.0}

history: list[dict] = []
history_lock = threading.Lock()
