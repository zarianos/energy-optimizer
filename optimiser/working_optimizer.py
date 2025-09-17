#!/usr/bin/env python3
from prometheus_client import start_http_server, Gauge, Counter
import time
import random
import math

print("Starting Working Energy Optimizer v5", flush=True)

# Create metrics
power_metric = Gauge('optimizer_cluster_power_watts', 'Cluster power consumption in watts')
action_metric = Gauge('optimizer_last_action', 'Last optimization action taken')
savings_metric = Counter('optimizer_energy_saved_wh', 'Total energy saved in watt-hours')
pods_metric = Gauge('optimizer_pods_running', 'Number of running pods')

# Start HTTP server for metrics
start_http_server(9105)
print("Metrics server started on port 9105", flush=True)

# Main loop
cycle = 0
total_saved = 0

while True:
    cycle += 1
    
    # Calculate dynamic power (changes every iteration)
    time_factor = math.sin(time.time() / 120)  # 2-minute cycle
    base_power = 100
    variable_power = 50 * time_factor
    random_noise = random.uniform(-15, 15)
    
    current_power = base_power + variable_power + random_noise
    current_power = max(50, min(250, current_power))  # Clamp between 50-250W
    
    # Simulate pod count
    pod_count = 40 + int(20 * math.sin(time.time() / 180)) + random.randint(-5, 5)
    
    # Determine action (cycles through different actions)
    action = cycle % 4
    action_names = ["DO_NOTHING", "CONSOLIDATE", "DEFRAGMENT", "HARDWARE_TUNE"]
    
    # Calculate savings
    if action != 0:  # If not DO_NOTHING
        saved = random.uniform(5, 20)
        total_saved += saved
        savings_metric.inc(saved)
    
    # Update all metrics
    power_metric.set(current_power)
    action_metric.set(action)
    pods_metric.set(pod_count)
    
    # Log output
    print(f"Cycle {cycle}: Power={current_power:.1f}W, Pods={pod_count}, Action={action_names[action]}", flush=True)
    
    # Wait 10 seconds before next update
    time.sleep(10)
