# optimisation/hardware_actuator.py
import subprocess
import os
import logging
import time
import sys
import asyncio
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass
from kubernetes import client, config
from kubernetes.config.config_exception import ConfigException

# Enhanced governor configuration
@dataclass
class GovernorConfig:
    name: str
    power_save_potential: float  # 0-1 scale
    performance_impact: float    # 0-1 scale
    transition_time: float       # seconds

GOVERNORS = {
    "powersave": GovernorConfig("powersave", 0.9, 0.3, 1.0),
    "schedutil": GovernorConfig("schedutil", 0.5, 0.8, 0.5),
    "ondemand": GovernorConfig("ondemand", 0.6, 0.85, 0.5),
    "performance": GovernorConfig("performance", 0.0, 1.0, 0.1),
}

DEFAULT_GOVERNOR = os.getenv("DEFAULT_GOV", "schedutil")
CHECK_INTERVAL_S = int(os.getenv("TUNER_CHECK_INTERVAL", "15"))

# Configure structured logging
logging.basicConfig(
    stream=sys.stdout,
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)

class HardwareOptimizer:
    """Advanced hardware optimization with multiple tuning knobs"""
    
    def __init__(self, node_name: str):
        self.node_name = node_name
        self.current_governor = ""
        self.current_settings = {}
        self.performance_history = []
        
        # Available tuning methods
        self.tuning_methods = {
            "cpu_governor": self._tune_cpu_governor,
            "cpu_boost": self._tune_cpu_boost,
            "pcie_aspm": self._tune_pcie_aspm,
            "gpu_power": self._tune_gpu_power,
            "memory_bandwidth": self._tune_memory_bandwidth
        }
        
        # Check available features
        self.available_features = self._detect_features()
        logger.info(f"Available tuning features: {self.available_features}")
    
    def _detect_features(self) -> List[str]:
        """Detect available hardware tuning features"""
        features = []
        
        # CPU frequency scaling
        if os.path.exists("/sys/devices/system/cpu/cpu0/cpufreq"):
            features.append("cpu_governor")
        
        # Intel turbo boost
        if os.path.exists("/sys/devices/system/cpu/intel_pstate/no_turbo"):
            features.append("cpu_boost")
        
        # PCIe ASPM
        if os.path.exists("/sys/module/pcie_aspm/parameters/policy"):
            features.append("pcie_aspm")
        
        # NVIDIA GPU power
        if subprocess.run(["which", "nvidia-smi"], capture_output=True).returncode == 0:
            features.append("gpu_power")
        
        return features
    
    async def _tune_cpu_governor(self, target: str) -> Tuple[bool, float]:
        """Tune CPU frequency governor"""
        if target not in GOVERNORS:
            return False, 0.0
        
        try:
            # Get current governor
            result = subprocess.run(
                ["cpupower", "frequency-info", "-p"],
                capture_output=True, text=True, check=True
            )
            
            current = None
            for line in result.stdout.split('\n'):
                if 'governor' in line:
                    current = line.split('"')[1]
                    break
            
            if current == target:
                return True, 0.0
            
            # Set new governor
            subprocess.run(
                ["cpupower", "frequency-set", "-g", target],
                check=True, capture_output=True
            )
            
            # Calculate power save potential
            old_config = GOVERNORS.get(current, GOVERNORS[DEFAULT_GOVERNOR])
            new_config = GOVERNORS[target]
            power_delta = new_config.power_save_potential - old_config.power_save_potential
            
            logger.info(f"Changed CPU governor: {current} -> {target} (power delta: {power_delta:.2f})")
            return True, power_delta
            
        except Exception as e:
            logger.error(f"Failed to tune CPU governor: {e}")
            return False, 0.0
    
    async def _tune_cpu_boost(self, target: str) -> Tuple[bool, float]:
        """Control Intel Turbo Boost"""
        try:
            turbo_path = "/sys/devices/system/cpu/intel_pstate/no_turbo"
            
            # Read current state
            with open(turbo_path, 'r') as f:
                current = f.read().strip()
            
            # Set new state (0 = turbo enabled, 1 = turbo disabled)
            new_value = "1" if target == "disable" else "0"
            
            if current == new_value:
                return True, 0.0
            
            with open(turbo_path, 'w') as f:
                f.write(new_value)
            
            # Turbo boost typically adds 10-20% power consumption
            power_delta = 0.15 if new_value == "1" else -0.15
            
            logger.info(f"Turbo Boost {'disabled' if new_value == '1' else 'enabled'} (power delta: {power_delta:.2f})")
            return True, power_delta
            
        except Exception as e:
            logger.error(f"Failed to tune CPU boost: {e}")
            return False, 0.0
    
    async def _tune_pcie_aspm(self, target: str) -> Tuple[bool, float]:
        """Tune PCIe Active State Power Management"""
        try:
            aspm_path = "/sys/module/pcie_aspm/parameters/policy"
            
            # Read current policy
            with open(aspm_path, 'r') as f:
                current = f.read().strip()
            
            # ASPM policies and their power save potential
            aspm_policies = {
                "default": 0.0,
                "performance": -0.05,
                "powersave": 0.08,
                "powersupersave": 0.12
            }
            
            if target not in aspm_policies:
                return False, 0.0
            
            # Set new policy
            subprocess.run(
                ["echo", target, ">", aspm_path],
                shell=True, check=True
            )
            
            # Calculate power delta
            current_policy = current.split('[')[1].split(']')[0] if '[' in current else "default"
            power_delta = aspm_policies[target] - aspm_policies.get(current_policy, 0)
            
            logger.info(f"PCIe ASPM policy: {current_policy} -> {target} (power delta: {power_delta:.2f})")
            return True, power_delta
            
        except Exception as e:
            logger.error(f"Failed to tune PCIe ASPM: {e}")
            return False, 0.0
    
    async def _tune_gpu_power(self, target: str) -> Tuple[bool, float]:
        """Tune GPU power limits"""
        try:
            # Get current power limit
            result = subprocess.run(
                ["nvidia-smi", "-q", "-d", "POWER"],
                capture_output=True, text=True, check=True
            )
            
            current_limit = None
            for line in result.stdout.split('\n'):
                if "Power Limit" in line and "W" in line:
                    current_limit = float(line.split(':')[1].strip().split()[0])
                    break
            
            if not current_limit:
                return False, 0.0
            
            # Calculate new limit based on target
            target_multipliers = {
                "max_performance": 1.0,
                "balanced": 0.8,
                "power_save": 0.6
            }
            
            multiplier = target_multipliers.get(target, 0.8)
            new_limit = int(current_limit * multiplier)
            
            # Set new power limit
            subprocess.run(
                ["nvidia-smi", "-pl", str(new_limit)],
                check=True, capture_output=True
            )
            
            power_delta = (current_limit - new_limit) / current_limit
            
            logger.info(f"GPU power limit: {current_limit}W -> {new_limit}W (power delta: {power_delta:.2f})")
            return True, power_delta
            
        except Exception as e:
            logger.error(f"Failed to tune GPU power: {e}")
            return False, 0.0
    
    async def _tune_memory_bandwidth(self, target: str) -> Tuple[bool, float]:
        """Tune memory controller settings"""
        # This is highly platform-specific
        # Example implementation for systems with configurable memory controller
        logger.info("Memory bandwidth tuning not implemented for this platform")
        return False, 0.0
    
    async def apply_optimization_profile(self, profile: str) -> Dict[str, float]:
        """Apply a complete optimization profile"""
        profiles = {
            "aggressive_power_save": {
                "cpu_governor": "powersave",
                "cpu_boost": "disable",
                "pcie_aspm": "powersupersave",
                "gpu_power": "power_save"
            },
            "balanced": {
                "cpu_governor": "schedutil",
                "cpu_boost": "enable",
                "pcie_aspm": "powersave",
                "gpu_power": "balanced"
            },
            "performance": {
                "cpu_governor": "performance",
                "cpu_boost": "enable",
                "pcie_aspm": "performance",
                "gpu_power": "max_performance"
            }
        }
        
        if profile not in profiles:
            logger.error(f"Unknown profile: {profile}")
            return {}
        
        profile_settings = profiles[profile]
        results = {}
        total_power_delta = 0.0
        
        logger.info(f"Applying optimization profile: {profile}")
        
        for feature, target in profile_settings.items():
            if feature in self.available_features and feature in self.tuning_methods:
                success, power_delta = await self.tuning_methods[feature](target)
                results[feature] = power_delta
                if success:
                    total_power_delta += power_delta
        
        logger.info(f"Profile {profile} applied. Total power delta: {total_power_delta:.2f}")
        return results

