# File: optimiser/software_actuator.py
from kubernetes import client
from kubernetes.client.rest import ApiException

class SoftwareActuator:
    """Handles software-level actions within the Kubernetes cluster."""
    def __init__(self, api_client):
        self.v1 = client.CoreV1Api(api_client)
        self.apps_v1 = client.AppsV1Api(api_client)

    def evict_pod(self, pod_name: str, namespace: str) -> bool:
        """Evicts a pod to allow it to be rescheduled."""
        try:
            eviction = client.V1Eviction(
                metadata=client.V1ObjectMeta(name=pod_name, namespace=namespace),
                delete_options=client.V1DeleteOptions(grace_period_seconds=30)
            )
            self.v1.create_namespaced_pod_eviction(pod_name, namespace, eviction)
            print(f"INFO: Eviction request sent for pod {namespace}/{pod_name}")
            return True
        except ApiException as e:
            if e.status != 404: # Ignore "not found" errors
                print(f"ERROR: Failed to evict pod {namespace}/{pod_name}: {e.reason}")
            return False

    def right_size_workload(self, target_deployment: str, namespace: str) -> bool:
        """
        Applies an annotation to a deployment to suggest right-sizing.
        In a real production system, another controller (like a VPA) could act on this.
        """
        try:
            body = {
                "metadata": {
                    "annotations": {
                        "optimizer.aialpha.dev/right-size-recommendation": "true",
                        "optimizer.aialpha.dev/last-update-timestamp": str(int(time.time()))
                    }
                }
            }
            self.apps_v1.patch_namespaced_deployment(target_deployment, namespace, body)
            print(f"INFO: Applied right-sizing annotation to deployment {namespace}/{target_deployment}")
            return True
        except ApiException as e:
            print(f"ERROR: Failed to annotate deployment {namespace}/{target_deployment}: {e.reason}")
            return False
