FROM python:3.11-slim

WORKDIR /app

# Install the package first (better layer caching - source changes don't
# invalidate the dependency install).
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir -e .

COPY server ./server

# SQLite database lives here (mounted as a volume in docker-compose).
RUN mkdir -p /app/data

EXPOSE 8000

CMD ["uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", "8000"]
