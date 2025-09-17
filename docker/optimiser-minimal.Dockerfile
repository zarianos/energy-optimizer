FROM python:3.10-slim

WORKDIR /app

# Install only the bare minimum
RUN pip install --no-cache-dir prometheus-client==0.19.0

# Copy just the main file
COPY optimiser/main_async.py /app/

# Run directly
CMD ["python", "/app/main_async.py"]
