FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1 AI_GEL_WORKSPACE=/workspace/data/jobs
# Ubuntu 24.04 does not ship FreeCAD in its default archive. The maintained
# FreeCAD PPA supplies FreeCADCmd for headless FCStd/STEP jobs.
RUN apt-get update && apt-get install -y --no-install-recommends \
    software-properties-common ca-certificates gnupg \
    && add-apt-repository --yes ppa:freecad-maintainers/freecad-stable \
    && apt-get update && apt-get install -y --no-install-recommends \
    python3 python3-pip python3-venv openscad freecad gmsh calculix-ccx xvfb mesa-utils \
    && rm -rf /var/lib/apt/lists/*

# Keep application dependencies isolated from Ubuntu's Python packages.
# This avoids pip trying to replace distro-owned PyJWT and other libraries.
RUN python3 -m venv /opt/ai-gel-venv
ENV PATH="/opt/ai-gel-venv/bin:${PATH}"
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt pytest
COPY ai_gel ./ai_gel
COPY tests ./tests
COPY benchmarks ./benchmarks
COPY pyproject.toml .
RUN mkdir -p /workspace/data/jobs
EXPOSE 8000
CMD ["python3", "-m", "uvicorn", "ai_gel.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
