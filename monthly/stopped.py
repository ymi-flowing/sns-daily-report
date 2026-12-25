"""Say why a run stopped when no step could: python -m monthly.stopped

A step that runs out of time, is cancelled, or fails before monthly.run starts leaves no error.json.
This writes a fixed one, naming the step from how each step of the workflow ended (OUTCOME_SIGNIN and
so on). Standard library only, so that it still works when installing the packages failed.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

# the command -> the name of its step in the workflow; the app shows these names as progress
NAMES = {"signin": "Sign in", "batch": "Run reports in ResMan", "download": "Download",
         "check": "Check files", "build": "Build report"}
MESSAGE = "The run stopped before it finished"


def write_error(work: Path, step: str, message: str, asked: str | None = None, got: str | None = None) -> None:
    path = work / "failure" / "error.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"step": step, "message": message, "asked": asked, "got": got},
                               ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    work = Path(os.environ["MONTHLY_WORK"])
    if (work / "failure" / "error.json").is_file():  # the step said what went wrong itself
        return
    # the first step that did not succeed; all five succeeded if keeping the draft is what failed
    step = next((name for command, name in NAMES.items()
                 if os.environ.get(f"OUTCOME_{command.upper()}") != "success"), NAMES["build"])
    write_error(work, step, MESSAGE)
    print(MESSAGE)


if __name__ == "__main__":
    main()
