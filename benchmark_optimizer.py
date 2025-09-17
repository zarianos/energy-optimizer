#!/usr/bin/env python3
"""
Performance benchmark for the energy optimizer
Measures response times, resource usage, and optimization effectiveness
"""

import subprocess
import time
import statistics
import json
import requests
from datetime import datetime
import sys

class OptimizerBenchmark:
    def __init__(self):
        self.metrics_url = "http://localhost:9105/metrics"
        self.results = {}
        
    def measure_metric_response_time(self, iterations=50):
        """Measure metrics endpoint response time"""
        print("Measuring metrics response time...")
        response_times = []
        
        for i in range(iterations):
            start = time.time()
            try:
                response = requests.get(self.metrics_url, timeout=5)
                if response.status_code == 200:
                    response_times.append((time.time() - start) * 1000)  # ms
            except:
                pass
            time.sleep(0.1)
            
        if response_times:
            self.results['metrics_response'] = {
                'mean_ms': statistics.mean(response_times),
                'median_ms': statistics.median(response_times),
                'p95_ms': sorted(response_times)[int(len(response_times) * 0.95)],
                'p99_ms': sorted(response_times)[int(len(response_times) * 0.99)]
            }
            print(f"  Mean: {self.results['metrics_response']['mean_ms']:.2f}ms")
            print(f"  P95: {self.results['metrics_response']['p95_ms']:.2f}ms")
            
    def measure_optimization_cycle_time(self, duration=120):
        """Measure optimization cycle frequency"""
        print(f"Measuring optimization cycles over {duration}s...")
        
        def get_cycle_count():
            try:
                resp = requests.get(self.metrics_url)
                for line in resp.text.split('\n'):
                    if line.startswith('cycle_count_total') and '#' not in line:
                        return float(line.split()[1])
            except:
                return None
            return None
            
        start_cycles = get_cycle_count()
        start_time = time.time()
        
        # Wait and collect samples
        samples = []
        while time.time() - start_time < duration:
            cycles = get_cycle_count()
            if cycles:
                samples.append((time.time() - start_time, cycles))
            time.sleep(5)
            
        if len(samples) > 1 and start_cycles:
            total_cycles = samples[-1][1] - start_cycles
            cycle_rate = total_cycles / duration * 60  # per minute
            
            self.results['optimization_cycles'] = {
                'total_cycles': int(total_cycles),
                'cycles_per_minute': round(cycle_rate, 2),
                'average_cycle_time_s': round(duration / total_cycles, 2) if total_cycles > 0 else 0
            }
            print(f"  Total cycles: {int(total_cycles)}")
            print(f"  Rate: {cycle_rate:.2f} cycles/minute")
            
    def measure_resource_usage(self):
        """Measure optimizer resource consumption"""
        print("Measuring resource usage...")
        
        cmd = "kubectl top pod -n energy-optimization -l app=energy-optimizer --no-headers"
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        
        if result.returncode == 0 and result.stdout:
            parts = result.stdout.strip().split()
            if len(parts) >= 3:
                cpu_usage = parts[1].replace('m', '')
                memory_usage = parts[2].replace('Mi', '')
                
                self.results['resource_usage'] = {
                    'cpu_millicores': int(cpu_usage),
                    'memory_mb': int(memory_usage)
                }
                print(f"  CPU: {cpu_usage}m")
                print(f"  Memory: {memory_usage}Mi")
                
    def measure_optimization_effectiveness(self, test_duration=180):
        """Measure how effectively the optimizer saves energy"""
        print(f"Measuring optimization effectiveness over {test_duration}s...")
        
        def get_metrics():
            metrics = {}
            try:
                resp = requests.get(self.metrics_url)
                for line in resp.text.split('\n'):
                    if 'power_watts' in line and '#' not in line:
                        metrics['power'] = float(line.split()[1])
                    elif 'optimizer_energy_saved_wh_total' in line and '#' not in line:
                        metrics['saved'] = float(line.split()[1])
            except:
                pass
            return metrics
            
        # Create test workload
        test_ns = "benchmark-test"
        subprocess.run(f"kubectl create namespace {test_ns} 2>/dev/null", shell=True)
        
        # Get baseline
        baseline = get_metrics()
        
        # Deploy inefficient workload
        workload_yaml = f"""
apiVersion: apps/v1
kind: Deployment
metadata:
  name: inefficient-workload
  namespace: {test_ns}
spec:
  replicas: 20
  selector:
    matchLabels:
      app: inefficient
  template:
    metadata:
      labels:
        app: inefficient
    spec:
      containers:
      - name: app
        image: busybox
        command: ["sh", "-c", "while true; do sleep 10; done"]
        resources:
          requests:
            cpu: "5m"
            memory: "10Mi"
"""
        subprocess.run(f"kubectl apply -f - <<EOF\n{workload_yaml}\nEOF", shell=True)
        
        # Let optimizer work
        time.sleep(test_duration)
        
        # Get final metrics
        final = get_metrics()
        
        # Cleanup
        subprocess.run(f"kubectl delete namespace {test_ns} --wait=false", shell=True)
        
        # Calculate results
        if baseline and final:
            energy_saved = final.get('saved', 0) - baseline.get('saved', 0)
            avg_power = (baseline.get('power', 0) + final.get('power', 0)) / 2
            
            self.results['optimization_effectiveness'] = {
                'energy_saved_wh': round(energy_saved, 2),
                'average_power_w': round(avg_power, 2),
                'efficiency_percent': round((energy_saved / (avg_power * test_duration / 3600)) * 100, 2) if avg_power > 0 else 0
            }
            print(f"  Energy saved: {energy_saved:.2f}Wh")
            print(f"  Efficiency: {self.results['optimization_effectiveness']['efficiency_percent']:.2f}%")
            
    def run_all_benchmarks(self):
        """Run all benchmarks"""
        print("\n=== Energy Optimizer Performance Benchmark ===\n")
        
        self.measure_metric_response_time()
        print()
        
        self.measure_resource_usage()
        print()
        
        self.measure_optimization_cycle_time()
        print()
        
        self.measure_optimization_effectiveness()
        print()
        
        # Save results
        self.save_results()
        
    def save_results(self):
        """Save benchmark results"""
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"benchmark_results_{timestamp}.json"
        
        with open(filename, 'w') as f:
            json.dump({
                'timestamp': datetime.now().isoformat(),
                'results': self.results
            }, f, indent=2)
            
        print(f"\nResults saved to: {filename}")
        
        # Print summary
        print("\n=== Benchmark Summary ===")
        if 'metrics_response' in self.results:
            print(f"Metrics Response Time (P95): {self.results['metrics_response']['p95_ms']:.2f}ms")
        if 'resource_usage' in self.results:
            print(f"Resource Usage: {self.results['resource_usage']['cpu_millicores']}m CPU, {self.results['resource_usage']['memory_mb']}Mi Memory")
        if 'optimization_cycles' in self.results:
            print(f"Optimization Rate: {self.results['optimization_cycles']['cycles_per_minute']:.2f} cycles/minute")
        if 'optimization_effectiveness' in self.results:
            print(f"Energy Efficiency: {self.results['optimization_effectiveness']['efficiency_percent']:.2f}%")


if __name__ == "__main__":
    # Setup port-forward
    print("Setting up port-forward...")
    subprocess.run("pkill -f 'port-forward.*9105'", shell=True, stderr=subprocess.DEVNULL)
    subprocess.Popen(
        "kubectl port-forward -n energy-optimization svc/energy-optimizer-metrics 9105:9105",
        shell=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )
    time.sleep(3)
    
    # Run benchmark
    benchmark = OptimizerBenchmark()
    benchmark.run_all_benchmarks()
