# AI Interviewer submission: rule-based, standard library only, no model.
# Build from the root of the repository:   docker build -t submission .
#
# Pinning: the base image is pinned by full tag and digest (same image as the
# starter kit's example). There are no Python packages and no model to pin.
# git is installed from the Debian release of the pinned base image.
FROM python:3.11.18-slim-trixie@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY aiint /app/aiint
COPY my_system.py serve.py /app/

# The harness talks JSON lines over standard input and output. No network at run time.
ENTRYPOINT ["python", "/app/serve.py"]
