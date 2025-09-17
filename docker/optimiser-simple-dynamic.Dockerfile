FROM python:3.10-slim
WORKDIR /app
RUN pip install --no-cache-dir prometheus-client==0.19.0
COPY optimiser/main_simple_dynamic.py /app/main_async.py
CMD ["python", "/app/main_async.py"]
