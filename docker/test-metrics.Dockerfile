FROM python:3.10-slim
WORKDIR /app
RUN pip install prometheus-client
COPY test_metrics_server.py .
CMD ["python", "test_metrics_server.py"]
