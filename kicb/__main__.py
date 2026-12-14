import sys

from .brief import main as brief_main
from .export import main as export_main
from .mini import main as mini_main
from .validate import main as validate_main

COMMANDS = {"validate": validate_main, "export": export_main, "brief": brief_main, "mini": mini_main}

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "validate"
    if cmd.startswith("KIC-"):  # `python -m kicb KIC-BIZ-030 ...`: validate, report only these documents
        sys.exit(validate_main(sys.argv[1:]))
    if cmd not in COMMANDS:
        sys.exit(f"usage: python -m kicb [{'|'.join(COMMANDS)}] [KIC-ID ...]")
    sys.exit(COMMANDS[cmd]())
