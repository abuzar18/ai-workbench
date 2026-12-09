"""Same as `wb doctor`."""
from workbench.assistant import Assistant
from workbench.cli import doctor
from workbench.config import load_config

cfg = load_config()
raise SystemExit(doctor(cfg, Assistant(cfg)))
