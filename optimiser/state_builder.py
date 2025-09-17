# optimisation/state_builder.py
import os
import time
import asyncio
import aiohttp
from typing import Dict, Any, List, Optional
from collections import deque
import numpy as np
from kubernetes import client, config
from kubernetes.config import ConfigException

PROM_URL = os.getenv("PROM_URL", "http://localhost:9090")
CACHE_TTL = int(os.getenv("STATE_CACHE_TTL", "10"))  # seconds

# Optimized Prometheus queries
PROM_QUERIES = {
    # Batch multiple metrics in single query where possible
    "node_metrics": '''
        {__name__=~"kepler_node_cpu_watts|instance:node_cpu_utilisation:ratio5m|instance:node_memory_utilisation:ratio",
         instance=~".+"}
    ''',
    "pod_metrics": '''
        sum by(pod, namespace) (
            rate(container_cpu_usage_seconds_total{image!="",container!=""}[5m])
        ) * 1000
    ''',
    "system_overhead": '''
        sum(rate(container_cpu_usage_seconds_total{namespace="kube-system"}[5m]))
    ''',
    # Energy-specific metrics
    "node_gpu_watts": 'kepler_node_gpu_watts',
    "node_dram_watts": 'kepler_node_dram_watts',
    "pod_energy": 'sum by(pod) (kepler_pod_cpu_watts + kepler_pod_dram_watts)'
}

class StateCache:
    """LRU cache for state data to reduce API calls"""
    
    def __init__(self, ttl: int = CACHE_TTL):
        self.ttl = ttl
        self.cache = {}
        self.timestamps = {}
        self.hit_count = 0
        self.miss_count = 0
    
    def get(self, key: str) -> Optional[Any]:
        if key in self.cache:
            if time.time() - self.timestamps[key] < self.ttl:
                self.hit_count += 1
                return self.cache[key]
            else:
                del self.cache[key]
                del self.timestamps[key]
        
        self.miss_count += 1
        return None
    
    def set(self, key: str, value: Any) -> None:
        self.cache[key] = value
        self.timestamps[key] = time.time()
    
    @property
    def hit_rate(self) -> float:
        total = self.hit_count + self.miss_count
        return self.hit_count / total if total > 0 else 0.0

