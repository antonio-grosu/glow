# GLOW backend: Python + ffmpeg + fonts, identical on Linux, on the team's Macs (Apple chips) and on the server.
# python:3.12-slim is published for both amd64 (Intel/AMD servers) and arm64 (Apple chips).
FROM python:3.12-slim

# ffmpeg cuts and renders the video; Inter is the caption font (with Romanian diacritics), DejaVu is the fallback.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg fonts-inter fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOME=/tmp

WORKDIR /app

# Libraries first, so changing our code does not reinstall them.
COPY requirements.txt .
RUN pip install -r requirements.txt

# Our code. In development docker-compose mounts the repo over /app, so edits show up without a rebuild.
COPY glow/ glow/
COPY scripts/ scripts/
# Files the code reads at run time, e.g. data/common_passwords.txt: without it every sign-up fails.
COPY data/ data/
# The festival's style guide: GLOW's planner (glow/planner.py) puts it in Claude's prompt; without it the plans lose it.
COPY style/ style/

EXPOSE 8000
# The client's IP comes from X-Forwarded-For, from any forwarder: publish the port on 127.0.0.1 only, behind a reverse
# proxy that overwrites X-Forwarded-For (docker-compose.yml, README.md "Accounts").
CMD ["uvicorn", "glow.api:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
