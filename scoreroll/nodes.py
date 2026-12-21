"""Score Roll: see and hear an ACE Music score before the song is made, change its key, tempo and the
minor/major color of each section, and pass the edited score on to ACE Music Flash Generate Music."""
import asyncio
import json
import logging
import os

from aiohttp import web
from comfy_execution.graph_utils import ExecutionBlocker
import folder_paths
from server import PromptServer

from .abc_tools import apply_edits, edit_plan, score_info
from .yue2_render import JanRTRenderWithYuE2

LOG = "[JanRT ScoreRoll]"


def _edits(text):
    try:
        e = json.loads(text) if text and text.strip() else {}
        return e if isinstance(e, dict) else {}
    except (ValueError, TypeError):
        logging.warning("%s edits are not JSON, ignored: %.80s", LOG, text)
        return {}


class JanRTScoreRoll:
    """Shows the score as a piano roll with a piano preview. The buttons on the node write `edits`."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "abc": ("STRING", {"forceInput": True, "tooltip": "Connect the abc output of ACE Music Flash Generate ABC."}),
                "stop_at_this_node": ("BOOLEAN", {
                    "default": False, "label_on": "yes: preview only", "label_off": "no: make the song",
                    "tooltip": "Yes: Run stops here, so you can listen to the piano and edit without making the song. "
                               "No: the edited score goes on to Generate Music, and the song plays here when it is done."}),
                "edits": ("STRING", {"default": "{}", "multiline": False,
                                     "tooltip": "Written by the buttons on the node: key, tempo, and minor/major per section."}),
            },
            "optional": {
                "lyrics": ("STRING", {"forceInput": True, "tooltip": "Optional: the same lyrics, to show the words under the notes."}),
                "plan": ("STRING", {"forceInput": True, "tooltip": "Optional: the plan output of Generate ABC. Its tempo, key "
                                    "and length are changed to match your edits."}),
            },
        }

    RETURN_TYPES = ("STRING", "FLOAT", "STRING")
    RETURN_NAMES = ("abc", "seconds", "plan")
    OUTPUT_TOOLTIPS = ("The edited score. Connect it to the abc input of Generate Music.",
                       "Length of the edited score plus one second. Connect it to Generate Music's duration so a slower "
                       "tempo is not cut short.",
                       "The plan with the edited tempo, key and length. Connect it to Generate Music's plan: with the old plan, a "
                       "score slowed from 76 to 66 BPM came out at about 72.")
    FUNCTION = "run"
    OUTPUT_NODE = True
    CATEGORY = "JanRT/audio"
    DESCRIPTION = ("See and hear an ACE Music score as a piano roll, change its key, tempo and the minor/major color of "
                   "each section, then pass it to Generate Music. Plays a simple piano preview, and after a Run the finished song "
                   "in time with the roll (Sound: Piano / Song).")

    def run(self, abc, stop_at_this_node, edits, lyrics=None, plan=None):
        e = _edits(edits)
        new, info = apply_edits(abc or "", e)
        seconds = round((info.get("seconds") or 0) + 1.0, 2)
        ui = {"scoreroll": [{"abc": abc or "", "lyrics": lyrics or "", "info": info, "edits": edits or "{}"}]}
        if stop_at_this_node:
            return {"ui": ui, "result": (ExecutionBlocker(None),) * 3}
        new_plan = edit_plan(plan or "", score_info(abc) if abc and abc.strip() else {}, info, e, seconds)
        return {"ui": ui, "result": (new, seconds, new_plan)}


def _route_registered(routes, method, path):
    for r in routes:
        res = getattr(r, "resource", None)
        if getattr(r, "method", None) == method and getattr(res, "canonical", None) == path:
            return True
    return False


_SERVER = getattr(PromptServer, "instance", None)


async def _apply(request):
    """Live preview: the same edit code the node runs, so the roll plays what Generate Music will get."""
    try:
        body = await request.json()
        new, info = apply_edits(body.get("abc") or "", body.get("edits") or {})
        return web.json_response({"abc": new, "info": info})
    except Exception as e:  # report to the node, keep the server running
        logging.exception("%s preview edit failed", LOG)
        return web.json_response({"error": str(e)}, status=400)


async def _align(request):
    """Line a saved song up with its score: {audio: {filename, subfolder, type}, notes: [[s, d, midi, w], ...]}
    -> {start, speed, ok, ...}: song_time = start + speed * score_time."""
    try:
        body = await request.json()
        ref = body.get("audio") or {}
        base = folder_paths.get_directory_by_type(ref.get("type") or "output")
        if base is None:
            raise ValueError("unknown folder type")
        path = os.path.abspath(os.path.join(base, ref.get("subfolder") or "", ref.get("filename") or ""))
        if os.path.commonpath([path, os.path.abspath(base)]) != os.path.abspath(base) or not os.path.isfile(path):
            raise ValueError("song file not found")
        notes = [[float(a), float(b), int(c), float(d)] for a, b, c, d in body.get("notes") or []]
        from . import align as AL

        def work():
            return AL.align(AL.load_mono(path), notes)
        res = await asyncio.get_running_loop().run_in_executor(None, work)
        return web.json_response(res)
    except Exception as e:
        logging.exception("%s align failed", LOG)
        return web.json_response({"error": str(e)}, status=400)


if _SERVER is not None:
    if not _route_registered(_SERVER.routes, "POST", "/janrt/scoreroll/apply"):
        _SERVER.routes.post("/janrt/scoreroll/apply")(_apply)
    if not _route_registered(_SERVER.routes, "POST", "/janrt/scoreroll/align"):
        _SERVER.routes.post("/janrt/scoreroll/align")(_align)


NODE_CLASS_MAPPINGS = {"JanRTScoreRoll": JanRTScoreRoll, "JanRTRenderWithYuE2": JanRTRenderWithYuE2}
NODE_DISPLAY_NAME_MAPPINGS = {"JanRTScoreRoll": "Score Roll (ACE Music)", "JanRTRenderWithYuE2": "Render with YuE2 (ACE Music codes)"}
