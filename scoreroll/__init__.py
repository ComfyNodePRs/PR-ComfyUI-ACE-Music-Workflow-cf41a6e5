"""ComfyUI-JanRT-ScoreRoll: see, hear and edit an ACE Music score (key, tempo, minor/major per section) before the
song is made, and Render with YuE2 (ACE's music codes played by YuE2's sound model). Small nodes by JanRT Studio. No downloads, no extra Python packages."""
from .nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS

WEB_DIRECTORY = "./web"
__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]