async def watch_node_and_optimize():
    """Main loop for hardware optimization"""
    try:
        config.load_incluster_config()
    except ConfigException:
        config.load_kube_config()
    
    v1 = client.CoreV1Api()
    node_name = os.getenv("NODE_NAME")
    
    if not node_name:
        logger.critical("NODE_NAME environment variable not set")
        return
    
    optimizer = HardwareOptimizer(node_name)
    logger.info(f"Hardware optimizer starting on node: {node_name}")
    
    current_profile = "balanced"
    
    while True:
        try:
            # Read node labels
            node = v1.read_node(name=node_name)
            labels = node.metadata.labels or {}
            
            # Check for optimization directives
            tune_label = labels.get("optimiser/tune", "")
            profile_label = labels.get("optimiser/profile", "balanced")
            
            # Apply profile if changed
            if profile_label != current_profile:
                logger.info(f"Profile change detected: {current_profile} -> {profile_label}")
                await optimizer.apply_optimization_profile(profile_label)
                current_profile = profile_label
            
            # Handle specific tuning requests
            elif tune_label:
                if tune_label == "cpusave":
                    await optimizer._tune_cpu_governor("powersave")
                elif tune_label == "reset":
                    await optimizer.apply_optimization_profile("balanced")
            
        except client.ApiException as e:
            logger.error(f"Kubernetes API error: {e.reason}")
        except Exception as e:
            logger.error(f"Unexpected error: {e}", exc_info=True)
        
        await asyncio.sleep(CHECK_INTERVAL_S)

if __name__ == "__main__":
    asyncio.run(watch_node_and_optimize())
