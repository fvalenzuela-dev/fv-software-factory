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

# Test runner, coverage and mutation tools (fixed versions): the coordinator measures the suite and the diff coverage
# with the first three, and the test-reviewer measures the mutation score of critical stages with mutmut.
RUN pip install --no-cache-dir "pytest==8.4.2" "pytest-cov==7.1.0" "diff-cover==10.0.0" "mutmut==2.5.1"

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
