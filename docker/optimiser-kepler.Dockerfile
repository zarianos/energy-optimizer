FROM python:3.10-slim

WORKDIR /app

# Install dependencies including math support
RUN pip install --no-cache-dir \
    prometheus-client==0.19.0 \
    kubernetes==26.1.0 \
    aiohttp==3.9.1

# Copy the Kepler-aware version
COPY optimiser/main_with_kepler.py /app/main_async.py

CMD ["python", "/app/main_async.py"]
