#!/usr/bin/env python3
"""Collect read-only staging inventory and identify one eligible recovery target."""
import argparse
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import re
import subprocess
import sys
import time


LABELS = {"app.kubernetes.io/name": "howl2go",
          "app.kubernetes.io/component": "backend"}
SELECTOR = ",".join(f"{key}={value}" for key, value in LABELS.items())


class PlanError(ValueError):
    """Invalid or incomplete inventory; no executable plan may be inferred."""


def require(condition, message):
    if not condition:
        raise PlanError(message)


def context_name(value):
    require(isinstance(value, str) and
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@-]{0,252}", value),
            "An explicit, valid context name is required")
    return value


def controller(obj, kind, uid):
    owners = [owner for owner in obj["metadata"].get("ownerReferences", [])
              if owner.get("controller") is True]
    return len(owners) == 1 and owners[0].get("kind") == kind and owners[0].get("uid") == uid


def app_container(spec, component):
    containers = spec["containers"]
    require(len(containers) == 1 and containers[0]["name"] == component,
            "Expected exactly one application container")
    return containers[0]


def build_plan(context, objects, *, component="backend"):
    """Validate a collected snapshot without retaining environment or Secret data."""
    context_name(context)
    try:
        require(component in ("backend", "frontend"), "Unsupported application component")
        return _build_plan(context, objects, component)
    except (KeyError, TypeError, AttributeError, IndexError) as error:
        raise PlanError("Incomplete or malformed Kubernetes inventory") from error


def _build_plan(context, objects, component):
    labels = {**LABELS, "app.kubernetes.io/component": component}
    port = 4000 if component == "backend" else 3000
    require(isinstance(objects, list), "Inventory must be a resource list")
    groups = {kind: [] for kind in ("Deployment", "Service", "ReplicaSet", "Pod", "EndpointSlice")}
    for obj in objects:
        meta = obj["metadata"]
        require(obj["kind"] in groups and meta["namespace"] == "staging" and
                not meta.get("deletionTimestamp"), "Unexpected namespace, kind or terminating object")
        require(all(isinstance(meta.get(key), str) and meta[key]
                    for key in ("name", "uid", "resourceVersion")), "Missing resource identity")
        groups[obj["kind"]].append(obj)
    require(len(groups["Deployment"]) == len(groups["Service"]) == 1,
            "Expected one application Deployment and Service")
    deployment, service = groups["Deployment"][0], groups["Service"][0]
    require(deployment["metadata"]["name"] == service["metadata"]["name"] == component,
            "Only the selected staging component is supported")
    spec, status = deployment["spec"], deployment["status"]
    generation = deployment["metadata"]["generation"]
    require(type(generation) is int and generation > 0 and status["observedGeneration"] == generation,
            "Deployment generation has not been observed")
    require(spec["replicas"] == 2 and all(status.get(key) == 2 for key in
            ("replicas", "updatedReplicas", "readyReplicas", "availableReplicas")) and
            status.get("unavailableReplicas", 0) == 0, "Require a complete two-replica rollout")
    require(spec["selector"] == {"matchLabels": labels} and service["spec"]["selector"] == labels,
            "Unexpected Deployment or Service selector")
    require(service["spec"].get("type", "ClusterIP") == "ClusterIP" and
            service["spec"].get("publishNotReadyAddresses", False) is False,
            "Require ready-only ClusterIP routing")
    require(isinstance(service["spec"]["clusterIP"], str), "Service ClusterIP must be an address")
    try:
        ipaddress.ip_address(service["spec"]["clusterIP"])
    except ValueError as error:
        raise PlanError("Service must have an assigned ClusterIP") from error
    ports = service["spec"]["ports"]
    require(len(ports) == 1 and ports[0]["port"] == port and
            ports[0]["targetPort"] == "http" and ports[0].get("protocol", "TCP") == "TCP",
            "Unexpected application Service port")
    template = spec["template"]
    expected = app_container(template["spec"], component)
    version = template["metadata"]["labels"]["version"]
    require(isinstance(version, str) and version, "Application version label is required")
    require(any(p.get("name") == "http" and p.get("containerPort") == port
                for p in expected["ports"]), "Unexpected application container port")
    replicasets = {rs["metadata"]["uid"]: rs for rs in groups["ReplicaSet"]}
    require(len(groups["Pod"]) == 2, "Require exactly two application pods")
    pods, owners, pod_ips = [], set(), {}
    for pod in groups["Pod"]:
        meta, pod_status = pod["metadata"], pod["status"]
        require(all(meta["labels"].get(key) == value for key, value in labels.items()) and
                meta["labels"].get("version") == version, "Pod labels do not match the selected application")
        owner = next((rs for uid, rs in replicasets.items() if controller(pod, "ReplicaSet", uid)), None)
        require(owner is not None and controller(owner, "Deployment", deployment["metadata"]["uid"]),
                "Pod ownership does not resolve to the selected application Deployment")
        owners.add(owner["metadata"]["uid"])
        require(pod_status["phase"] == "Running" and any(
            c.get("type") == "Ready" and c.get("status") == "True" for c in pod_status["conditions"]),
            "Application pod is not ready")
        container = app_container(pod["spec"], component)
        require(container["image"] == expected["image"] and
                container.get("resources", {}) == expected.get("resources", {}),
                "Application image or resources differ from the Deployment template")
        states = pod_status["containerStatuses"]
        require(len(states) == 1 and states[0]["name"] == component and
                states[0].get("ready") is True and isinstance(states[0]["state"].get("running"), dict),
                "Application container is not running and ready")
        state = states[0]
        require(isinstance(state.get("imageID"), str) and state["imageID"] and
                type(state.get("restartCount")) is int and state["restartCount"] >= 0,
                "Missing image identity or restart evidence")
        pod_ips[meta["uid"]] = {p["ip"] for p in pod_status["podIPs"]}
        pods.append({"name": meta["name"], "uid": meta["uid"],
                     "resource_version": meta["resourceVersion"], "image_id": state["imageID"],
                     "restarts": state["restartCount"], "node": pod["spec"]["nodeName"]})
    require(len(owners) == 1 and len(pod_ips) == len({p["name"] for p in pods}) == 2 and
            len({p["image_id"] for p in pods}) == 1,
            "Application pods must have distinct UIDs and the same ReplicaSet and image ID")
    endpoints = set()
    for endpoint_slice in groups["EndpointSlice"]:
        require(endpoint_slice["metadata"]["labels"].get("kubernetes.io/service-name") == component and
                controller(endpoint_slice, "Service", service["metadata"]["uid"]),
                "EndpointSlice does not belong to the selected application Service")
        require(any(p.get("port") == port and p.get("protocol", "TCP") == "TCP"
                    for p in endpoint_slice["ports"]), "Unexpected endpoint port")
        for endpoint in endpoint_slice["endpoints"]:
            ref, conditions = endpoint["targetRef"], endpoint["conditions"]
            require(ref["kind"] == "Pod" and ref["namespace"] == "staging" and
                    ref["uid"] in pod_ips and conditions.get("ready") is True and
                    conditions.get("terminating", False) is False, "Stale or unready application endpoint")
            require(bool(endpoint["addresses"]) and set(endpoint["addresses"]) <= pod_ips[ref["uid"]],
                    "Endpoint addresses do not match their pod")
            endpoints.add(ref["uid"])
    require(endpoints == set(pod_ips), "Service must route to both validated pod UIDs")
    pods.sort(key=lambda pod: pod["name"])
    plan = {"schema_version": 1, "context": context, "namespace": "staging",
            "execution_allowed": False, "scope": "target-inventory-only",
            "deployment": {"name": component, "uid": deployment["metadata"]["uid"],
                           "generation": generation, "resource_version": deployment["metadata"]["resourceVersion"]},
            "service": {"name": component, "uid": service["metadata"]["uid"], "port": port},
            "image": expected["image"], "version": version, "pods": pods,
            "target": {"name": pods[0]["name"], "uid": pods[0]["uid"]},
            "not_checked": ["database identity", "API health", "baseline compatibility",
                            "traffic and monitoring", "cleanup readiness"]}
    plan["fingerprint"] = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    return plan


