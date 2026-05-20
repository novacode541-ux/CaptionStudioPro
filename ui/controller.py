import os
import time
import datetime
import threading
import queue
import torch
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, font as tkfont
import customtkinter as ctk

from core.logger import log, log_system, RECENT_LOG_LINES
from core.config_manager import state, save_config, DEFAULT_STATE
import core.shared_state as shared_state
import core.audio_engine as audio_engine
import core.whisper_engine as whisper_engine
from ui.overlay import CaptionOverlay

# Theme configuration
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

LANGUAGES = {
    "English":     "en",
    "Sinhala":     "si",
    "Japanese":    "ja",
    "French":      "fr",
    "Spanish":     "es",
    "German":      "de",
    "Chinese":     "zh",
    "Arabic":      "ar",
    "Hindi":       "hi",
    "Korean":      "ko",
    "Portuguese":  "pt",
    "Russian":     "ru",
    "Auto Detect": None,
}

MODEL_SIZES = ["tiny", "base", "small", "medium", "large-v2"]

class Controller(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Caption Studio Pro")
        self.geometry("960x700")
        self.minsize(900, 640)
        
        self.overlay: CaptionOverlay | None = None
        self._proc_thread: threading.Thread | None = None
        self.tab_buttons = {}
        
        self._build_ui()
        self.show_tab("Controls")
        self._refresh_ui()

        # Load whisper model in background
        threading.Thread(
            target=whisper_engine.load_model, daemon=True,
            kwargs={"on_done": self._on_model_ready}
        ).start()

    def _build_ui(self):
        # ── MAIN LAYOUT ────────────────────────────────────────
        # Sidebar Frame (Left)
        self.sidebar_frame = ctk.CTkFrame(self, width=220, corner_radius=0, fg_color="#18191c")
        self.sidebar_frame.pack(side="left", fill="y")
        self.sidebar_frame.pack_propagate(False)

        # Title / Brand
        self.logo_lbl = ctk.CTkLabel(
            self.sidebar_frame, text="CAPTION STUDIO PRO",
            font=("Impact", 20), text_color="#00d1ff"
        )
        self.logo_lbl.pack(pady=20, padx=10)

        # Hardware detector badge
        gpu = torch.cuda.is_available()
        hw_text = f"GPU: {torch.cuda.get_device_name(0)}" if gpu else "CPU mode"
        self.hw_lbl = ctk.CTkLabel(
            self.sidebar_frame, text=hw_text,
            font=("Consolas", 11),
            text_color="#2eb872" if gpu else "#ff9f0a"
        )
        self.hw_lbl.pack(pady=(0, 20))

        # Navigation menu buttons
        tabs_config = [
            ("Controls", "⚙️  Controls"),
            ("Style", "🎨  Style & Fonts"),
            ("Engine", "🧠  Whisper Engine"),
            ("Filters", "🛡️  Profanity Filters"),
            ("History", "📜  History Log"),
            ("AI Learn", "🤖  AI Word Learner"),
            ("About", "ℹ️  About App")
        ]
        for tab_id, label in tabs_config:
            btn = ctk.CTkButton(
                self.sidebar_frame, text=label,
                anchor="w", height=40,
                fg_color="transparent", text_color="#e8e8e8",
                hover_color="#2f3136", corner_radius=6,
                command=lambda tid=tab_id: self.show_tab(tid)
            )
            btn.pack(fill="x", padx=12, pady=3)
            self.tab_buttons[tab_id] = btn

        # Version label at bottom of sidebar
        self.ver_lbl = ctk.CTkLabel(
            self.sidebar_frame, text="v1.2  |  NovaCode",
            font=("Arial", 10), text_color="#555555"
        )
        self.ver_lbl.pack(side="bottom", pady=15)

        # Main Workspace Container (Right)
        self.main_container = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        self.main_container.pack(side="right", fill="both", expand=True, padx=15, pady=15)

        # Top section: Tab Frame pages
        self.tab_container = ctk.CTkFrame(self.main_container, corner_radius=12, fg_color="#202225")
        self.tab_container.pack(fill="both", expand=True, pady=(0, 15))

        # Initialize tab frames
        self.tab_frames = {}
        for tab_id, _ in tabs_config:
            frame = ctk.CTkFrame(self.tab_container, fg_color="transparent")
            self.tab_frames[tab_id] = frame

        self._build_controls_tab(self.tab_frames["Controls"])
        self._build_style_tab(self.tab_frames["Style"])
        self._build_engine_tab(self.tab_frames["Engine"])
        self._build_filters_tab(self.tab_frames["Filters"])
        self._build_history_tab(self.tab_frames["History"])
        self._build_ai_tab(self.tab_frames["AI Learn"])
        self._build_about_tab(self.tab_frames["About"])

        # Bottom section: Control dashboard
        self.bottom_dashboard = ctk.CTkFrame(self.main_container, corner_radius=12, height=180, fg_color="#18191c")
        self.bottom_dashboard.pack(fill="x", side="bottom")
        self.bottom_dashboard.pack_propagate(False)
        self.bottom_dashboard.grid_columnconfigure(0, weight=1) # Logs
        self.bottom_dashboard.grid_columnconfigure(1, weight=0) # Controls

        # Bottom Dashboard - Column 0: System logs
        self.log_panel = ctk.CTkFrame(self.bottom_dashboard, fg_color="transparent")
        self.log_panel.grid(row=0, column=0, sticky="nsew", padx=12, pady=12)
        ctk.CTkLabel(self.log_panel, text="System Log Console", font=("Arial", 11, "bold")).pack(anchor="w", pady=(0, 4))
        self.log_box = ctk.CTkTextbox(self.log_panel, font=("Consolas", 11), fg_color="#202225")
        self.log_box.pack(fill="both", expand=True)
        self.log_box.configure(state="disabled")

        # Bottom Dashboard - Column 1: Controls
        self.actions_panel = ctk.CTkFrame(self.bottom_dashboard, fg_color="transparent", width=220)
        self.actions_panel.grid(row=0, column=1, sticky="nsew", padx=15, pady=12)
        self.actions_panel.pack_propagate(False)

        self.launch_btn = ctk.CTkButton(
            self.actions_panel, text="▶  START CAPTIONS",
            font=("Arial", 14, "bold"), fg_color="#00d1ff", text_color="black",
            hover_color="#00b0d6", height=60, corner_radius=8,
            command=self._toggle
        )
        self.launch_btn.pack(fill="x", pady=(10, 8))

        self.overlay_btn = ctk.CTkButton(
            self.actions_panel, text="Hide Overlay",
            font=("Arial", 12), fg_color="#2f3136", text_color="#e8e8e8",
            hover_color="#444444", height=32, corner_radius=6,
            command=self._toggle_overlay
        )
        self.overlay_btn.pack(fill="x", pady=(0, 6))
        self.overlay_btn.pack_forget()  # hidden until overlay exists

        self.quick_status_lbl = ctk.CTkLabel(
            self.actions_panel, text="Ready — Press Start",
            font=("Arial", 11), text_color="#888888"
        )
        self.quick_status_lbl.pack()

    # ── TAB SWITCHING ──────────────────────────────────────
    def show_tab(self, tab_id):
        # Hide all frames
        for frame in self.tab_frames.values():
            frame.pack_forget()
        
        # Show chosen frame
        self.tab_frames[tab_id].pack(fill="both", expand=True, padx=20, pady=20)

        # Recolor tab buttons
        for tid, btn in self.tab_buttons.items():
            if tid == tab_id:
                btn.configure(fg_color="#00d1ff", text_color="black", hover_color="#00b0d6")
            else:
                btn.configure(fg_color="transparent", text_color="#e8e8e8", hover_color="#2f3136")

    # ── CONTROLS TAB ──────────────────────────────────────
    def _build_controls_tab(self, p: ctk.CTkFrame):
        p.columnconfigure(1, weight=1)
        r = 0

        # Language dropdown
        self._lbl(p, r, "Recognition Language")
        self.lang_v = tk.StringVar(value=self._code_to_name(state["language"]))
        self.lang_menu = ctk.CTkOptionMenu(
            p, variable=self.lang_v, values=list(LANGUAGES.keys()),
            command=lambda v: state.update({"language": LANGUAGES.get(v, "en")})
        )
        self.lang_menu.grid(row=r, column=1, padx=10, pady=6, sticky="ew")
        r += 1

        # Mode dropdown
        self._lbl(p, r, "Task Mode")
        self.task_v = tk.StringVar(value=state["task"])
        self.task_menu = ctk.CTkOptionMenu(
            p, variable=self.task_v, values=["transcribe", "translate"],
            command=lambda v: state.update({"task": v})
        )
        self.task_menu.grid(row=r, column=1, padx=10, pady=6, sticky="ew")
        r += 1

        # Audio source mode
        self._lbl(p, r, "Audio Capture Mode")
        self.src_v = tk.StringVar(value=state["audio_mode"])
        self.src_menu = ctk.CTkOptionMenu(
            p, variable=self.src_v, values=["Microphone", "System Audio", "Both"],
            command=lambda v: state.update({"audio_mode": v})
        )
        self.src_menu.grid(row=r, column=1, padx=10, pady=6, sticky="ew")
        r += 1

        # Microphone device picker
        all_devs    = audio_engine.list_input_devices()
        dev_names   = ["Default"] + [d["name"] for d in all_devs]
        self._dev_map = {d["name"]: d["index"] for d in all_devs}

        self._lbl(p, r, "Microphone Device")
        cur_mic = audio_engine.device_label(state.get("mic_device_index"))
        self.mic_v = tk.StringVar(value=cur_mic if cur_mic in dev_names else "Default")
        self.mic_menu = ctk.CTkOptionMenu(
            p, variable=self.mic_v, values=dev_names,
            command=lambda v: state.update({"mic_device_index": self._dev_map.get(v)})
        )
        self.mic_menu.grid(row=r, column=1, padx=10, pady=6, sticky="ew")
        r += 1

        # Loopback device picker
        auto_loop = audio_engine.find_loopback_device()
        if auto_loop is not None and state.get("loop_device_index") is None:
            state["loop_device_index"] = auto_loop

        self._lbl(p, r, "Loopback Device (Capture)")
        loop_names  = ["None"] + [d["name"] for d in all_devs]
        cur_loop    = audio_engine.device_label(state.get("loop_device_index"))
        self.loop_v = tk.StringVar(value=cur_loop if cur_loop in loop_names else "None")
        self.loop_menu = ctk.CTkOptionMenu(
            p, variable=self.loop_v, values=loop_names,
            command=lambda v: state.update({"loop_device_index": (self._dev_map.get(v) if v != "None" else None)})
        )
        self.loop_menu.grid(row=r, column=1, padx=10, pady=6, sticky="ew")
        r += 1

        # Speed slider
        self._lbl(p, r, "Update Interval (s)")
        self.spd_lbl = ctk.CTkLabel(p, text=f"{state['speed']:.1f}s", font=("Arial", 11, "bold"))
        self.spd_lbl.grid(row=r, column=2, padx=(0, 10))
        self.spd_slider = ctk.CTkSlider(
            p, from_=0.5, to=8.0,
            command=self._on_speed_slider
        )
        self.spd_slider.grid(row=r, column=1, padx=10, pady=6, sticky="ew")
        self.spd_slider.set(state["speed"])
        r += 1

        # Noise gate slider
        self._lbl(p, r, "Noise Gate Level")
        self.ng_lbl = ctk.CTkLabel(p, text=f"{state['noise_gate']:.3f}", font=("Arial", 11, "bold"))
        self.ng_lbl.grid(row=r, column=2, padx=(0, 10))
        self.ng_slider = ctk.CTkSlider(
            p, from_=0.0, to=0.05,
            command=self._on_noise_gate_slider
        )
        self.ng_slider.grid(row=r, column=1, padx=10, pady=6, sticky="ew")
        self.ng_slider.set(state["noise_gate"])
        r += 1

        # Pause on hide toggle
        self._lbl(p, r, "Pause on Overlay Hide")
        self.pause_on_hide_switch = ctk.CTkSwitch(
            p, text="Enabled",
            command=lambda: state.update({"pause_transcription_on_hide": self.pause_on_hide_switch.get()})
        )
        self.pause_on_hide_switch.grid(row=r, column=1, padx=10, pady=6, sticky="w")
        if state.get("pause_transcription_on_hide", True):
            self.pause_on_hide_switch.select()
        else:
            self.pause_on_hide_switch.deselect()
        r += 1

        # Opacity slider
        self.op_lbl = ctk.CTkLabel(p, text=f"{int(state['opacity']*100)}%", font=("Arial", 11, "bold"))
        self.op_lbl.grid(row=r, column=2, padx=(0, 10))
        self.op_slider = ctk.CTkSlider(
            p, from_=0.1, to=1.0,
            command=self._on_opacity_slider
        )
        self.op_slider.grid(row=r, column=1, padx=10, pady=6, sticky="ew")
        self.op_slider.set(state["opacity"])
        r += 1

        # Settings Save & Export
        action_frame = ctk.CTkFrame(p, fg_color="transparent")
        action_frame.grid(row=r, column=0, columnspan=3, padx=10, pady=15, sticky="ew")
        action_frame.columnconfigure((0, 1, 2, 3), weight=1)

        ctk.CTkButton(action_frame, text="Save Settings", fg_color="#2f3136", hover_color="#444444", command=self._save)\
            .grid(row=0, column=0, padx=4, sticky="ew")
        ctk.CTkButton(action_frame, text="Export TXT", fg_color="#2f3136", hover_color="#444444", command=self._export_txt)\
            .grid(row=0, column=1, padx=4, sticky="ew")
        ctk.CTkButton(action_frame, text="Export SRT", fg_color="#2f3136", hover_color="#444444", command=self._export_srt)\
            .grid(row=0, column=2, padx=4, sticky="ew")
        ctk.CTkButton(action_frame, text="Clear History", fg_color="#ff3b30", text_color="white", hover_color="#d62218", command=self._clear_history)\
            .grid(row=0, column=3, padx=4, sticky="ew")

    # ── STYLE TAB ─────────────────────────────────────────
    def _build_style_tab(self, p: ctk.CTkFrame):
        p.columnconfigure(1, weight=1)
        r = 0

        # Font family
        self._lbl(p, r, "Font Family")
        families   = sorted(set(tkfont.families()))
        self.ff_v  = tk.StringVar(value=state["font_family"])
        self.ff_menu = ctk.CTkOptionMenu(
            p, variable=self.ff_v, values=families,
            command=lambda v: (state.update({"font_family": v}), self._update_preview())
        )
        self.ff_menu.grid(row=r, column=1, padx=10, pady=6, sticky="ew")
        r += 1

        # Font size
        self._lbl(p, r, "Font Size")
        self.fs_lbl = ctk.CTkLabel(p, text=str(state["font_size"]), font=("Arial", 11, "bold"))
        self.fs_lbl.grid(row=r, column=2, padx=(0, 10))
        self.fs_slider = ctk.CTkSlider(
            p, from_=10, to=96,
            command=self._on_font_size_slider
        )
        self.fs_slider.grid(row=r, column=1, padx=10, pady=6, sticky="ew")
        self.fs_slider.set(state["font_size"])
        r += 1

        # Colors Row
        self._lbl(p, r, "Custom Colors")
        colors_frame = ctk.CTkFrame(p, fg_color="transparent")
        colors_frame.grid(row=r, column=1, padx=10, pady=6, sticky="w")

        ctk.CTkLabel(colors_frame, text="Text color: ").pack(side="left")
        self.tc_sw = ctk.CTkFrame(colors_frame, width=36, height=24, fg_color=state["font_color"], cursor="hand2", corner_radius=4)
        self.tc_sw.pack(side="left", padx=(0, 20))
        self.tc_sw.bind("<Button-1>", self._pick_text)

        ctk.CTkLabel(colors_frame, text="Background: ").pack(side="left")
        self.bc_sw = ctk.CTkFrame(colors_frame, width=36, height=24, fg_color=state["bg_color"], cursor="hand2", corner_radius=4)
        self.bc_sw.pack(side="left")
        self.bc_sw.bind("<Button-1>", self._pick_bg)
        r += 1

        # Width
        self._lbl(p, r, "Overlay Width")
        self.ow_lbl = ctk.CTkLabel(p, text=str(state["overlay_w"]), font=("Arial", 11, "bold"))
        self.ow_lbl.grid(row=r, column=2, padx=(0, 10))
        self.ow_slider = ctk.CTkSlider(
            p, from_=300, to=1920,
            command=self._on_width_slider
        )
        self.ow_slider.grid(row=r, column=1, padx=10, pady=6, sticky="ew")
        self.ow_slider.set(state["overlay_w"])
        r += 1

        # Height
        self._lbl(p, r, "Overlay Height")
        self.oh_lbl = ctk.CTkLabel(p, text=str(state["overlay_h"]), font=("Arial", 11, "bold"))
        self.oh_lbl.grid(row=r, column=2, padx=(0, 10))
        self.oh_slider = ctk.CTkSlider(
            p, from_=60, to=500,
            command=self._on_height_slider
        )
        self.oh_slider.grid(row=r, column=1, padx=10, pady=6, sticky="ew")
        self.oh_slider.set(state["overlay_h"])
        r += 1

        # Preview area
        self._lbl(p, r, "Font Preview")
        self.preview = ctk.CTkLabel(
            p, text="Sample Caption Text",
            font=(state["font_family"], 16, "bold"),
            text_color=state["font_color"],
            fg_color=state["bg_color"],
            corner_radius=8, height=45
        )
        self.preview.grid(row=r, column=1, columnspan=2, padx=10, pady=10, sticky="ew")

    # ── ENGINE TAB ────────────────────────────────────────
    def _build_engine_tab(self, p: ctk.CTkFrame):
        p.columnconfigure(1, weight=1)
        r = 0

        self._lbl(p, r, "Whisper Model Size")
        self.model_v = tk.StringVar(value=state["model_size"])
        self.model_menu = ctk.CTkOptionMenu(
            p, variable=self.model_v, values=MODEL_SIZES,
            command=lambda v: state.update({"model_size": v})
        )
        self.model_menu.grid(row=r, column=1, padx=10, pady=6, sticky="w")
        r += 1

        hint_lbl = ctk.CTkLabel(
            p, text="Local offline models should be placed in: ./models/<size>/",
            font=("Arial", 11), text_color="#888888"
        )
        hint_lbl.grid(row=r, column=0, columnspan=2, padx=10, pady=(0, 10), sticky="w")
        r += 1

        # Compute device
        self._lbl(p, r, "Compute Hardware")
        self.dev_v = tk.StringVar(value=state.get("device", "auto"))
        self.dev_menu = ctk.CTkOptionMenu(
            p, variable=self.dev_v, values=["auto", "cuda", "cpu"],
            command=lambda v: state.update({"device": v})
        )
        self.dev_menu.grid(row=r, column=1, padx=10, pady=6, sticky="w")
        r += 1

        # Max History Limit
        self._lbl(p, r, "History Line Limit")
        self.mh_lbl = ctk.CTkLabel(p, text=str(state["max_history"]), font=("Arial", 11, "bold"))
        self.mh_lbl.grid(row=r, column=2, padx=(0, 10))
        self.mh_slider = ctk.CTkSlider(
            p, from_=10, to=300,
            command=self._on_max_history_slider
        )
        self.mh_slider.grid(row=r, column=1, padx=10, pady=6, sticky="ew")
        self.mh_slider.set(state["max_history"])
        r += 1

        # Reload / Save Panel
        ctrl_frame = ctk.CTkFrame(p, fg_color="transparent")
        ctrl_frame.grid(row=r, column=0, columnspan=3, padx=10, pady=15, sticky="ew")
        ctrl_frame.columnconfigure((0, 1), weight=1)

        self.reload_btn = ctk.CTkButton(
            ctrl_frame, text="Reload Model Size", fg_color="#2f3136",
            hover_color="#444444", command=self._reload_model
        )
        self.reload_btn.grid(row=0, column=0, padx=4, sticky="ew")

        ctk.CTkButton(ctrl_frame, text="Save Settings Bundle", fg_color="#2f3136",
                      hover_color="#444444", command=self._save)\
            .grid(row=0, column=1, padx=4, sticky="ew")
        r += 1

        # Status Line
        self.eng_lbl = ctk.CTkLabel(p, text="Model Status: Not loaded", font=("Consolas", 12), text_color="#888888")
        self.eng_lbl.grid(row=r, column=0, columnspan=3, padx=10, pady=4, sticky="w")

    # ── FILTERS TAB ───────────────────────────────────────
    def _build_filters_tab(self, p: ctk.CTkFrame):
        p.columnconfigure(1, weight=1)

        self._lbl(p, 0, "Profanity Filter")
        self.prof_filter_switch = ctk.CTkSwitch(
            p, text="Enabled",
            command=self._on_profanity_switch
        )
        self.prof_filter_switch.grid(row=0, column=1, padx=10, pady=6, sticky="w")
        if state.get("profanity_filter", False):
            self.prof_filter_switch.select()
        else:
            self.prof_filter_switch.deselect()

        ctk.CTkLabel(p, text="Banned Words List (One word per line):", font=("Arial", 12, "bold"))\
            .grid(row=1, column=0, columnspan=2, padx=10, pady=(15, 4), sticky="w")

        self.ban_text = ctk.CTkTextbox(p, height=180, font=("Consolas", 12))
        self.ban_text.grid(row=2, column=0, columnspan=2, padx=10, pady=6, sticky="ew")
        self.ban_text.insert("end", "\n".join(state.get("profanity_words", [])))

        ctk.CTkButton(p, text="Save Filter List", fg_color="#2f3136", hover_color="#444444", command=self._save_filters)\
            .grid(row=3, column=0, columnspan=2, padx=10, pady=10, sticky="ew")

    # ── HISTORY TAB ───────────────────────────────────────
    def _build_history_tab(self, p: ctk.CTkFrame):
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(0, weight=1)

        self.hist_text = ctk.CTkTextbox(p, font=("Consolas", 12))
        self.hist_text.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)
        self.hist_text.configure(state="disabled")

    # ── AI LEARN TAB ──────────────────────────────────────
    def _build_ai_tab(self, p: ctk.CTkFrame):
        p.columnconfigure(1, weight=1)

        self._lbl(p, 0, "AI Word Learning")
        self.ai_learn_switch = ctk.CTkSwitch(
            p, text="Enabled",
            command=self._on_ai_switch
        )
        self.ai_learn_switch.grid(row=0, column=1, padx=10, pady=6, sticky="w")
        if state.get("ai_learning", True):
            self.ai_learn_switch.select()
        else:
            self.ai_learn_switch.deselect()

        ctk.CTkLabel(p, text="Add Dynamic Correction Dictionary Target:", font=("Arial", 12, "bold"))\
            .grid(row=1, column=0, columnspan=2, padx=10, pady=(15, 4), sticky="w")

        input_frame = ctk.CTkFrame(p, fg_color="transparent")
        input_frame.grid(row=2, column=0, columnspan=2, padx=10, pady=6, sticky="ew")
        input_frame.columnconfigure((0, 2), weight=1)

        self.wrong_e = ctk.CTkEntry(input_frame, placeholder_text="Whisper mistake (e.g. helloo)")
        self.wrong_e.grid(row=0, column=0, padx=(0, 4), sticky="ew")
        
        ctk.CTkLabel(input_frame, text="→", font=("Arial", 16, "bold")).grid(row=0, column=1, padx=6)
        
        self.right_e = ctk.CTkEntry(input_frame, placeholder_text="Correct text (e.g. hello)")
        self.right_e.grid(row=0, column=2, padx=(4, 0), sticky="ew")

        ctk.CTkButton(p, text="Add Active Correction", fg_color="#2f3136", hover_color="#444444", command=self._add_correction)\
            .grid(row=3, column=0, columnspan=2, padx=10, pady=8, sticky="ew")

        ctk.CTkLabel(p, text="Top Words Captured this Session:", font=("Arial", 12, "bold"))\
            .grid(row=4, column=0, columnspan=2, padx=10, pady=(15, 4), sticky="w")

        self.words_box = ctk.CTkTextbox(p, height=140, font=("Consolas", 11))
        self.words_box.grid(row=5, column=0, columnspan=2, padx=10, pady=4, sticky="ew")
        self.words_box.configure(state="disabled")

    # ── ABOUT TAB ─────────────────────────────────────────
    def _build_about_tab(self, p: ctk.CTkFrame):
        p.columnconfigure(0, weight=1)

        ctk.CTkLabel(p, text="Caption Studio Pro", font=("Arial", 22, "bold")).pack(pady=(30, 2))
        ctk.CTkLabel(p, text="v1.2  -  Modular Edition", font=("Arial", 12), text_color="#888888").pack(pady=(0, 15))

        sep = ctk.CTkFrame(p, height=2, fg_color="#3a3b3c")
        sep.pack(fill="x", padx=40, pady=10)

        ctk.CTkLabel(p, text="Licensed under GNU GPL v3", font=("Arial", 13, "bold")).pack(pady=4)
        ctk.CTkLabel(p, text="Copyright © 2026 NovaCode. All rights reserved.", font=("Arial", 11), text_color="#888888").pack(pady=2)

        sep2 = ctk.CTkFrame(p, height=2, fg_color="#3a3b3c")
        sep2.pack(fill="x", padx=40, pady=10)

        notice = (
            "This program is free software: you can redistribute it and/or modify\n"
            "it under the terms of the GNU General Public License as published by\n"
            "the Free Software Foundation, either version 3 of the License, or\n"
            "(at your option) any later version.\n\n"
            "This program is distributed in the hope that it will be useful,\n"
            "but WITHOUT ANY WARRANTY; without even the implied warranty of\n"
            "MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the\n"
            "GNU General Public License for more details."
        )
        ctk.CTkLabel(p, text=notice, font=("Arial", 11), justify="center", wraplength=480, text_color="#aaaaaa").pack(padx=20, pady=10)

        def _open_gpl(_=None):
            import webbrowser
            webbrowser.open("https://www.gnu.org/licenses/gpl-3.0.html")

        lnk = ctk.CTkLabel(p, text="https://www.gnu.org/licenses/gpl-3.0.html", font=("Arial", 11, "underline"), cursor="hand2", text_color="#00d1ff")
        lnk.pack(pady=10)
        lnk.bind("<Button-1>", _open_gpl)

    # ── EVENT HANDLERS & HELPERS ──────────────────────────
    def _lbl(self, p, row, text):
        ctk.CTkLabel(p, text=text, anchor="w", font=("Arial", 13, "bold"))\
            .grid(row=row, column=0, padx=10, pady=6, sticky="w")

    def _code_to_name(self, code):
        for n, c in LANGUAGES.items():
            if c == code:
                return n
        return "English"

    def _on_speed_slider(self, val):
        v = round(float(val), 1)
        state["speed"] = v
        self.spd_lbl.configure(text=f"{v:.1f}s")

    def _on_noise_gate_slider(self, val):
        v = float(val)
        state["noise_gate"] = v
        self.ng_lbl.configure(text=f"{v:.3f}")

    def _on_opacity_slider(self, val):
        v = float(val)
        state["opacity"] = v
        self.op_lbl.configure(text=f"{int(v*100)}%")

    def _on_font_size_slider(self, val):
        v = int(float(val))
        state["font_size"] = v
        self.fs_lbl.configure(text=str(v))
        self._update_preview()

    def _on_width_slider(self, val):
        v = int(float(val))
        state["overlay_w"] = v
        self.ow_lbl.configure(text=str(v))
        self._resize_overlay()

    def _on_height_slider(self, val):
        v = int(float(val))
        state["overlay_h"] = v
        self.oh_lbl.configure(text=str(v))
        self._resize_overlay()

    def _on_max_history_slider(self, val):
        v = int(float(val))
        state["max_history"] = v
        self.mh_lbl.configure(text=str(v))

    def _on_profanity_switch(self):
        state["profanity_filter"] = self.prof_filter_switch.get()

    def _on_ai_switch(self):
        state["ai_learning"] = self.ai_learn_switch.get()

    def _pick_text(self, _=None):
        c = colorchooser.askcolor(color=state["font_color"], title="Text Color")[1]
        if c:
            state["font_color"] = c
            self.tc_sw.configure(fg_color=c)
            self._update_preview()

    def _pick_bg(self, _=None):
        c = colorchooser.askcolor(color=state["bg_color"], title="BG Color")[1]
        if c:
            state["bg_color"] = c
            self.bc_sw.configure(fg_color=c)
            self._update_preview()

    def _update_preview(self):
        if hasattr(self, "preview"):
            fs = max(8, int(state["font_size"]) // 2)
            self.preview.configure(
                font=(state["font_family"], fs, "bold"),
                text_color=state["font_color"],
                fg_color=state["bg_color"]
            )

    def _resize_overlay(self):
        if self.overlay and self.overlay.root.winfo_exists():
            x = self.overlay.root.winfo_x()
            y = self.overlay.root.winfo_y()
            w = state["overlay_w"]
            h = state["overlay_h"]
            self.overlay._update_geometry(x, y, w, h)

    def _reload_model(self):
        sz = self.model_v.get()
        state["model_size"] = sz
        self.reload_btn.configure(text="Loading…", state="disabled")
        threading.Thread(
            target=whisper_engine.load_model, daemon=True,
            kwargs={"size": sz, "on_done": self._on_model_ready}
        ).start()

    def _on_model_ready(self):
        self.after(0, lambda: self.reload_btn.configure(text="Reload Model Size", state="normal"))

    def _save_filters(self):
        words = [w.strip()
                 for w in self.ban_text.get("1.0", "end").splitlines()
                 if w.strip()]
        state["profanity_words"] = words
        log("Filter list saved.", "ok")

    def _add_correction(self):
        w = self.wrong_e.get().strip()
        r = self.right_e.get().strip()
        if w and r:
            whisper_engine.learner.add_correction(w, r)
            log(f"Correction: '{w}' → '{r}'", "ok")
            self.wrong_e.delete(0, "end")
            self.right_e.delete(0, "end")

    def _save(self):
        save_config(state)
        log("Settings saved.", "ok")
        messagebox.showinfo("Saved", "Settings saved!")

    def _export_txt(self):
        with shared_state.history_lock:
            hist_copy = list(shared_state.history)
        if not hist_copy:
            messagebox.showinfo("Empty", "No captions yet."); return
        p = filedialog.asksaveasfilename(defaultextension=".txt",
                                          filetypes=[("Text", "*.txt")],
                                          initialfile="captions.txt")
        if p:
            try:
                with open(p, "w", encoding="utf-8") as f:
                    for e in hist_copy:
                        f.write(f"[{e['time']}] {e['text']}\n")
                log(f"Exported TXT → {os.path.basename(p)}", "ok")
            except Exception as e:
                log(f"Export TXT failed: {e}", "error")

    def _export_srt(self):
        with shared_state.history_lock:
            hist_copy = list(shared_state.history)
        if not hist_copy:
            messagebox.showinfo("Empty", "No captions yet."); return
        p = filedialog.asksaveasfilename(defaultextension=".srt",
                                          filetypes=[("SRT", "*.srt")],
                                          initialfile="captions.srt")
        if p:
            try:
                with open(p, "w", encoding="utf-8") as f:
                    for i, e in enumerate(hist_copy, 1):
                        t = e["time"]
                        f.write(f"{i}\n{t},000 --> {t},999\n{e['text']}\n\n")
                log(f"Exported SRT → {os.path.basename(p)}", "ok")
            except Exception as e:
                log(f"Export SRT failed: {e}", "error")

    def _clear_history(self):
        with shared_state.history_lock:
            shared_state.history.clear()
        log("History cleared.", "ok")

    def _toggle(self):
        if shared_state.running:
            self._stop()
        else:
            self._start()

    def _start(self):
        if not whisper_engine.get_model():
            messagebox.showwarning("Not ready", "Model is still loading. Please wait.")
            return
        
        shared_state.running = True
        shared_state.engine_text["value"] = "Listening…"

        audio_engine.stream_mgr.start(
            mode     = state["audio_mode"],
            mic_idx  = state.get("mic_device_index"),
            loop_idx = state.get("loop_device_index"),
        )

        self._proc_thread = threading.Thread(target=whisper_engine.process_audio, daemon=True)
        self._proc_thread.start()

        self.overlay = CaptionOverlay(self, close_cb=self._stop)
        self.overlay_btn.pack(fill="x", pady=(0, 6), before=self.quick_status_lbl)
        self.overlay_btn.configure(text="Hide Overlay")
        self.launch_btn.configure(
            text="■  STOP CAPTIONS",
            fg_color="#ff3b30", text_color="white", hover_color="#d62218"
        )
        self.quick_status_lbl.configure(text="Engine ACTIVE", text_color="#00d1ff")
        log("Captions started.", "ok")

    def _stop(self):
        shared_state.running = False
        audio_engine.stream_mgr.stop()

        if self.overlay:
            self.overlay.destroy()
            self.overlay = None

        self.overlay_btn.pack_forget()
        self.launch_btn.configure(
            text="▶  START CAPTIONS",
            fg_color="#00d1ff", text_color="black", hover_color="#00b0d6"
        )
        self.quick_status_lbl.configure(text="Engine Inactive", text_color="#888888")
        log("Captions stopped.", "ok")

    # ── UI REFRESH LOOP ─────────────────────────────────────
    def _refresh_ui(self):
        try:
            if not self.winfo_exists():
                return
            # 1. Update system logs safely
            self.log_box.configure(state="normal")
            self.log_box.delete("1.0", "end")
            recent_logs = log_system.get_recent(RECENT_LOG_LINES)
            self.log_box.insert("end", "\n".join(recent_logs))
            self.log_box.see("end")
            self.log_box.configure(state="disabled")

            # 2. Update History logs safely
            self.hist_text.configure(state="normal")
            self.hist_text.delete("1.0", "end")
            with shared_state.history_lock:
                recent_hist = list(shared_state.history[-60:])
            for e in reversed(recent_hist):
                self.hist_text.insert("end", f"[{e['time']}]  {e['text']}\n")
            self.hist_text.configure(state="disabled")

            # 3. Update AI learner stats safely
            self.words_box.configure(state="normal")
            self.words_box.delete("1.0", "end")
            top_words = whisper_engine.learner.top(20)
            for word, cnt in top_words:
                self.words_box.insert("end", f"{cnt:>5}×  {word}\n")
            self.words_box.configure(state="disabled")

            # 4. Update Engine Status info labels
            if hasattr(self, "eng_lbl"):
                m = state["model_size"] if whisper_engine.get_model() else "Loading model..."
                d = "GPU" if (whisper_engine.get_model() and torch.cuda.is_available()) else "CPU"
                self.eng_lbl.configure(
                    text=f"Current Model: {m}  |  Compute Dev: {d}  |  Engine Running: {shared_state.running}"
                )

        except Exception:
            pass
        finally:
            try:
                if self.winfo_exists():
                    self.after(80, self._refresh_ui)
            except Exception:
                pass


    # ── OVERLAY VISIBILITY TOGGLE ──────────────────────────
    def _toggle_overlay(self):
        if not self.overlay:
            return
        if self.overlay.root.winfo_viewable():
            self._hide_overlay()
        else:
            self._show_overlay()

    def _hide_overlay(self):
        if not self.overlay:
            return
        self.overlay.hide()
        self.overlay_btn.configure(text="Show Overlay")
        if state.get("pause_transcription_on_hide", True):
            audio_engine.stream_mgr.stop()
            log("Overlay hidden — audio paused", "info")

    def _show_overlay(self):
        if not self.overlay:
            return
        self.overlay.show()
        self.overlay_btn.configure(text="Hide Overlay")
        if state.get("pause_transcription_on_hide", True):
            audio_engine.stream_mgr.start(
                mode=state["audio_mode"],
                mic_idx=state.get("mic_device_index"),
                loop_idx=state.get("loop_device_index"),
            )
            log("Overlay shown — audio resumed", "info")

    def _toggle_overlay_visualizer(self):
        if self.overlay:
            self.overlay.toggle_visualizer()

    def on_close(self):
        save_config(state)
        audio_engine.stream_mgr.stop()
        self.destroy()