class StateBuilder:
    """Energy-efficient state builder with batching and caching"""
    
    def __init__(self):
        try:
            config.load_incluster_config()
        except ConfigException:
            config.load_kube_config()
        
        self.v1 = client.CoreV1Api()
        self.apps_v1 = client.AppsV1Api()
        
        # HTTP session with connection pooling
        self._http = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=5),
            connector=aiohttp.TCPConnector(
                limit=10,
                limit_per_host=5,
                ttl_dns_cache=300
            )
        )
        
        # Caching
        self.cache = StateCache()
        self.node_cache = {}
        self.last_node_update = 0
        
                # State history for trend analysis
        self.state_history = deque(maxlen=60)  # 30 minutes at 30s intervals
        self.power_trends = deque(maxlen=20)
        
        # Batch processing
        self.pending_queries = []
        self.query_lock = asyncio.Lock()
    
    async def _prom_batch(self, queries: Dict[str, str]) -> Dict[str, Any]:
        """Execute multiple Prometheus queries in parallel"""
        if not PROM_URL.startswith("http"):
            return {k: {} for k in queries}
        
        async def fetch_query(name: str, query: str):
            # Check cache first
            cache_key = f"prom_{name}_{int(time.time() // CACHE_TTL)}"
            cached = self.cache.get(cache_key)
            if cached is not None:
                return name, cached
            
            try:
                async with self._http.get(
                    f"{PROM_URL}/api/v1/query",
                    params={"query": query, "time": time.time()}
                ) as resp:
                    if resp.status == 200:
                        js = await resp.json()
                        result = self._parse_prom_result(js["data"]["result"])
                        self.cache.set(cache_key, result)
                        return name, result
            except Exception as e:
                print(f"[prom] Query '{name}' failed: {e}")
            
            return name, {}
        
        # Execute queries in parallel
        tasks = [fetch_query(name, query) for name, query in queries.items()]
        results = await asyncio.gather(*tasks)
        
        return dict(results)
    
    def _parse_prom_result(self, result: List[Dict]) -> Dict:
        """Parse Prometheus result into efficient lookup structure"""
        parsed = {}
        
        for item in result:
            metric = item["metric"]
            value = float(item["value"][1])
            
            # Create multi-level index for efficient lookup
            if "__name__" in metric:
                metric_name = metric["__name__"]
                instance = metric.get("instance", "")
                pod = metric.get("pod", "")
                
                if metric_name not in parsed:
                    parsed[metric_name] = {}
                
                if instance:
                    parsed[metric_name][instance] = value
                elif pod:
                    parsed[metric_name][pod] = value
            else:
                # Simple metric
                key = tuple(metric.values())
                parsed[key] = value
        
        return parsed
    
    async def _get_node_info(self, force_refresh: bool = False) -> Dict[str, Any]:
        """Get node information with caching"""
        now = time.time()
        
        # Use cache if fresh enough
        if not force_refresh and now - self.last_node_update < 30:
            return self.node_cache
        
        nodes = {}
        node_list = await asyncio.to_thread(self.v1.list_node)
        
        for node in node_list.items:
            name = node.metadata.name
            status = node.status
            
            # Extract allocatable resources
            alloc = status.allocatable
            cpu_alloc = self._parse_cpu(alloc.get('cpu', '0'))
            mem_alloc = self._parse_memory(alloc.get('memory', '0'))
            
            # Extract capacity
            capacity = status.capacity
            cpu_capacity = self._parse_cpu(capacity.get('cpu', '0'))
            
            # Get node conditions
            conditions = {c.type: c.status for c in status.conditions}
            is_ready = conditions.get('Ready', 'Unknown') == 'True'
            
            nodes[name] = {
                'alloc_cpu': cpu_alloc,
                'alloc_mem': mem_alloc,
                'capacity_cpu': cpu_capacity,
                'is_ready': is_ready,
                'labels': node.metadata.labels or {},
                'taints': len(node.spec.taints) if node.spec.taints else 0
            }
        
        self.node_cache = nodes
        self.last_node_update = now
        return nodes
        def _parse_cpu(self, cpu_str: str) -> float:
        """Parse CPU string to cores (handles millicores)"""
        if cpu_str.endswith('m'):
            return float(cpu_str[:-1]) / 1000
        return float(cpu_str)
    
    def _parse_memory(self, mem_str: str) -> int:
        """Parse memory string to bytes"""
        units = {'Ki': 1024, 'Mi': 1024**2, 'Gi': 1024**3}
        for unit, multiplier in units.items():
            if mem_str.endswith(unit):
                return int(mem_str[:-len(unit)]) * multiplier
        return int(mem_str)
    
    async def get_cluster_state(self) -> Dict[str, Any]:
        """Get comprehensive cluster state with energy metrics"""
        start_time = time.time()
        
        # Parallel data collection
        prom_task = self._prom_batch(PROM_QUERIES)
        nodes_task = self._get_node_info()
        pods_task = self._get_pod_info()
        
        prom_data, node_info, pod_info = await asyncio.gather(
            prom_task, nodes_task, pods_task
        )
        
        # Process node metrics
        nodes = {}
        for name, info in node_info.items():
            # Extract metrics from batched Prometheus data
            node_metrics = prom_data.get('node_metrics', {})
            
            cpu_watts = node_metrics.get('kepler_node_cpu_watts', {}).get(name, 0)
            gpu_watts = prom_data.get('node_gpu_watts', {}).get(name, 0)
            dram_watts = prom_data.get('node_dram_watts', {}).get(name, 0)
            cpu_util = node_metrics.get('instance:node_cpu_utilisation:ratio5m', {}).get(name, 0)
            mem_util = node_metrics.get('instance:node_memory_utilisation:ratio', {}).get(name, 0)
            
            nodes[name] = {
                **info,
                'cpu_util': cpu_util,
                'mem_util': mem_util,
                'cpu_power_watts': cpu_watts,
                'gpu_power_watts': gpu_watts,
                'dram_power_watts': dram_watts,
                'total_power_watts': cpu_watts + gpu_watts + dram_watts,
                'power_efficiency': cpu_watts / (cpu_util + 0.01)  # Watts per % utilization
            }
        
        # Process pod metrics with energy data
        pods = {}
        pod_cpu_usage = prom_data.get('pod_metrics', {})
        pod_energy = prom_data.get('pod_energy', {})
        
        for uid, info in pod_info.items():
            pod_name = info['name']
            cpu_millis = pod_cpu_usage.get((pod_name,), 0)
            energy_watts = pod_energy.get((pod_name,), 0)
            
            pods[uid] = {
                **info,
                'cpu_millicores': cpu_millis,
                'energy_watts': energy_watts,
                'efficiency_score': energy_watts / (cpu_millis + 1)  # Energy per millicpu
            }
        
        # Cluster-wide metrics
        cluster_wide = {
            'kube_system_cpu_overhead': prom_data.get('system_overhead', {}).get((), 0),
            'total_nodes': len(nodes),
            'ready_nodes': sum(1 for n in nodes.values() if n.get('is_ready')),
            'total_pods': len(pods),
                        'total_power': sum(n['total_power_watts'] for n in nodes.values()),
            'total_cpu_watts': sum(n['cpu_power_watts'] for n in nodes.values()),
            'total_gpu_watts': sum(n['gpu_power_watts'] for n in nodes.values()),
            'total_dram_watts': sum(n['dram_power_watts'] for n in nodes.values()),
            'avg_efficiency': np.mean([n['power_efficiency'] for n in nodes.values() if n['cpu_util'] > 0.1])
        }
        
        # Compute trends
        self._update_trends(cluster_wide['total_power'])
        
        state = {
            'ts': time.time(),
            'nodes': nodes,
            'pods': pods,
            'cluster_wide': cluster_wide,
            'trends': self._compute_trends(),
            'collection_time_ms': (time.time() - start_time) * 1000
        }
        
        # Store in history
        self.state_history.append(state)
        
        return state
    
    async def _get_pod_info(self) -> Dict[str, Any]:
        """Get pod information efficiently"""
        pods = {}
        
        # Use field selector to reduce data transfer
        pod_list = await asyncio.to_thread(
            self.v1.list_pod_for_all_namespaces,
            field_selector="status.phase=Running",
            _preload_content=False
        )
        
        # Parse only essential fields
        import json
        pod_data = json.loads(pod_list.data)
        
        for item in pod_data['items']:
            metadata = item['metadata']
            spec = item['spec']
            status = item['status']
            
            pods[metadata['uid']] = {
                'name': metadata['name'],
                'namespace': metadata['namespace'],
                'node': spec.get('nodeName'),
                'phase': status.get('phase'),
                'containers': len(spec.get('containers', [])),
                'owner': self._get_owner_ref(metadata.get('ownerReferences', []))
            }
        
        return pods
    
    def _get_owner_ref(self, owner_refs: List[Dict]) -> Optional[str]:
        """Extract primary owner reference"""
        if not owner_refs:
            return None
        
        # Prioritize certain owner types
        priority_kinds = ['Deployment', 'StatefulSet', 'DaemonSet', 'Job']
        
        for kind in priority_kinds:
            for ref in owner_refs:
                if ref.get('kind') == kind:
                    return f"{kind}/{ref.get('name')}"
        
        # Return first owner if no priority match
        return f"{owner_refs[0].get('kind')}/{owner_refs[0].get('name')}" if owner_refs else None
    
    def _update_trends(self, current_power: float) -> None:
        """Update power consumption trends"""
        self.power_trends.append({
            'timestamp': time.time(),
            'power': current_power
        })
    
    def _compute_trends(self) -> Dict[str, float]:
        """Compute various trend metrics"""
        if len(self.power_trends) < 2:
            return {'power_trend': 0.0, 'volatility': 0.0}
        
        powers = [t['power'] for t in self.power_trends]
        times = [t['timestamp'] for t in self.power_trends]
        
                # Linear regression for trend
        if len(powers) >= 3:
            # Simple linear regression
            x = np.array(times) - times[0]
            y = np.array(powers)
            
            # Avoid division by zero
            if np.std(x) > 0:
                slope = np.cov(x, y)[0, 1] / np.var(x)
                power_trend = slope * 60  # Watts per minute
            else:
                power_trend = 0.0
            
            # Compute volatility
            volatility = np.std(powers) / (np.mean(powers) + 1e-6)
        else:
            power_trend = 0.0
            volatility = 0.0
        
        return {
            'power_trend': power_trend,
            'volatility': volatility,
            'min_power_30m': min(powers) if powers else 0.0,
            'max_power_30m': max(powers) if powers else 0.0
        }
    
    def to_vector(self, state: Dict[str, Any]) -> np.ndarray:
        """Convert state to optimized feature vector"""
        nodes = list(state['nodes'].values())
        pods = list(state['pods'].values())
        
        if not nodes:
            return np.zeros(20)  # Extended feature vector
        
        # Node-level features
        cpu_utils = [n['cpu_util'] for n in nodes]
        mem_utils = [n['mem_util'] for n in nodes]
        cpu_powers = [n['cpu_power_watts'] for n in nodes]
        gpu_powers = [n['gpu_power_watts'] for n in nodes]
        efficiencies = [n['power_efficiency'] for n in nodes if n['cpu_util'] > 0.1]
        
        # Pod distribution features
        pods_per_node = {}
        for pod in pods:
            node = pod.get('node')
            if node:
                pods_per_node[node] = pods_per_node.get(node, 0) + 1
        
        pod_distribution = list(pods_per_node.values()) if pods_per_node else [0]
        pod_imbalance = np.std(pod_distribution) / (np.mean(pod_distribution) + 1e-6)
        
        # Trend features
        trends = state.get('trends', {})
        
        # Construct feature vector
        features = [
            # Basic counts
            len(nodes),
            len(pods),
            state['cluster_wide']['ready_nodes'],
            
            # Power metrics
            state['cluster_wide']['total_power'],
            state['cluster_wide']['total_cpu_watts'],
            state['cluster_wide']['total_gpu_watts'],
            np.mean(cpu_powers),
            np.std(cpu_powers),
            
            # Utilization metrics
            np.mean(cpu_utils),
            np.max(cpu_utils),
            np.mean(mem_utils),
            np.max(mem_utils),
            
            # Efficiency metrics
            np.mean(efficiencies) if efficiencies else 0.0,
            np.min(efficiencies) if efficiencies else 0.0,
            
            # Distribution metrics
            pod_imbalance,
            np.max(pod_distribution) if pod_distribution else 0,
            
            # System overhead
            state['cluster_wide'].get('kube_system_cpu_overhead', 0.0),
            
            # Trends
            trends.get('power_trend', 0.0),
            trends.get('volatility', 0.0),
            
            # Collection performance
            state.get('collection_time_ms', 0.0) / 1000.0  # Normalized to seconds
        ]
        
        return np.array(features, dtype=np.float32)
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """Get cache performance statistics"""
        return {
            'hit_rate': self.cache.hit_rate,
            'hit_count': self.cache.hit_count,
                        'miss_count': self.cache.miss_count,
            'cache_size': len(self.cache.cache),
            'state_history_size': len(self.state_history)
        }
    
    async def close(self):
        """Clean up resources"""
        await self._http.close()
