import tkinter as tk
from core.config_manager import state
import core.shared_state as shared_state

# UI CONSTANTS
CAPTION_WRAPLENGTH_OFFSET = 40
CAPTION_LABEL_PADY = 8
CAPTION_LABEL_PADX = 14
TOP_BAR_HEIGHT = 22
MIN_OVERLAY_WIDTH = 300
MIN_OVERLAY_HEIGHT = 80
MAX_OVERLAY_WIDTH = 3840
MAX_OVERLAY_HEIGHT = 2160
OVERLAY_TICK_DELAY_MS = 40
SNAP_THRESHOLD = 15
RESIZE_ZONE_SIZE = 8

class CaptionOverlay:
    def __init__(self, master, close_cb=None):
        self.master = master
        self.close_cb = close_cb
        self.root = tk.Toplevel(master)
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)

        x, y = state["overlay_x"], state["overlay_y"]
        w, h = state["overlay_w"], state["overlay_h"]
        self.root.geometry(f"{w}x{h}+{x}+{y}")

        self._dx = self._dy = 0
        self._resize_dir = None
        self._resize_data = {}
        self._last_text = ""
        self._last_opacity = -1
        self.visualizer_timer_id = None
        self._build()
        self._tick()
        if state.get("show_visualizer", True):
            self._start_visualizer()

    def _build(self):
        bg = state["bg_color"]

        self.outer = tk.Frame(self.root, bg=bg)
        self.outer.pack(expand=True, fill="both")

        # ── Top drag bar ─────────────────────────────────────
        self.bar = tk.Frame(self.outer, bg="#111111", height=TOP_BAR_HEIGHT, cursor="fleur")
        self.bar.pack(fill="x", side="top")
        self.bar.pack_propagate(False)

        tk.Label(self.bar, text="≡ Caption Studio Pro",
                 fg="#555", bg="#111111", font=("Arial", 8)
                 ).pack(side="left", padx=8)

        close_lbl = tk.Label(self.bar, text="✕", fg="#888", bg="#111111",
                             cursor="hand2", font=("Arial", 10, "bold"), padx=8)
        close_lbl.pack(side="right")
        close_lbl.bind("<Button-1>", lambda _: self._on_close())

        for w in (self.bar,) + tuple(self.bar.winfo_children()):
            try:
                w.bind("<Button-1>",  self._drag_start)
                w.bind("<B1-Motion>", self._drag_move)
            except Exception:
                pass

        # ── Caption label ────────────────────────────────────
        self.label = tk.Label(
            self.outer,
            text=shared_state.engine_text["value"],
            fg=state["font_color"], bg=bg,
            font=(state["font_family"], int(state["font_size"]), "bold"),
            wraplength=state["overlay_w"] - CAPTION_WRAPLENGTH_OFFSET,
            justify="center", padx=CAPTION_LABEL_PADX, pady=CAPTION_LABEL_PADY,
        )
        self.label.pack(expand=True, fill="both")
        self.label.bind("<Button-1>",  self._drag_start)
        self.label.bind("<B1-Motion>", self._drag_move)

        # ── Visualizer canvas (embedded in overlay) ──────────
        self.gui_wave = tk.Canvas(self.outer, height=50, bg=bg,
                                  highlightthickness=0)
        self.gui_wave.pack(side="bottom", fill="x")
        if not state.get("show_visualizer", True):
            self.gui_wave.pack_forget()

        # ── Context menu ─────────────────────────────────────
        self._build_context_menu()

        # ── Resize handles ───────────────────────────────────
        self._build_resize_handles()

    def _build_resize_handles(self):
        bg = state["bg_color"]
        zones = {}

        zones["n"] = tk.Frame(self.outer, bg=bg, cursor="size_ns", height=RESIZE_ZONE_SIZE)
        zones["n"].place(x=RESIZE_ZONE_SIZE, y=0, relwidth=1.0, anchor="n", width=-2*RESIZE_ZONE_SIZE)

        zones["s"] = tk.Frame(self.outer, bg=bg, cursor="size_ns", height=RESIZE_ZONE_SIZE)
        zones["s"].place(x=RESIZE_ZONE_SIZE, rely=1.0, relwidth=1.0, anchor="s", width=-2*RESIZE_ZONE_SIZE)

        zones["w"] = tk.Frame(self.outer, bg=bg, cursor="size_we", width=RESIZE_ZONE_SIZE)
        zones["w"].place(x=0, y=RESIZE_ZONE_SIZE, relheight=1.0, anchor="nw", height=-2*RESIZE_ZONE_SIZE)

        zones["e"] = tk.Frame(self.outer, bg=bg, cursor="size_we", width=RESIZE_ZONE_SIZE)
        zones["e"].place(relx=1.0, y=RESIZE_ZONE_SIZE, relheight=1.0, anchor="ne", height=-2*RESIZE_ZONE_SIZE)

        zones["nw"] = tk.Frame(self.outer, bg=bg, cursor="size_nw_se", width=RESIZE_ZONE_SIZE, height=RESIZE_ZONE_SIZE)
        zones["nw"].place(x=0, y=0, anchor="nw")

        zones["ne"] = tk.Frame(self.outer, bg=bg, cursor="size_ne_sw", width=RESIZE_ZONE_SIZE, height=RESIZE_ZONE_SIZE)
        zones["ne"].place(relx=1.0, y=0, anchor="ne")

        zones["sw"] = tk.Frame(self.outer, bg=bg, cursor="size_ne_sw", width=RESIZE_ZONE_SIZE, height=RESIZE_ZONE_SIZE)
        zones["sw"].place(x=0, rely=1.0, anchor="sw")

        self.grip = tk.Label(self.outer, text="⊿", fg="#555", bg=bg,
                             cursor="size_nw_se", font=("Arial", 11))
        self.grip.place(relx=1.0, rely=1.0, anchor="se")

        for dir_name, frame in zones.items():
            frame.bind("<Button-1>", lambda e, d=dir_name: self._res_start(e, d))
            frame.bind("<B1-Motion>", lambda e, d=dir_name: self._res_drag(e, d))

        self.grip.bind("<Button-1>", lambda e: self._res_start(e, "se"))
        self.grip.bind("<B1-Motion>", lambda e: self._res_drag(e, "se"))

        self._resize_zones = zones

    def _build_context_menu(self):
        self._ctx_menu = tk.Menu(self.root, tearoff=False, bg="#222", fg="#eee",
                                 activebackground="#444", activeforeground="#fff")
        self._ctx_menu.add_command(
            label="Toggle Visualizer",
            command=self.toggle_visualizer
        )
        for widget in (self.outer, self.label, self.bar):
            widget.bind("<Button-3>", self._show_context_menu)

    def _show_context_menu(self, e):
        try:
            self._ctx_menu.tk_popup(e.x_root, e.y_root)
        finally:
            self._ctx_menu.grab_release()

    # ── Drag ────────────────────────────────────────────────
    def _drag_start(self, e):
        self._dx = e.x_root - self.root.winfo_x()
        self._dy = e.y_root - self.root.winfo_y()

    def _drag_move(self, e):
        x = e.x_root - self._dx
        y = e.y_root - self._dy
        w = self.root.winfo_width()
        h = self.root.winfo_height()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()

        if abs(x) < SNAP_THRESHOLD:
            x = 0
        elif abs(x + w - sw) < SNAP_THRESHOLD:
            x = sw - w
        if abs(y) < SNAP_THRESHOLD:
            y = 0
        elif abs(y + h - sh) < SNAP_THRESHOLD:
            y = sh - h

        self.root.geometry(f"+{x}+{y}")
        state["overlay_x"] = x
        state["overlay_y"] = y

    # ── Resize ───────────────────────────────────────────────
    def _res_start(self, e, direction="se"):
        self._resize_dir = direction
        self._resize_data = {
            "x": self.root.winfo_x(),
            "y": self.root.winfo_y(),
            "w": self.root.winfo_width(),
            "h": self.root.winfo_height(),
            "rx": e.x_root,
            "ry": e.y_root,
        }

    def _res_drag(self, e, direction=None):
        d = self._resize_data
        dir = direction or self._resize_dir
        dx = e.x_root - d["rx"]
        dy = e.y_root - d["ry"]

        x, y, w, h = d["x"], d["y"], d["w"], d["h"]
        if "e" in dir:
            w = d["w"] + dx
        if "w" in dir:
            w = d["w"] - dx
            x = d["x"] + dx
        if "s" in dir:
            h = d["h"] + dy
        if "n" in dir:
            h = d["h"] - dy
            y = d["y"] + dy

        self._update_geometry(x, y, w, h)

    def _update_geometry(self, x, y, w, h):
        w = max(MIN_OVERLAY_WIDTH, min(w, MAX_OVERLAY_WIDTH))
        h = max(MIN_OVERLAY_HEIGHT, min(h, MAX_OVERLAY_HEIGHT))
        self.root.geometry(f"{int(w)}x{int(h)}+{int(x)}+{int(y)}")
        self.label.config(wraplength=int(w) - CAPTION_WRAPLENGTH_OFFSET)
        state["overlay_w"] = int(w)
        state["overlay_h"] = int(h)
        state["overlay_x"] = int(x)
        state["overlay_y"] = int(y)
        self._sync_sliders(int(w), int(h))

    def _sync_sliders(self, w, h):
        m = self.master
        if hasattr(m, "ow_slider") and m.ow_slider.winfo_exists():
            m.ow_slider.set(w)
        if hasattr(m, "ow_lbl") and m.ow_lbl.winfo_exists():
            m.ow_lbl.configure(text=str(w))
        if hasattr(m, "oh_slider") and m.oh_slider.winfo_exists():
            m.oh_slider.set(h)
        if hasattr(m, "oh_lbl") and m.oh_lbl.winfo_exists():
            m.oh_lbl.configure(text=str(h))

    def _on_close(self):
        if self.close_cb:
            self.close_cb()

    # ── Render loop ──────────────────────────────────────────
    def _tick(self):
        if not self.root.winfo_exists():
            return
        bg = state["bg_color"]
        fg = state["font_color"]
        fs = max(8, int(state["font_size"]))

        new_text = shared_state.engine_text["value"]
        if new_text != self._last_text:
            self.label.config(text=new_text)
            self._last_text = new_text

        self.label.config(
            font=(state["font_family"], fs, "bold"),
            fg=fg, bg=bg,
        )
        self.outer.config(bg=bg)

        for zone in self._resize_zones.values():
            if zone.winfo_exists():
                zone.config(bg=bg)
        if self.grip.winfo_exists():
            self.grip.config(bg=bg)
        if hasattr(self, "gui_wave") and self.gui_wave.winfo_exists():
            self.gui_wave.config(bg=bg)

        op = state["opacity"]
        if op != self._last_opacity:
            self.root.attributes("-alpha", op)
            self._last_opacity = op

        self.root.after(OVERLAY_TICK_DELAY_MS, self._tick)

    # ── Visualizer ──────────────────────────────────────────
    def toggle_visualizer(self):
        state["show_visualizer"] = not state["show_visualizer"]
        if state["show_visualizer"]:
            self._start_visualizer()
        else:
            self._stop_visualizer()

    def _start_visualizer(self):
        self._stop_visualizer()
        if self.gui_wave.winfo_exists():
            self.gui_wave.pack(side="bottom", fill="x")
        if self.root.winfo_exists():
            self._viz_loop()

    def _stop_visualizer(self):
        if self.visualizer_timer_id is not None:
            try:
                self.root.after_cancel(self.visualizer_timer_id)
            except Exception:
                pass
            self.visualizer_timer_id = None
        if hasattr(self, "gui_wave") and self.gui_wave.winfo_exists():
            self.gui_wave.delete("all")
            self.gui_wave.pack_forget()

    def _viz_loop(self):
        if not state.get("show_visualizer", True):
            return
        if not self.root.winfo_exists():
            return
        self._draw_gui_wave()
        self.visualizer_timer_id = self.root.after(80, self._viz_loop)

    def _draw_gui_wave(self):
        c  = self.gui_wave
        c.delete("all")
        cw = c.winfo_width()
        ch = c.winfo_height()
        if cw < 2:
            return

        bars  = shared_state.waveform_buf[-60:]
        n     = len(bars)
        if n == 0:
            return
        step  = cw / max(n, 1)
        mid   = ch // 2

        accent = "#00d1ff"
        border_col = "#2f3136"
        for i, amp in enumerate(bars):
            x   = int(i * step)
            bh  = max(1, int(amp * (mid - 3)))
            alpha = min(1.0, amp * 2)

            def blend(a_hex, b_hex, t):
                ar, ag, ab = int(a_hex[1:3],16), int(a_hex[3:5],16), int(a_hex[5:7],16)
                br, bg, bb = int(b_hex[1:3],16), int(b_hex[3:5],16), int(b_hex[5:7],16)
                r = int(ar + (br-ar)*t); g = int(ag + (bg-ag)*t); b = int(ab + (bb-ab)*t)
                return f"#{r:02x}{g:02x}{b:02x}"

            col = blend(border_col, accent, alpha)
            c.create_rectangle(
                x, mid - bh, x + max(1, int(step) - 1), mid + bh,
                fill=col, outline=""
            )

    def hide(self):
        if self.root.winfo_exists():
            self.root.withdraw()

    def show(self):
        if self.root.winfo_exists():
            self.root.deiconify()
            self.root.attributes("-topmost", True)
            self.root.attributes("-alpha", state["opacity"])
            self.root.lift()

    def destroy(self):
        self._stop_visualizer()
        if self.root.winfo_exists():
            state["overlay_x"] = self.root.winfo_x()
            state["overlay_y"] = self.root.winfo_y()
            self.root.destroy()
