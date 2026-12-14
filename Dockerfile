# Dockerfile — Reproducible analysis environment for the paper
# "Do AI-Generated Tests Verify Anything?" (Gustavo Pinto).
#
# Build (from this directory):
#   docker build -t ai-tests-verify .
# Run (repositories mounted read-only at /workspace/P1 ... /workspace/P8):
#   docker run --rm -v "$HOME/workspace:/workspace:ro" -v "$PWD:/artifact" \
#              ai-tests-verify bash scripts/reproduce_all.sh
#
# The image contains only the toolchain (Python + requirements, git, cloc, Go).
# The repositories and this artifact are mounted at runtime, so nothing is
# baked in and the analysis always runs against the mounted checkouts.

FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
        git \
        cloc \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Go toolchain for the Go parsers (optional: the Go steps are skipped if absent).
RUN apt-get update && apt-get install -y --no-install-recommends golang-go \
    && rm -rf /var/lib/apt/lists/* \
    || echo "Go install skipped (optional)"

# Python dependencies: matplotlib (figures) and tree-sitter (Kotlin parsers),
# installed both system-wide and in /opt/venv-ts (the interpreter that
# reproduce_all.sh expects at scripts/.venv-ts; linked by the entrypoint).
COPY requirements.txt /tmp/requirements.txt
RUN python -m venv /opt/venv-ts \
    && /opt/venv-ts/bin/pip install --no-cache-dir -r /tmp/requirements.txt \
    && pip install --no-cache-dir -r /tmp/requirements.txt

ENV WORKSPACE=/workspace
WORKDIR /artifact

# reproduce_all.sh looks for scripts/.venv-ts/bin/python; link it at start-up
# because /artifact is a runtime mount.
ENTRYPOINT ["/bin/sh", "-c", "[ -e scripts/.venv-ts ] || ln -s /opt/venv-ts scripts/.venv-ts 2>/dev/null; exec \"$@\"", "--"]
CMD ["/bin/bash"]
