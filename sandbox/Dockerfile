# Sandbox image for the factory (Phase 0). Build context: sandbox/ only.
FROM python:3.15-slim

ENV DEBIAN_FRONTEND=noninteractive

# System packages: git, sqlite3, iptables and coreutils (timeout) for the
# factory, nodejs/npm to install Claude Code, and the GitHub CLI from the
# official GitHub apt repository. No sudo, so the factory user cannot escalate.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gnupg \
    && mkdir -p -m 755 /etc/apt/keyrings \
    && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/githubcli-archive-keyring.gpg \
    && chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends git sqlite3 gh iptables coreutils nodejs npm \
    && rm -rf /var/lib/apt/lists/*

# Claude Code CLI, pinned to the version validated in Phase 0.
RUN npm install -g @anthropic-ai/claude-code@2.1.337 \
    && npm cache clean --force

# Test runner and coverage tools (fixed versions): the coordinator measures the suite and the diff coverage with them.
# uv is only used to install mutmut below.
RUN pip install --no-cache-dir "pytest==8.4.2" "pytest-cov==7.1.0" "diff-cover==10.0.0" "uv==0.13.15"

# Mutation tool for the test-reviewer (T-11), in its own Python 3.13 environment: mutmut 2.5.1 depends on pony, which
# fails to import on Python 3.15. mutmut only coordinates; the test runner still uses the image Python. The folders are
# world-readable so the factory user can run it, and no cache is kept. Only a uv-managed Python is used, so a
# Python already present in the base image never replaces it and /opt/uv-python always exists.
RUN UV_NO_CACHE=1 UV_PYTHON_PREFERENCE=only-managed UV_TOOL_BIN_DIR=/usr/local/bin UV_TOOL_DIR=/opt/uv-tools UV_PYTHON_INSTALL_DIR=/opt/uv-python \
    uv tool install --python 3.13 "mutmut==2.5.1" \
    && chmod -R a+rX /opt/uv-tools /opt/uv-python

# Drop the setuid and setgid bits of every file so nothing can raise privileges.
RUN find / -xdev -perm /6000 -type f -exec chmod a-s {} +

# Unprivileged user (uid 1000) that owns the working folder.
RUN useradd -u 1000 -m -s /bin/bash factory \
    && mkdir -p /workspace \
    && chown factory:factory /workspace

WORKDIR /workspace
USER factory

# The container only waits: the launcher runs every command with docker exec.
CMD ["sleep", "infinity"]
