FROM python:3.10-slim

WORKDIR /app

# Install all dependencies
RUN pip install --no-cache-dir \
    prometheus-client==0.19.0 \
    kubernetes==26.1.0 \
    aiohttp==3.9.1 \
    numpy==1.24.3

# Copy the full version
COPY optimiser/main_full.py /app/main_async.py

CMD ["python", "/app/main_async.py"]
