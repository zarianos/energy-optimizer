FROM python:3.10-slim

WORKDIR /app

RUN pip install --no-cache-dir prometheus-client==0.19.0 kubernetes==26.1.0 aiohttp==3.9.1

COPY optimiser/ /app/optimiser/

CMD ["python", "-m", "optimiser.main_async"]
