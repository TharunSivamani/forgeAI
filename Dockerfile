FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

COPY pyproject.toml README.md ./
COPY app ./app
RUN pip install --no-cache-dir . && playwright install --with-deps chromium

# uid 1000 matches the usual first user, so a bind-mounted ./data stays writable.
RUN useradd --uid 1000 --create-home forge && mkdir -p /app/data && chown -R forge /app/data
USER forge

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c "import os, urllib.request as u; u.urlopen(u.Request('http://127.0.0.1:8000/health', headers={'X-API-Key': os.environ.get('API_KEY', '')}), timeout=4)"

# One worker only: chat streams and cancellation are held in memory.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
