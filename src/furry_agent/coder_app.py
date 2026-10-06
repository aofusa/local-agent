"""Entry point for langgraph.json ``http.app``: LangGraph loads this file by path (not as a package module), so the
routes live in the package: furry_agent.coder_gate, furry_agent.coder_audio (which builds on the gate), and
furry_agent.presence (the presence turn for vrc-pilot), which are all registered on the same app."""

from starlette.routing import Route

from furry_agent.coder_audio import audio_text_endpoint
from furry_agent.coder_gate import app
from furry_agent.presence import routes as presence_routes

app.router.routes.extend(presence_routes)

if not any(getattr(route, "path", "") == "/coder/audio" for route in app.routes):
    app.router.routes.append(Route("/coder/audio", audio_text_endpoint, methods=["POST"]))

__all__ = ["app"]
