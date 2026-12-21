"""ComfyUI ACE Music Studio: Rust-accelerated audio-to-score, MIDI-to-ABC, IAST/Indic lyric alignment,
native in-process live streaming, melody-fidelity comparator, safe audio saving, and bundled
enhanced Score Roll editor (MIT, derived from JanRT Studio v0.2.0).
"""

from .nodes import NODE_CLASS_MAPPINGS as _CORE_CLASSES
from .nodes import NODE_DISPLAY_NAME_MAPPINGS as _CORE_NAMES

NODE_CLASS_MAPPINGS = dict(_CORE_CLASSES)
NODE_DISPLAY_NAME_MAPPINGS = dict(_CORE_NAMES)

try:
    from .scoreroll.nodes import NODE_CLASS_MAPPINGS as _SR_CLASSES
    from .scoreroll.nodes import NODE_DISPLAY_NAME_MAPPINGS as _SR_NAMES

    NODE_CLASS_MAPPINGS.update(_SR_CLASSES)
    NODE_DISPLAY_NAME_MAPPINGS.update(_SR_NAMES)
except Exception as _exc:  # keep core nodes importable even in minimal non-ComfyUI test envs
    import logging

    logging.getLogger(__name__).debug("Bundled Score Roll skipped outside ComfyUI: %s", _exc)

WEB_DIRECTORY = "./web"
__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]
