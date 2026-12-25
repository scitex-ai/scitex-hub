# syntax=docker/dockerfile:1.4
# ============================================
# SciTeX Hub - Development Image
# ============================================
# Optimized for cache efficiency and fast rebuilds

# Storage's non-apt duplicate engine. Official upstream musl artifact, pinned
# by version and SHA; do not feed fclones to the apt dependency federation.
FROM alpine:3.22 AS storage-tools-builder
RUN apk add --no-cache ca-certificates curl \
    && test "$(uname -m)" = x86_64 \
    && curl --fail --location --retry 3 \
      https://github.com/pkolaczk/fclones/releases/download/v0.35.0/fclones-0.35.0-linux-musl-x86_64.tar.gz \
      -o /tmp/fclones.tar.gz \
    && echo "9eae0466e5b78871cf25822e503ee9efbfa28dc36cc167060c4a4920306389ac  /tmp/fclones.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/fclones.tar.gz -C /tmp \
    && mkdir /out \
    && cp /tmp/target/x86_64-unknown-linux-musl/release/fclones /out/fclones \
    && chmod 755 /out/fclones \
    && /out/fclones --version

FROM python:3.11-slim
COPY --from=storage-tools-builder /out/fclones /usr/local/bin/fclones

LABEL maintainer="ywatanabe@scitex.ai"
LABEL description="SciTeX Hub - Development Environment"

# ============================================
# Environment Variables
# ============================================
# Set first - rarely changes

# onnxruntime's official Linux wheels report usage to Microsoft unless this is
# set before they load (measured 2026-12-23: 3 connections, 0 with it).
ENV ORT_DISABLE_TELEMETRY=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=0 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_SYSTEM_PYTHON=1

WORKDIR /app

# ============================================
# System Dependencies
# ============================================
# Ordered by update frequency (least to most)
# Large, stable packages first for maximum cache reuse

