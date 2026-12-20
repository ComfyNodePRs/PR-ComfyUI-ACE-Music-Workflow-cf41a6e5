"""ComfyUI ACE Music Studio: Rust-accelerated audio-to-score, MIDI-to-ABC, lyric alignment,
safe audio saving, and real-time streaming bridge to ACE Music.app (127.0.0.1:23765).
"""

from .nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS

WEB_DIRECTORY = "./web"
__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]
