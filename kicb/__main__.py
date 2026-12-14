import sys

from .export import main as export_main
from .validate import main as validate_main

COMMANDS = {"validate": validate_main, "export": export_main}

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "validate"
    if cmd not in COMMANDS:
        sys.exit(f"usage: python -m kicb [{'|'.join(COMMANDS)}]")
    sys.exit(COMMANDS[cmd]())
