FROM python:3.10-slim

WORKDIR /app

# Install only required dependencies
RUN pip install --no-cache-dir \
    prometheus-client==0.19.0 \
    kubernetes==26.1.0

# Copy the dynamic version
COPY optimiser/main_dynamic.py /app/main_async.py

CMD ["python", "/app/main_async.py"]
