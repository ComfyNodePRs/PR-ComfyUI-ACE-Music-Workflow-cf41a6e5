"""ComfyUI ACE Music Studio: Rust-accelerated audio-to-score, MIDI-to-ABC, and lyric-to-melody nodes.

Designed to sit upstream of JanRT Score Roll / Songwriter and ComfyUI's native ACE Music V1 Flash nodes.
"""

from .nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
