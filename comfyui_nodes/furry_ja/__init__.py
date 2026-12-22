"""ComfyUI custom nodes for the furry_ja workflow (installed into ComfyUI/custom_nodes as a junction)."""

try:
    from .nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS
except ImportError:  # imported outside ComfyUI (unit tests)
    NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS = {}, {}

try:
    from aiohttp import web
    from server import PromptServer

    from .restart import register

    register(PromptServer.instance, web)
except (ImportError, AttributeError):  # imported outside ComfyUI (unit tests)
    pass

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
