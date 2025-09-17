FROM python:3.10-slim
WORKDIR /app
RUN pip install prometheus-client
COPY optimiser/working_optimizer.py /app/optimizer.py
CMD ["python", "-u", "/app/optimizer.py"]
