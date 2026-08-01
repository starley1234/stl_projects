FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1 AI_GEL_WORKSPACE=/workspace/data/jobs
# Ubuntu 24.04 does not ship FreeCAD in its default archive. The maintained
# FreeCAD PPA supplies FreeCADCmd for headless FCStd/STEP jobs.
RUN apt-get update && apt-get install -y --no-install-recommends \
    software-properties-common ca-certificates gnupg \
    && add-apt-repository --yes ppa:freecad-maintainers/freecad-stable \
    && apt-get update && apt-get install -y --no-install-recommends \
    python3 python3-pip python3-venv openscad freecad gmsh calculix-ccx xvfb mesa-utils fonts-dejavu-core \
    openfoam \
    && rm -rf /var/lib/apt/lists/*
# `openfoam` (icoFoam/simpleFoam) enables the self-verified OpenFOAM channel
# cases in /v1/sim/flow (Ubuntu 24.04 deb packaging). Drop it to slim the image;
# the internal analytic solvers and EM FDM keep working without it.

# Keep application dependencies isolated from Ubuntu's Python packages.
# This avoids pip trying to replace distro-owned PyJWT and other libraries.
RUN python3 -m venv /opt/ai-gel-venv
ENV PATH="/opt/ai-gel-venv/bin:${PATH}"
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt pytest
COPY ai_gel ./ai_gel
COPY db ./db
COPY config ./config
COPY tests ./tests
COPY benchmarks ./benchmarks
COPY pyproject.toml .
RUN mkdir -p /workspace/data/jobs
# Build provenance: docker build --build-arg GIT_SHA=$(git rev-parse --short HEAD) .
ARG GIT_SHA=dev
ENV AI_GEL_GIT_SHA=${GIT_SHA}
LABEL org.opencontainers.image.title="AI-GEL" \
      org.opencontainers.image.description="Autonomous generative engineering lab (CAD/CAE/CFD/EM/RAG/agent)" \
      org.opencontainers.image.revision=${GIT_SHA}
# The server reads APP_HOST / APP_PORT from the unified .env (default 8000).
EXPOSE 8000
CMD ["python3", "-m", "ai_gel.server"]
