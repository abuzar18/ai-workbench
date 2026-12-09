from .base import register, Ctx
from .. import humanize


@register("lint_text", "Check text for robotic/AI-sounding patterns (clichés, dashes, stock openers).",
          {"text": {"type": "string"}}, ("text",))
def lint_text(ctx: Ctx, text: str) -> str:
    issues = humanize.lint(text)
    return "clean" if not issues else "\n".join(f"{i.kind}: {i.detail}" for i in issues)


@register("humanize_text", "Rewrite text to fix robotic patterns while keeping every fact and number unchanged.",
          {"text": {"type": "string"}}, ("text",))
def humanize_text(ctx: Ctx, text: str) -> str:
    out, left = humanize.polish(ctx.llm, ctx.cfg, text)
    tail = "" if not left else "\n[remaining issues: " + "; ".join(f"{i.kind}:{i.detail}" for i in left) + "]"
    return out + tail