def collect(context, *, deadline=None, clock=time.monotonic, component="backend"):
    context_name(context)
    require(component in ("backend", "frontend"), "Unsupported application component")
    selector = ",".join(f"{key}={value}" for key, value in {**LABELS, "app.kubernetes.io/component": component}.items())
    queries = [(f"deployment/{component}", f"service/{component}"),
               ("replicasets,pods", "-l", selector),
               ("endpointslices", "-l", f"kubernetes.io/service-name={component}")]
    objects = []
    for query in queries:
        remaining = float("inf") if deadline is None else deadline - clock()
        require(remaining >= 0.001, "Staging inventory deadline exceeded")
        request_timeout = "10s" if deadline is None else f"{min(10, remaining):.6f}s"
        command = ["kubectl", "--context", context, "--namespace", "staging",
                   f"--request-timeout={request_timeout}", "get", *query, "-o", "json"]
        try:
            result = subprocess.run(command, capture_output=True, text=True, check=True,
                                    timeout=min(20, remaining))
            require(deadline is None or clock() <= deadline, "Staging inventory deadline exceeded")
            data = json.loads(result.stdout)
            require(isinstance(data, dict) and data.get("kind") in ("List", "EndpointSliceList") and
                    isinstance(data.get("items"), list), "kubectl returned an invalid resource list")
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            # Authentication plugins may include credentials in stderr or exception details.
            raise PlanError("Could not collect complete staging inventory") from error
        objects.extend(data["items"])
    return objects


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True, help="Confirmed staging Kubernetes context")
    args = parser.parse_args(argv)
    try:
        started = datetime.now(timezone.utc).isoformat()
        plan = build_plan(args.context, collect(args.context))
        plan["snapshot_started_at"] = started
        plan["snapshot_finished_at"] = datetime.now(timezone.utc).isoformat()
    except PlanError as error:
        print(f"Cannot plan pod recovery: {error}", file=sys.stderr)
        return 1
    print(json.dumps(plan, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
