FROM ubuntu:22.04
ARG DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
    linux-tools-common \
    linux-tools-generic \
    kmod \
    python3 \
    python3-pip \
    ca-certificates && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

RUN pip3 install --no-cache-dir kubernetes==26.1.0

WORKDIR /app
COPY optimiser/hardware_actuator.py .

# Create a symlink for cpupower
RUN CPUPOWER=$(find /usr/lib/linux-tools -name cpupower -type f | head -n1) && \
    if [ -n "$CPUPOWER" ]; then ln -sf "$CPUPOWER" /usr/local/bin/cpupower; fi

ENTRYPOINT ["python3", "hardware_actuator.py"]
