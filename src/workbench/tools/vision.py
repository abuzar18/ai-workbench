from .base import register, Ctx


@register("describe_image", "Look at an image in the workspace and answer a question about it (OCR, layout, content).",
          {"path": {"type": "string"}, "question": {"type": "string"}}, ("path",))
def describe_image(ctx: Ctx, path: str, question: str = "Describe this image in detail. Transcribe any visible text exactly.") -> str:
    p = ctx.safe_path(path)
    return ctx.llm.vision(question, [p])
