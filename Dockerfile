# Discord Message Archive — container image.
#
# The bot is a single long-running process (``python -m aggregator``). All
# configuration comes from environment variables (see src/aggregator/config.py);
# runtime state (SQLite DB + downloaded attachments) lives under /app/data,
# which should be mounted as a volume so it survives container restarts.
FROM python:3.12-slim

# Keep Python output unbuffered so logs stream immediately, and skip .pyc files.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Install dependencies first so this layer is cached across code changes.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Install the package itself.
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .

# Runtime data directory (DB + attachments). Mount a volume over this path.
RUN mkdir -p /app/data
VOLUME ["/app/data"]

# Run as a non-root user for safety.
RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser

CMD ["python", "-m", "aggregator"]