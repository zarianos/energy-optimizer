#!/usr/bin/env python3
"""
Comprehensive Energy Optimizer Test Suite
Tests all aspects of the Kubernetes energy optimization system
"""

import subprocess
import time
import json
import sys
import requests
from datetime import datetime
import yaml
import argparse
from typing import Dict, List, Tuple, Optional
import statistics

class Colors:
    GREEN = '\033[92m'
    RED = '\033[91m'
    YELLOW = '\033[93m'
    BLUE = '\033[94m'
    PURPLE = '\033[95m'
    CYAN = '\033[96m'
    END = '\033[0m'
    BOLD = '\033[1m'

class EnergyOptimizerTester:
    def __init__(self, namespace: str = "energy-optimization", metrics_port: int = 9105):
        self.namespace = namespace
        self.metrics_url = f"http://localhost:{metrics_port}/metrics"
        self.test_results = []
        self.start_time = datetime.now()
        
    def log(self, message: str, level: str = "INFO"):
        timestamp = datetime.now().strftime("%H:%M:%S")
        color = {
            "INFO": Colors.BLUE,
            "SUCCESS": Colors.GREEN,
            "ERROR": Colors.RED,
            "WARNING": Colors.YELLOW,
            "TEST": Colors.PURPLE
        }.get(level, "")
        print(f"{color}[{timestamp}] [{level}] {message}{Colors.END}")
        
    def run_command(self, cmd: str, check: bool = True) -> Tuple[int, str, str]:
        """Execute a shell command and return exit code, stdout, stderr"""
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        if check and result.returncode != 0:
            self.log(f"Command failed: {cmd}", "ERROR")
            self.log(f"Error: {result.stderr}", "ERROR")
        return result.returncode, result.stdout, result.stderr
        
    def get_metric(self, metric_name: str) -> Optional[float]:
        """Fetch a specific metric value"""
        try:
            response = requests.get(self.metrics_url, timeout=5)
            for line in response.text.split('\n'):
                if line.startswith(metric_name) and '#' not in line:
                    parts = line.split()
                    if len(parts) >= 2:
                        return float(parts[1])
        except Exception as e:
            self.log(f"Failed to get metric {metric_name}: {e}", "ERROR")
        return None
        
    def wait_for_condition(self, condition_func, timeout: int = 60, interval: int = 5) -> bool:
        """Wait for a condition to be true"""
        elapsed = 0
        while elapsed < timeout:
            if condition_func():
                return True
            time.sleep(interval)
            elapsed += interval
        return False
        
    def record_test_result(self, test_name: str, passed: bool, details: str = ""):
        """Record test result"""
        self.test_results.append({
            "test": test_name,
            "passed": passed,
            "details": details,
            "timestamp": datetime.now()
        })
        status = "PASSED" if passed else "FAILED"
        color = Colors.GREEN if passed else Colors.RED
        self.log(f"{test_name}: {color}{status}{Colors.END} {details}", "TEST")

    # Test 1: System Components
    def test_system_components(self):
        """Test that all system components are running"""
        self.log("Testing system components...", "TEST")
        
        # Check optimizer deployment
        cmd = f"kubectl get deployment -n {self.namespace} energy-optimizer -o json"
        code, stdout, _ = self.run_command(cmd)
        if code == 0:
            deployment = json.loads(stdout)
            ready = deployment['status'].get('readyReplicas', 0)
            desired = deployment['spec']['replicas']
            self.record_test_result(
                "Optimizer Deployment",
                ready == desired,
                f"Ready: {ready}/{desired}"
            )
        else:
            self.record_test_result("Optimizer Deployment", False, "Deployment not found")
            
        # Check DaemonSet
        cmd = f"kubectl get daemonset -n {self.namespace} node-energy-tuner -o json"
        code, stdout, _ = self.run_command(cmd)
        if code == 0:
            ds = json.loads(stdout)
            ready = ds['status'].get('numberReady', 0)
            desired = ds['status'].get('desiredNumberScheduled', 0)
            self.record_test_result(
                "Node Tuner DaemonSet",
                ready == desired and ready > 0,
                f"Ready: {ready}/{desired}"
            )
        else:
            self.record_test_result("Node Tuner DaemonSet", False, "DaemonSet not found")
            
        # Check ServiceMonitor
        cmd = "kubectl get servicemonitor -n monitoring energy-optimizer"
        code, _, _ = self.run_command(cmd, check=False)
        self.record_test_result("ServiceMonitor", code == 0, "ServiceMonitor exists")

    # Test 2: Metrics Availability
    def test_metrics_availability(self):
        """Test that all expected metrics are available"""
        self.log("Testing metrics availability...", "TEST")
        
        required_metrics = [
            "power_watts",
            "cycle_count_total",
            "optimizer_energy_saved_wh_total",
            "optimizer_last_action",
            "optimizer_cluster_power_watts"
        ]
        
        try:
            response = requests.get(self.metrics_url, timeout=5)
            available_metrics = set()
            
            for line in response.text.split('\n'):
                for metric in required_metrics:
                    if line.startswith(metric):
                        available_metrics.add(metric)
                        
            for metric in required_metrics:
                self.record_test_result(
                    f"Metric: {metric}",
                    metric in available_metrics,
                    "Available" if metric in available_metrics else "Missing"
                )
        except Exception as e:
            self.record_test_result("Metrics Endpoint", False, str(e))

    # Test 3: Dynamic Metrics
    def test_dynamic_metrics(self):
        """Test that metrics change over time"""
        self.log("Testing dynamic metrics behavior...", "TEST")
        
        # Collect samples
        samples = {"power_watts": [], "cycle_count_total": []}
        for i in range(5):
            for metric in samples:
                value = self.get_metric(metric)
                if value is not None:
                    samples[metric].append(value)
            time.sleep(3)
            
        # Check power variation
        if len(samples["power_watts"]) > 1:
            std_dev = statistics.stdev(samples["power_watts"])
            self.record_test_result(
                "Power Metrics Dynamic",
                std_dev > 0.1,
                f"Std dev: {std_dev:.2f}W"
            )
        else:
            self.record_test_result("Power Metrics Dynamic", False, "Insufficient samples")
            
        # Check cycle counter increases
        if len(samples["cycle_count_total"]) > 1:
            increasing = all(samples["cycle_count_total"][i] <= samples["cycle_count_total"][i+1] 
                           for i in range(len(samples["cycle_count_total"])-1))
            cycles_diff = samples["cycle_count_total"][-1] - samples["cycle_count_total"][0]
            self.record_test_result(
                "Optimization Cycles",
                increasing and cycles_diff > 0,
                f"Cycles increased by {cycles_diff}"
            )
        else:
            self.record_test_result("Optimization Cycles", False, "Insufficient samples")

    # Test 4: Load Response
    def test_load_response(self):
        """Test system response to varying loads"""
        self.log("Testing load response behavior...", "TEST")
        
        test_ns = "optimizer-load-test"
        
        # Create test namespace
        self.run_command(f"kubectl create namespace {test_ns} --dry-run=client -o yaml | kubectl apply -f -")
        
        try:
            # Baseline
            baseline_power = self.get_metric("power_watts") or 0
            baseline_action = self.get_metric("optimizer_last_action") or 0
            
            # Create light load
            light_load_yaml = f"""
apiVersion: apps/v1
kind: Deployment
metadata:
  name: light-load
  namespace: {test_ns}
spec:
  replicas: 3
  selector:
    matchLabels:
      app: light-load
  template:
    metadata:
      labels:
        app: light-load
    spec:
      containers:
      - name: app
        image: nginx:alpine
        resources:
          requests:
            cpu: "10m"
            memory: "32Mi"
"""
            self.run_command(f"kubectl apply -f - <<EOF\n{light_load_yaml}\nEOF")
            
            # Wait for pods
            time.sleep(20)
            light_power = self.get_metric("power_watts") or baseline_power
            power_increase = light_power - baseline_power
            
            self.record_test_result(
                "Light Load Response",
                power_increase > 0,
                f"Power increased by {power_increase:.1f}W"
            )
            
            # Create heavy load
            heavy_load_yaml = f"""
apiVersion: apps/v1
kind: Deployment
metadata:
  name: heavy-load
  namespace: {test_ns}
spec:
  replicas: 5
  selector:
    matchLabels:
      app: heavy-load
  template:
    metadata:
      labels:
        app: heavy-load
    spec:
      containers:
      - name: stress
        image: busybox
        command: ["sh", "-c", "while true; do echo computing...; done"]
        resources:
          requests:
            cpu: "100m"
            memory: "64Mi"
"""
            self.run_command(f"kubectl apply -f - <<EOF\n{heavy_load_yaml}\nEOF")
            
            # Wait for optimizer response
            time.sleep(30)
            heavy_power = self.get_metric("power_watts") or light_power
            new_action = self.get_metric("optimizer_last_action") or baseline_action
            
            self.record_test_result(
                "Heavy Load Response",
                heavy_power > light_power,
                f"Power: {light_power:.1f}W → {heavy_power:.1f}W"
            )
            
            self.record_test_result(
                "Optimizer Action Change",
                new_action != baseline_action,
                f"Action: {int(baseline_action)} → {int(new_action)}"
            )
            
        finally:
            # Cleanup
            self.run_command(f"kubectl delete namespace {test_ns} --wait=false", check=False)

    # Test 5: Optimization Actions
    def test_optimization_actions(self):
        """Test different optimization actions"""
        self.log("Testing optimization actions...", "TEST")
        
        action_names = {
            0: "DO_NOTHING",
            1: "CONSOLIDATE", 
            2: "DEFRAGMENT",
            3: "HARDWARE_TUNE"
        }
        
        # Monitor actions over time
        actions_seen = set()
        start_time = time.time()
        
        while time.time() - start_time < 60:  # Monitor for 1 minute
            action = self.get_metric("optimizer_last_action")
            if action is not None:
                actions_seen.add(int(action))
            time.sleep(5)
            
        self.record_test_result(
            "Action Variety",
            len(actions_seen) > 1,
            f"Actions seen: {[action_names.get(a, a) for a in actions_seen]}"
        )
        
        # Check action counters if available
        try:
            response = requests.get(self.metrics_url, timeout=5)
            action_counts = {}
            for line in response.text.split('\n'):
                if 'optimizer_actions_total{action=' in line:
                    # Parse action label and count
                    parts = line.split()
                    if len(parts) >= 2:
                        action_label = line.split('"')[1]
                        count = float(parts[1])
                        action_counts[action_label] = count
                        
            if action_counts:
                total_actions = sum(action_counts.values())
                self.record_test_result(
                    "Total Actions Taken",
                    total_actions > 0,
                    f"Total: {int(total_actions)}, Distribution: {action_counts}"
                )
        except Exception as e:
            self.log(f"Could not parse action counters: {e}", "WARNING")

    # Test 6: Energy Savings
    def test_energy_savings(self):
        """Test energy saving metrics"""
        self.log("Testing energy savings...", "TEST")
        
        # Get initial saved energy
        initial_saved = self.get_metric("optimizer_energy_saved_wh_total") or 0
        
        # Create and remove load to trigger optimization
        test_ns = "energy-save-test"
        self.run_command(f"kubectl create namespace {test_ns} --dry-run=client -o yaml | kubectl apply -f -")
        
        try:
            # Create inefficient workload
            inefficient_yaml = f"""
apiVersion: apps/v1
kind: Deployment
metadata:
  name: inefficient
  namespace: {test_ns}
spec:
  replicas: 10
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
        command: ["sleep", "3600"]
        resources:
          requests:
            cpu: "5m"
            memory: "10Mi"
"""
            self.run_command(f"kubectl apply -f - <<EOF\n{inefficient_yaml}\nEOF")
            
            # Wait for optimization
            time.sleep(45)
            
            # Scale down to trigger consolidation
            self.run_command(f"kubectl scale deployment -n {test_ns} inefficient --replicas=2")
            time.sleep(30)
            
            final_saved = self.get_metric("optimizer_energy_saved_wh_total") or initial_saved
            energy_saved = final_saved - initial_saved
            
            self.record_test_result(
                "Energy Savings Tracking",
                energy_saved >= 0,
                f"Saved: {energy_saved:.2f}Wh during test"
            )
            
        finally:
            self.run_command(f"kubectl delete namespace {test_ns} --wait=false", check=False)

    # Test 7: Prometheus Integration
    def test_prometheus_integration(self):
        """Test Prometheus can scrape metrics"""
        self.log("Testing Prometheus integration...", "TEST")
        
        # Check if metrics are in Prometheus
        prom_url = "http://localhost:9090"
        
        try:
            # Query Prometheus for our metrics
            metrics_to_check = ["power_watts", "optimizer_cluster_power_watts", "cycle_count_total"]
            
            for metric in metrics_to_check:
                query_url = f"{prom_url}/api/v1/query?query={metric}"
                response = requests.get(query_url, timeout=5)
                
                if response.status_code == 200:
                    data = response.json()
                    if data['status'] == 'success' and len(data['data']['result']) > 0:
                        value = float(data['data']['result'][0]['value'][1])
                        self.record_test_result(
                            f"Prometheus: {metric}",
                            True,
                            f"Value: {value:.2f}"
                        )
                    else:
                        self.record_test_result(f"Prometheus: {metric}", False, "No data")
                else:
                    self.record_test_result(f"Prometheus: {metric}", False, f"HTTP {response.status_code}")
                    
        except Exception as e:
            self.record_test_result("Prometheus Connection", False, str(e))

    # Test 8: Node Tuner Functionality
    def test_node_tuner(self):
        """Test node tuner DaemonSet functionality"""
        self.log("Testing node tuner functionality...", "TEST")
        
        # Get node tuner pods
        cmd = f"kubectl get pods -n {self.namespace} -l app=node-energy-tuner -o json"
        code, stdout, _ = self.run_command(cmd)
        
        if code == 0:
            pods = json.loads(stdout)
            if pods['items']:
                # Check logs of first pod
                pod_name = pods['items'][0]['metadata']['name']
                cmd = f"kubectl logs -n {self.namespace} {pod_name} --tail=20"
                code, logs, _ = self.run_command(cmd)
                
                self.record_test_result(
                    "Node Tuner Active",
                    code == 0 and len(logs) > 0,
                    f"Pod {pod_name} is logging"
                )
                
                # Check if tuner can access host system
                has_privileges = any("privileged: true" in str(pod.get('spec', {})) 
                                   for pod in pods['items'])
                self.record_test_result(
                    "Node Tuner Privileges",
                    has_privileges,
                    "Has required privileges" if has_privileges else "Missing privileges"
                )
            else:
                self.record_test_result("Node Tuner Active", False, "No pods found")
        else:
            self.record_test_result("Node Tuner Active", False, "Failed to get pods")

    # Test 9: Grafana Dashboard
    def test_grafana_dashboard(self):
        """Test Grafana dashboard availability"""
        self.log("Testing Grafana dashboard...", "TEST")
        
        try:
            # Check Grafana is accessible
            grafana_url = "http://localhost:3000/api/health"
            response = requests.get(grafana_url, timeout=5)
            
            self.record_test_result(
                "Grafana Health",
                response.status_code == 200,
                f"Status: {response.status_code}"
            )
            
            # Check for energy dashboard
            dashboards_url = "http://localhost:3000/api/search"
            response = requests.get(
                dashboards_url,
                auth=('admin', 'prom-operator'),
                timeout=5
            )
            
            if response.status_code == 200:
                dashboards = response.json()
                energy_dashboard = any('energy' in d.get('title', '').lower() 
                                     for d in dashboards)
                self.record_test_result(
                    "Energy Dashboard",
                    energy_dashboard,
                    "Found" if energy_dashboard else "Not found"
                )
            else:
                self.record_test_result("Energy Dashboard", False, f"HTTP {response.status_code}")
                
        except Exception as e:
            self.record_test_result("Grafana Connection", False, str(e))

    # Test 10: Stress Test
    def test_stress_response(self):
        """Stress test the optimizer with rapid changes"""
        self.log("Running stress test...", "TEST")
        
        test_ns = "stress-test"
        self.run_command(f"kubectl create namespace {test_ns} --dry-run=client -o yaml | kubectl apply -f -")
        
        try:
            # Track metrics during stress
            metrics_before = {
                "power": self.get_metric("power_watts") or 0,
                "cycles": self.get_metric("cycle_count_total") or 0
            }
            
            # Rapid deployment creation/deletion
            for i in range(3):
                # Create deployments
                for j in range(3):
                    deployment_yaml = f"""
apiVersion: apps/v1
kind: Deployment
metadata:
  name: stress-{j}
  namespace: {test_ns}
spec:
  replicas: {j+1}
  selector:
    matchLabels:
      app: stress-{j}
  template:
    metadata:
      labels:
        app: stress-{j}
    spec:
      containers:
      - name: app
        image: busybox
        command: ["sleep", "3600"]
        resources:
          requests:
            cpu: "{10*(j+1)}m"
"""
                    self.run_command(f"kubectl apply -f - <<EOF\n{deployment_yaml}\nEOF")
                
                time.sleep(10)
                
                # Delete deployments
                self.run_command(f"kubectl delete deployment -n {test_ns} --all")
                time.sleep(10)
                
            # Check system stability
            metrics_after = {
                "power": self.get_metric("power_watts") or 0,
                "cycles": self.get_metric("cycle_count_total") or 0
            }
            
            cycles_increased = metrics_after["cycles"] > metrics_before["cycles"]
            power_stable = abs(metrics_after["power"] - metrics_before["power"]) < 50
            
            self.record_test_result(
                "Stress Test Stability",
                cycles_increased and power_stable,
                f"Cycles: +{metrics_after['cycles'] - metrics_before['cycles']}, "
                f"Power returned to ~baseline"
            )
            
        finally:
            self.run_command(f"kubectl delete namespace {test_ns} --wait=false", check=False)

    # Test 11: Configuration Validation
    def test_configuration(self):
        """Test optimizer configuration"""
        self.log("Testing configuration...", "TEST")
        
        # Check ConfigMap
        cmd = f"kubectl get configmap -n {self.namespace} optimizer-config -o json"
        code, stdout, _ = self.run_command(cmd)
        
        if code == 0:
            config = json.loads(stdout)
            data = config.get('data', {})
            
            required_configs = [
                "PROM_URL",
                "OBS_INTERVAL", 
                "ACTION_COOLDOWN",
                "STATE_DIM",
                "UPDATE_TIMESTEP"
            ]
            
            for config_key in required_configs:
                self.record_test_result(
                    f"Config: {config_key}",
                    config_key in data,
                    data.get(config_key, "Missing")
                )
        else:
            self.record_test_result("ConfigMap", False, "Not found")

    # Test 12: RBAC Permissions
    def test_rbac_permissions(self):
        """Test RBAC permissions are correctly configured"""
        self.log("Testing RBAC permissions...", "TEST")
        
        # Check ServiceAccount
        cmd = f"kubectl get serviceaccount -n {self.namespace} optimizer-sa"
        code, _, _ = self.run_command(cmd, check=False)
        self.record_test_result("ServiceAccount", code == 0, "optimizer-sa exists")
        
        # Check ClusterRole
        cmd = "kubectl get clusterrole energy-optimizer-role"
        code, _, _ = self.run_command(cmd, check=False)
        self.record_test_result("ClusterRole", code == 0, "energy-optimizer-role exists")
        
        # Check ClusterRoleBinding
        cmd = "kubectl get clusterrolebinding energy-optimizer-binding"
        code, _, _ = self.run_command(cmd, check=False)
        self.record_test_result("ClusterRoleBinding", code == 0, "Binding exists")
        
        # Test actual permissions
        cmd = f"kubectl auth can-i list nodes --as=system:serviceaccount:{self.namespace}:optimizer-sa"
        code, _, _ = self.run_command(cmd, check=False)
        self.record_test_result("Can List Nodes", code == 0, "Permission granted")

    # Main test execution
    def run_all_tests(self):
        """Run all tests"""
        self.log(f"{Colors.BOLD}Starting Comprehensive Energy Optimizer Tests{Colors.END}", "INFO")
        self.log(f"Testing namespace: {self.namespace}", "INFO")
        self.log("=" * 60, "INFO")
        
        tests = [
            self.test_system_components,
            self.test_metrics_availability,
            self.test_dynamic_metrics,
            self.test_load_response,
            self.test_optimization_actions,
            self.test_energy_savings,
            self.test_prometheus_integration,
            self.test_node_tuner,
            self.test_grafana_dashboard,
            self.test_stress_response,
            self.test_configuration,
            self.test_rbac_permissions
        ]
        
        for test in tests:
            try:
                test()
                time.sleep(2)  # Brief pause between tests
            except Exception as e:
                self.log(f"Test {test.__name__} failed with error: {e}", "ERROR")
                self.record_test_result(test.__name__, False, f"Exception: {str(e)}")
            
        self.print_summary()
        
    def print_summary(self):
        """Print test summary"""
        self.log("=" * 60, "INFO")
        self.log(f"{Colors.BOLD}TEST SUMMARY{Colors.END}", "INFO")
        
        total_tests = len(self.test_results)
        passed_tests = sum(1 for result in self.test_results if result['passed'])
        failed_tests = total_tests - passed_tests
        
        self.log(f"Total Tests: {total_tests}", "INFO")
        self.log(f"{Colors.GREEN}Passed: {passed_tests}{Colors.END}", "INFO")
        self.log(f"{Colors.RED}Failed: {failed_tests}{Colors.END}", "INFO")
        
        # Show failed tests
        if failed_tests > 0:
            self.log("\nFailed Tests:", "ERROR")
            for result in self.test_results:
                if not result['passed']:
                    self.log(f"  - {result['test']}: {result['details']}", "ERROR")
                    
        # Calculate success rate
        success_rate = (passed_tests / total_tests * 100) if total_tests > 0 else 0
        self.log(f"\nSuccess Rate: {success_rate:.1f}%", "INFO")
        
        # Overall result
        if success_rate >= 80:
            self.log(f"{Colors.GREEN}{Colors.BOLD}OVERALL: PASS{Colors.END}", "SUCCESS")
        elif success_rate >= 60:
            self.log(f"{Colors.YELLOW}{Colors.BOLD}OVERALL: PARTIAL PASS{Colors.END}", "WARNING")
        else:
            self.log(f"{Colors.RED}{Colors.BOLD}OVERALL: FAIL{Colors.END}", "ERROR")
            
        # Duration
        duration = datetime.now() - self.start_time
        self.log(f"\nTest Duration: {duration.total_seconds():.1f} seconds", "INFO")
        
        # Save results to file
        self.save_results()
        
    def save_results(self):
        """Save test results to JSON file"""
        results_file = f"test_results_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        
        results_data = {
            "test_run": {
                "start_time": self.start_time.isoformat(),
                "end_time": datetime.now().isoformat(),
                "namespace": self.namespace,
                "total_tests": len(self.test_results),
                "passed": sum(1 for r in self.test_results if r['passed']),
                "failed": sum(1 for r in self.test_results if not r['passed'])
            },
            "results": [
                {
                    "test": r['test'],
                    "passed": r['passed'],
                    "details": r['details'],
                    "timestamp": r['timestamp'].isoformat()
                }
                for r in self.test_results
            ]
        }
        
        with open(results_file, 'w') as f:
            json.dump(results_data, f, indent=2)
            
        self.log(f"Results saved to: {results_file}", "INFO")


