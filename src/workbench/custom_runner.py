"""Runs ONE custom tool in its own process: python custom_runner.py <tool.py>  (JSON args on stdin)."""
import importlib.util
import json
import sys
import traceback

MARK = "\x00WB_RESULT\x00"


def main() -> None:
    try:
        args = json.loads(sys.stdin.read() or "{}")
        spec = importlib.util.spec_from_file_location("custom_tool", sys.argv[1])
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        out = {"ok": True, "result": str(mod.run(**args))}
    except Exception:
        out = {"ok": False, "error": traceback.format_exc()[-1500:]}
    sys.stdout.write(MARK + json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
