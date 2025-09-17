#!/usr/bin/env python3
import asyncio
import time
import random
import math
from prometheus_client import start_http_server, Gauge, Counter
import sys

print("Starting Debug Energy Optimizer...", flush=True)

# Metrics
power_gauge = Gauge('optimizer_cluster_power_watts', 'Total cluster power')
action_gauge = Gauge('optimizer_last_action', 'Last action')
savings_counter = Counter('optimizer_energy_saved_wh', 'Energy saved')
debug_gauge = Gauge('optimizer_debug_timestamp', 'Debug timestamp')

async def main():
    print("Starting metrics server...", flush=True)
    start_http_server(9105)
    print("📊 Metrics server running on port 9105", flush=True)
    
    cycle = 0
    
    while True:
        cycle += 1
        
        # Generate dynamic power
        base = 100
        time_component = 30 * math.sin(time.time() / 60)
        random_component = random.uniform(-20, 20)
        power = base + time_component + random_component
        
        # Update metrics
        power_gauge.set(power)
        action_gauge.set(cycle % 4)
        debug_gauge.set(time.time())
        
        # Print with flush
        print(f"Cycle {cycle}: Power={power:.1f}W", flush=True)
        sys.stdout.flush()
        
        await asyncio.sleep(10)

if __name__ == "__main__":
    asyncio.run(main())