# Writer's compile toolchain comes from the APT list prod installs too
# (deployment/docker/writer-compile-tools.apt): one list, no dev/prod drift.
COPY --chmod=644 deployment/docker/writer-compile-tools.apt /opt/scitex-image-contract/writer-compile-tools.apt
RUN apt-get update && apt-get install -y --no-install-recommends \
    # Core build tools (rarely change)
    build-essential \
    git \
    wget \
    curl \
    unzip \
    netcat-openbsd \
    openssh-client \
    jq \
    cron \
    # Useful CLI tools for development
    tree \
    htop \
    vim \
    nano \
    # Fast file finder (Storage page scan needs fd or fdfind on PATH)
    fd-find \
    rsync \
    # Database (rarely change)
    libpq-dev \
    # LaTeX suite (large, rarely change - install early for caching).
    # Writer's shared toolchain is the writer-compile-tools.apt list below; these
    # are dev-only extras on top of it.
    texlive-luatex \
    texlive-lang-european \
    texlive-lang-english \
    chktex \
    # Document conversion (markdown to PDF)
    pandoc \
    perl \
    # Image processing
    imagemagick \
    # Browser automation dependencies
    chromium \
    chromium-driver \
    fonts-liberation \
    # Microsoft core fonts (Arial, Times New Roman, etc.) for scientific figures
    fontconfig \
    # Playwright runtime dependencies
    libglib2.0-0t64 \
    libnspr4 \
    libnss3 \
    libdbus-1-3 \
    libatk1.0-0t64 \
    libatk-bridge2.0-0t64 \
    libcups2t64 \
    libxcb1 \
    libxkbcommon0 \
    libatspi2.0-0t64 \
    libx11-6 \
    libxcomposite1 \
    libxdamage1 \
    libxext6 \
    libxfixes3 \
    libxrandr2 \
    libgbm1 \
    libcairo2 \
    libpango-1.0-0 \
    libasound2t64 \
    python3-bibtexparser \
    # Munge for SLURM authentication
    munge \
    # Writer's compile toolchain, shared with Dockerfile.prod.
    $(sed -e 's/#.*//' /opt/scitex-image-contract/writer-compile-tools.apt) \
    && rm -rf /var/lib/apt/lists/*

# Install Microsoft core fonts (Arial, Times New Roman, Courier New, etc.)
# Required for high-quality scientific figures
# ttf-mscorefonts-installer requires contrib repository in Debian
RUN sed -i 's/main/main contrib/g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && echo -e "ttf-mscorefonts-installer msttcorefonts/accepted-mscorefonts-eula select true" | debconf-set-selections \
    && apt-get install -y --no-install-recommends ttf-mscorefonts-installer \
    && fc-cache -fv \
    && rm -rf /var/lib/apt/lists/*

# ============================================
# SLURM Client (build from source to match host version)
# ============================================
# MUST match host SLURM version exactly for munge auth to work
# Controller (compute-01) version: 23.11.4 - check with: sinfo --version
# A client newer than the controller is unsupported.
ARG SLURM_VERSION=23.11.4
RUN apt-get update && apt-get install -y --no-install-recommends \
    libmunge-dev \
    libhwloc-dev \
    libhttp-parser-dev \
    libjson-c-dev \
    liblz4-dev \
    libyaml-dev \
    && rm -rf /var/lib/apt/lists/* \
    && curl -L -o /tmp/slurm-${SLURM_VERSION}.tar.bz2 \
        "https://download.schedmd.com/slurm/slurm-${SLURM_VERSION}.tar.bz2" \
    && cd /tmp && tar xjf slurm-${SLURM_VERSION}.tar.bz2 \
    && cd slurm-${SLURM_VERSION} \
    && ./configure --prefix=/usr --sysconfdir=/etc/slurm \
    && make -j$(nproc) \
    && make install \
    && cd / && rm -rf /tmp/slurm-* \
    && useradd -r -s /bin/false slurm

# ============================================
# Tool Installation
# ============================================
# Install external tools - cached unless versions change

# Install uv (fast package manager) — pinned version for reproducibility
ENV UV_VERSION=0.9.28
RUN curl -LsSf "https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/uv-x86_64-unknown-linux-musl.tar.gz" \
        -o /tmp/uv.tar.gz \
    && tar -xzf /tmp/uv.tar.gz -C /tmp \
    && mv /tmp/uv-x86_64-unknown-linux-musl/uv /usr/local/bin/uv \
    && mv /tmp/uv-x86_64-unknown-linux-musl/uvx /usr/local/bin/uvx \
    && chmod 755 /usr/local/bin/uv /usr/local/bin/uvx \
    && rm -rf /tmp/uv.tar.gz /tmp/uv-x86_64-unknown-linux-musl \
    && uv --version

# Install yq (YAML parser for scitex.writer)
RUN YQ_VERSION=v4.44.3 && \
    YQ_BINARY=yq_linux_amd64 && \
    wget https://github.com/mikefarah/yq/releases/download/${YQ_VERSION}/${YQ_BINARY} -O /usr/local/bin/yq && \
    chmod +x /usr/local/bin/yq

# Install inotify-tools (lightweight file watcher for template hot reload)
RUN apt-get update && apt-get install -y --no-install-recommends inotify-tools && rm -rf /var/lib/apt/lists/*

# Install setpriv (util-linux) + libcap2-bin (setcap) for per-user UID isolation.
# setcap grants cap_setuid/cap_setgid to the setpriv binary so non-root users
# (prod: scitex, UID 1000) can drop to app UIDs (100000+) without sudo.
# In dev the container runs as root so setpriv works without capabilities.
RUN apt-get update && apt-get install -y --no-install-recommends \
        util-linux \
        libcap2-bin \
    && setcap 'cap_setuid,cap_setgid+eip' /usr/bin/setpriv \
    && rm -rf /var/lib/apt/lists/*

# ============================================
# Whisper.cpp (Speech-to-Text)
# ============================================
# Baked into the image for consistency across dev / staging / production.
# cmake + ffmpeg are the only build-time additions; no runtime host dependency.
# The multilingual base model supports Japanese dictation in the dev Hub.
ENV WHISPER_CLI=/opt/whisper/bin/whisper-cli \
    WHISPER_MODEL=/opt/whisper/models/ggml-base.bin
RUN apt-get update && apt-get install -y --no-install-recommends cmake ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && git clone --depth 1 https://github.com/ggerganov/whisper.cpp.git /tmp/whisper.cpp \
    && cmake -S /tmp/whisper.cpp -B /tmp/whisper-build \
        -DCMAKE_BUILD_TYPE=Release \
        -DWHISPER_BUILD_SERVER=OFF \
        -DWHISPER_BUILD_EXAMPLES=ON \
        -DBUILD_SHARED_LIBS=OFF \
    && cmake --build /tmp/whisper-build --target whisper-cli -j$(nproc) \
    && mkdir -p /opt/whisper/bin /opt/whisper/models \
    && cp /tmp/whisper-build/bin/whisper-cli /opt/whisper/bin/whisper-cli \
    && wget -q -O /opt/whisper/models/ggml-tiny.en.bin \
        "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-tiny.en.bin" \
    && wget -q -O /opt/whisper/models/ggml-base.en.bin \
        "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin" \
    && wget -q -O /opt/whisper/models/ggml-base.bin \
        "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin" \
    && printf '%s  %s\n' 60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe /opt/whisper/models/ggml-base.bin \
        | sha256sum -c - \
    && rm -rf /tmp/whisper.cpp /tmp/whisper-build

# ============================================
# Apptainer/Singularity Installation
# ============================================
# Required for secure user terminal sessions (PTY runs inside container)
# Same architecture as production HPC environment
# Install from GitHub releases (works on Debian slim)
RUN APPTAINER_VERSION=1.3.4 && \
    apt-get update && apt-get install -y --no-install-recommends \
        uidmap \
        squashfs-tools \
        fuse2fs \
        fuse-overlayfs \
        libfuse3-dev \
        libseccomp2 \
        fakeroot \
        equivs \
    && rm -rf /var/lib/apt/lists/* \
    && curl -L -o /tmp/apptainer.deb \
        "https://github.com/apptainer/apptainer/releases/download/v${APPTAINER_VERSION}/apptainer_${APPTAINER_VERSION}_amd64.deb" \
    && echo -e "Creating libfuse3-3 compatibility package..." \
    && printf "Section: misc\nPriority: optional\nStandards-Version: 3.9.2\nPackage: libfuse3-3\nVersion: 3.17.2\nProvides: libfuse3-3\nDepends: libfuse3-4\nDescription: Compatibility package for libfuse3-3\n This is a transitional package for Debian Trixie.\n" > /tmp/libfuse3-3-compat \
    && equivs-build /tmp/libfuse3-3-compat \
    && dpkg -i libfuse3-3_3.17.2_all.deb \
    && rm libfuse3-3_3.17.2_all.deb /tmp/libfuse3-3-compat \
    && dpkg -i /tmp/apptainer.deb \
    && rm /tmp/apptainer.deb \
    && apptainer --version

# Install Node.js, Mermaid CLI, and TypeScript tools
RUN curl -fsSL https://deb.nodesource.com/setup_20.x | bash - && \
    apt-get install -y nodejs && \
    npm install -g npm@11 && \
    npm install -g @mermaid-js/mermaid-cli typescript && \
    rm -rf /var/lib/apt/lists/*

# Configure ImageMagick (remove PDF security restrictions)
RUN if [ -f /etc/ImageMagick-6/policy.xml ]; then \
        sed -i 's/<policy domain="coder" rights="none" pattern="PDF" \/>/<policy domain="coder" rights="read|write" pattern="PDF" \/>/g' /etc/ImageMagick-6/policy.xml; \
    elif [ -f /etc/ImageMagick-7/policy.xml ]; then \
        sed -i 's/<policy domain="coder" rights="none" pattern="PDF" \/>/<policy domain="coder" rights="read|write" pattern="PDF" \/>/g' /etc/ImageMagick-7/policy.xml; \
    else \
        echo -e "⚠️  ImageMagick policy.xml not found, skipping PDF policy update"; \
    fi

# ============================================
# Python Dependencies
# ============================================
# Copy pyproject.toml and src/ for dependency installation (cached layer)

# Copy project definition and minimal source for package install
COPY pyproject.toml ./
COPY src/ ./src/

# Install SciTeX Hub Python dependencies with cache mount. The explicit input
# refreshes only this lightweight resolution layer, never system dependencies.
# scitex is NOT installed here for dev — entrypoint.sh installs it in editable+upgrade
# mode from the mounted /scitex-python volume at container startup (-eU).
# This avoids sktime==0.8.1 build failures from PyPI while keeping deps fresh.
ARG SCITEX_HUB_DEPENDENCY_RESOLUTION=dev
RUN --mount=type=cache,target=/root/.cache/uv \
    echo "dependency resolution: ${SCITEX_HUB_DEPENDENCY_RESOLUTION}" && \
    uv pip install --system ".[all]"
ENV SCITEX_HUB_DEPENDENCY_RESOLUTION=${SCITEX_HUB_DEPENDENCY_RESOLUTION}
LABEL org.scitex-hub.dependency-resolution=${SCITEX_HUB_DEPENDENCY_RESOLUTION}

# Resolve leaf system dependencies against the packages installed in this image.
ARG SCITEX_HUB_SYSTEM_DEPS_MODE=check
COPY --chmod=644 deployment/docker/leaf-system-deps.apt scripts/deploy/install_image_system_deps.sh /opt/scitex-image-contract/
RUN /bin/sh /opt/scitex-image-contract/install_image_system_deps.sh \
    "$SCITEX_HUB_SYSTEM_DEPS_MODE" /opt/scitex-image-contract/leaf-system-deps.apt \
    && rm -rf /var/lib/apt/lists/*

# Install Playwright browsers (must persist in image for runtime use)
# Note: We already have chromium and dependencies installed above,
# so we skip install-deps which tries to install Ubuntu packages on Debian
RUN python -m playwright install chromium

# Workspace file: dependencies need runtime source mounts. Install their full
# graph through install_dev_frontend.sh after those mounts are available;
# image construction supplies Node/npm but must not resolve absent siblings.

# ============================================
# Application Code
# ============================================
# Copy application last - changes most frequently

# Copy application code
COPY . .

# The git of the web and worker processes: settings and hooks of a user's
# project never start a program (deployment/docker/common/git/git).
COPY deployment/docker/common/git /opt/scitex-git
RUN sh /opt/scitex-git/install.sh && [ "$(command -v git)" = /usr/local/bin/git ] && git --version
# A folder that only looks like a repository is not one; ours are always named.
RUN git config --system safe.bareRepository explicit && [ "$(git config --system safe.bareRepository)" = explicit ]

# Copy dev-specific entrypoint and helper scripts
COPY deployment/docker/docker_dev/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh && \
    chmod +x /app/deployment/docker/docker_dev/watch_templates.sh 2>/dev/null || true

# Create directories
RUN mkdir -p staticfiles media logs run .cache/containers

# ============================================
# Verification
# ============================================
# Smoke test (fail the build early if critical tools are broken)

RUN pdflatex --version && \
    xelatex --version && \
    bibtex --version && \
    latexmk --version && \
    # scitex-writer's REQUIRED compile tools (check_dependancy_commands.sh),
    # the same checks as Dockerfile.prod's smoke test. Dev lacked xlsx2csv
    # and csv2latex, so every compile of a manuscript with table sources
    # stopped at "Missing required tools" (2026-12-13).
    # tests/config/test_image_writer_tools.py keeps both lists in step.
    texcount --version && \
    latexdiff --version && \
    parallel --version && \
    command -v xlsx2csv && \
    command -v csv2latex && \
    convert --version && \
    mmdc --version && \
    yq --version && \
    which srun && \
    echo -e "✅ All scitex.writer dependencies verified (SLURM client installed, config at runtime)"

# Japanese manuscripts (operator decision, 2026-12-17): compile a tiny Japanese
# document with each engine Writer offers, or fail the build. The packages are
# in writer-compile-tools.apt; this block is identical in Dockerfile.prod.
RUN ja="$(mktemp -d)" && cd "$ja" && \
    printf '%s\n' '\documentclass{article}' '\usepackage{CJKutf8}' \
        '\begin{document}' '\begin{CJK}{UTF8}{min}日本語のテスト\end{CJK}' \
        '\end{document}' > ja-pdflatex.tex && \
    { pdflatex -interaction=nonstopmode -halt-on-error ja-pdflatex.tex > /dev/null \
        || { tail -40 ja-pdflatex.log; exit 1; }; } && \
    printf '%s\n' '\documentclass{article}' '\usepackage{xeCJK}' \
        '\setCJKmainfont{IPAexMincho}' '\begin{document}' '日本語のテスト' \
        '\end{document}' > ja-xelatex.tex && \
    { xelatex -interaction=nonstopmode -halt-on-error ja-xelatex.tex > /dev/null \
        || { tail -40 ja-xelatex.log; exit 1; }; } && \
    printf '%s\n' '\documentclass{article}' '\usepackage{fontspec}' \
        '\setmainfont{Noto Serif CJK JP}' '\setsansfont{Noto Sans CJK JP}' \
        '\XeTeXlinebreaklocale "ja"' '\begin{document}' \
        '日本語のテスト。{\bfseries 太字}と{\sffamily\bfseries 見出し}。' \
        '\end{document}' > ja-noto.tex && \
    { xelatex -interaction=nonstopmode -halt-on-error ja-noto.tex > /dev/null \
        || { tail -40 ja-noto.log; exit 1; }; } && \
    test -s ja-pdflatex.pdf && test -s ja-xelatex.pdf && test -s ja-noto.pdf && \
    cd / && rm -rf "$ja" && \
    echo "✅ Japanese TeX verified (pdflatex + CJKutf8, xelatex + xeCJK, xelatex + Noto CJK JP)"

# ============================================
# Runtime Configuration
# ============================================

HEALTHCHECK --interval=10s --timeout=3s --start-period=60s --retries=3 \
    CMD curl -f http://localhost:8000/ || exit 1

EXPOSE 8000

ENTRYPOINT ["/entrypoint.sh"]
# Use Daphne (ASGI server) for WebSocket support (PTY terminal, collaborative editing, etc.)
CMD ["daphne", "-b", "0.0.0.0", "-p", "8000", "config.asgi:application"]

# EOF
