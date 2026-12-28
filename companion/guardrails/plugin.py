"""An ADK *plugin*: code that runs around every agent run, whatever the model decides.

Rules that must always hold live in code, not only in the prompt. Two hooks:
  * before_run:  a crisis message (or an injection attempt) ends the run before the model is ever called.
  * before_tool: arguments the model chose are validated before a tool touches any data.
`adk web` and `adk eval` bypass our web layer, so the plugin keeps these rules in force there too.
"""
from google.adk.plugins.base_plugin import BasePlugin
from google.genai import types

from ..domain.crisis import CRISIS_MESSAGE
from .input import DEFLECTION, screen_input
from .tool_guard import check_tool_call


class GuardrailPlugin(BasePlugin):
    def __init__(self):
        super().__init__(name="guardrails")

    async def before_run_callback(self, *, invocation_context):
        content = invocation_context.user_content
        text = " ".join(p.text for p in (content.parts or []) if p.text) if content else ""
        verdict = screen_input(text)
        reply = {"crisis": CRISIS_MESSAGE, "deflect": DEFLECTION}.get(verdict.action)
        if reply:
            return types.Content(role="model", parts=[types.Part(text=reply)])
        return None

    async def before_tool_callback(self, *, tool, tool_args, tool_context):
        problem = check_tool_call(tool.name, tool_args or {})
        if problem:
            return {"status": "blocked", "message": f"Not allowed: {problem}."}
        return None
