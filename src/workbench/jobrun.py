"""Entry point of the detached background runner: python -m workbench.jobrun <job_id>"""
import sys
from .config import load_config
from .jobs import run_job

if __name__ == "__main__":
    from . import runtime
    runtime.hide_console_windows()          # no black console windows from helpers
    run_job(load_config(), sys.argv[1])