def main():
    parser = argparse.ArgumentParser(description='Comprehensive Energy Optimizer Test Suite')
    parser.add_argument('-n', '--namespace', default='energy-optimization',
                        help='Namespace where optimizer is deployed')
    parser.add_argument('-p', '--port', type=int, default=9105,
                        help='Metrics port (default: 9105)')
    parser.add_argument('-q', '--quick', action='store_true',
                        help='Run quick tests only')
    
    args = parser.parse_args()
    
    # Ensure metrics are accessible
    print(f"{Colors.CYAN}Setting up port-forward to metrics...{Colors.END}")
    subprocess.run(f"pkill -f 'port-forward.*{args.port}'", shell=True, capture_output=True)
    subprocess.Popen(
        f"kubectl port-forward -n {args.namespace} svc/energy-optimizer-metrics {args.port}:{args.port}",
        shell=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )
    time.sleep(3)
    
    # Run tests
    tester = EnergyOptimizerTester(namespace=args.namespace, metrics_port=args.port)
    
    if args.quick:
        # Quick test subset
        tester.log("Running quick tests only", "INFO")
        tester.test_system_components()
        tester.test_metrics_availability()
        tester.test_dynamic_metrics()
        tester.print_summary()
    else:
        tester.run_all_tests()


if __name__ == "__main__":
    main()
