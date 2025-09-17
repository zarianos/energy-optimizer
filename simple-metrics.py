from prometheus_client import start_http_server, Gauge
import time
import random
import math

print("Starting Simple Metrics Server", flush=True)

# Create metrics
power = Gauge('power_watts', 'Power consumption in watts')
counter = Gauge('cycle_count', 'Cycle counter')

# Start server
start_http_server(9105)
print("Server started on port 9105", flush=True)

# Update metrics
cycle = 0
while True:
    cycle += 1
    value = 100 + 50 * math.sin(time.time() / 60) + random.uniform(-10, 10)
    
    power.set(value)
    counter.set(cycle)
    
    print(f"Cycle {cycle}: Power = {value:.1f}W", flush=True)
    time.sleep(10)
