# The public page, with no key and no live model. Build and run: docker compose up --build
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    AGENTHELM_MOCK_MODE=true \
    AGENTHELM_PAGE_ONLY=true \
    PORT=8000

WORKDIR /srv

# Installed first, so changing the code does not reinstall the packages.
COPY requirements.lock .
RUN pip install --no-cache-dir --no-deps -r requirements.lock && pip check

COPY . .
RUN python -m compileall -q . && useradd --no-log-init --uid 10001 --no-create-home helm

USER 10001
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD ["python", "-c", \
    "import os, urllib.request as r; r.urlopen(f\"http://127.0.0.1:{os.environ['PORT']}/health\", timeout=4)"]

# One process, because the visitor limits are counted in memory. Hosts may choose PORT.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"$PORT\" --no-access-log"]
