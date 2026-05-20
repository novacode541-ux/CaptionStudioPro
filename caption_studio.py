"""
Caption Studio Pro v1.2 - Modular Edition
Entry Point Script
"""
import os
from ui.controller import Controller

if __name__ == "__main__":
    app = Controller()
    
    # App icon
    try:
        _icon_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), 
            "assets", 
            "app_icon.ico"
        )
        if os.path.exists(_icon_path):
            app.iconbitmap(_icon_path)
    except Exception:
        pass
        
    app.protocol("WM_DELETE_WINDOW", app.on_close)
    app.mainloop()
"""
Licensed under GNU GPL v3
Copyright (C) 2026 NovaCode
"""
