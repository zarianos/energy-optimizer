from prometheus_client import start_http_server, Gauge, Counter
import time
import random
import math

# Create metrics
power_gauge = Gauge('power_watts', 'Current power consumption in watts')
cycle_counter = Counter('cycle_count', 'Number of optimization cycles')
energy_saved = Counter('optimizer_energy_saved_wh_total', 'Total energy saved in Wh')
last_action = Gauge('optimizer_last_action', 'Last optimization action taken')
cluster_power = Gauge('optimizer_cluster_power_watts', 'Total cluster power')

# Start metrics server
start_http_server(9105)
print('Metrics server started on :9105', flush=True)

# Simulate metrics
cycle = 0
while True:
    cycle += 1
    
    # Simulate power consumption with some variation
    base_power = 100
    variation = 50 * math.sin(time.time() / 60)
    noise = random.uniform(-10, 10)
    current_power = base_power + variation + noise
    
    power_gauge.set(current_power)
    cluster_power.set(current_power * 1.2)  # Simulate cluster power
    cycle_counter.inc()
    
    # Simulate optimization actions
    if cycle % 10 == 0:
        action = random.randint(0, 3)
        last_action.set(action)
        if action > 0:  # If not DO_NOTHING
            energy_saved.inc(random.uniform(1, 5))
    
    print(f'Cycle {cycle}: Power={current_power:.1f}W', flush=True)
    time.sleep(10)
