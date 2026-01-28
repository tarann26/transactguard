FROM python:3.12-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

# Copy project files
COPY pyproject.toml .
COPY transactguard/ transactguard/
COPY schema/ schema/

# Install Python dependencies
RUN pip install --no-cache-dir -e .

# Create data directories
RUN mkdir -p data/inbox data/sftp-drop

# Initialize database
RUN python -c "from transactguard.db import init_db; init_db()"

# Default command: run the watcher
CMD ["tg-watch", "--once", "--drop-dir", "./data/inbox"]
