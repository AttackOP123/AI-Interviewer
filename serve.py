"""Docker entry point: the harness sends one JSON request per line on standard input."""

import json
import sys
import traceback

from my_system import MyCopilot

METHODS = ("start", "suggest", "asked", "record", "notes", "report", "rank")


def main():
    copilot = MyCopilot()
    for raw in sys.stdin.buffer:
        if not raw.strip():
            continue
        try:
            request = json.loads(raw.decode("utf-8"))
            if request["method"] not in METHODS:
                raise ValueError("unknown method %r" % (request["method"],))
            result = getattr(copilot, request["method"])(**request["params"])
            reply = {"result": {} if result is None else result}
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            reply = {"error": {"message": "%s: %s" % (type(exc).__name__, exc)}}
        sys.stdout.buffer.write(json.dumps(reply).encode("ascii") + b"\n")
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
