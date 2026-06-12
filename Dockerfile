# Use official slim Python image
FROM python:3.11-slim

# Set working directory inside container
WORKDIR /app

# Copy requirements file first (for Docker layer caching)
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY pipeline.py .

# Default data and output paths (can be overridden via Docker volumes)
ENV DATA_DIR=/app/data
ENV OUTPUT_DIR=/app/output

# Command to run the pipeline
CMD ["python", "pipeline.py"]
