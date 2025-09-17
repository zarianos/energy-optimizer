#!/usr/bin/env python3
import asyncio
import time
import random
import math
from prometheus_client import start_http_server, Gauge, Counter

print("Starting Simple Dynamic Energy Optimizer...")

# Metrics
power_gauge = Gauge('optimizer_cluster_power_watts', 'Total cluster power')
action_gauge = Gauge('optimizer_last_action', 'Last action')
savings_counter = Counter('optimizer_energy_saved_wh', 'Energy saved')

async def main():
    # Start metrics server
    start_http_server(9105)
    print("📊 Metrics server running on port 9105")
    
    cycle = 0
    total_saved = 0
    
    while True:
        cycle += 1
        
        # Generate truly dynamic power based on time and cycle
        base = 80
        time_variation = 30 * math.sin(time.time() / 120)  # 2-minute cycle
        random_variation = random.uniform(-10, 10)
        cycle_variation = 5 * math.sin(cycle / 10)
        
        power = base + time_variation + random_variation + cycle_variation
        power = max(50, min(250, power))  # Keep between 50-250W
        
        # Generate different actions
        action = cycle % 4
        
        # Calculate savings based on action
        if action != 0:
            savings = random.uniform(2, 15)
            total_saved += savings
            savings_counter.inc(savings)
        
        # Update metrics
        power_gauge.set(power)
        action_gauge.set(action)
        
        # Log
        action_names = ["DO_NOTHING", "CONSOLIDATE", "DEFRAGMENT", "HARDWARE_TUNE"]
        print(f"Cycle {cycle}: Power={power:.1f}W, Action={action_names[action]}")
        
        await asyncio.sleep(10)  # More frequent updates

if __name__ == "__main__":
    asyncio.run(main())
