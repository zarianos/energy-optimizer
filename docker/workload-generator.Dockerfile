# File: workload-generator.Dockerfile
FROM ubuntu:22.04

# Install ffmpeg for video transcoding simulation and stress-ng for CPU/GPU load
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    stress-ng \
    && rm -rf /var/lib/apt/lists/*

# Download a sample video file to use for transcoding tests
WORKDIR /work
RUN apt-get update && apt-get install -y wget && \
    wget https://test-videos.co.uk/vids/bigbuckbunny/mp4/h264/360/Big_Buck_Bunny_360_10s_1MB.mp4 -O sample.mp4 && \
    apt-get remove -y wget && apt-get autoremove -y

# The entrypoint will be a script provided by a ConfigMap
CMD ["/bin/bash", "-c", "sleep infinity"]
