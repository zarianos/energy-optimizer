FROM python:3.10-slim

WORKDIR /app

# Install dependencies
RUN pip install --no-cache-dir \
    prometheus-client==0.19.0 \
    kubernetes==26.1.0

# Copy the new version
COPY optimiser/main_with_k8s.py /app/main_async.py

CMD ["python", "/app/main_async.py"]
