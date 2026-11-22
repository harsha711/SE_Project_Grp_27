#!/usr/bin/env python3
"""Replace one validated staging backend pod under bounded authenticated traffic."""
from datetime import datetime, timezone
import http.cookiejar
from functools import partial
import json
import math
import os
from pathlib import Path
import re
import signal
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/resilience"))
from plan_pod_recovery import PlanError, build_plan, collect, context_name, controller

sys.path.insert(0, str(Path(__file__).resolve().parent))
from staging_common import identity, service_url, NoRedirect
from staging_sli import (
    client_measurement,
    iso,
    policy,
    Prometheus,
    assess_window,
    start_load,
    stop_load,
)

TRAFFIC_SECONDS, RECOVERY_SECONDS, STABLE_SECONDS = 300, 180, 30
WARMUP_SECONDS, POLL_SECONDS, CLEANUP_SECONDS = 30, 2, 210
CANCELLED = False


class Refusal(ValueError):
    pass


def need(value, code):
    if not value:
        raise Refusal(code)


class Traffic:
    """Drain private k6 JSON points; retain only aggregate outcomes and operation counts."""

    def __init__(self, path, labels, now=time.time):
        self.path, self.labels, self.now = path, labels, now
        self.offset, self.pending = 0, b""
        self.requests = self.failures = self.dropped = 0
        self.operations = dict.fromkeys(("cart", "login", "profile"), 0)
        self.last = self.first = None

    def drain(self):
        if not self.path.exists():
            return
        size = self.path.stat().st_size
        need(self.offset <= size <= 32 * 1024 * 1024, "traffic_stream_invalid")
        with self.path.open("rb") as stream:
            stream.seek(self.offset)
            raw = stream.read(1024 * 1024)
            self.offset += len(raw)
        self.pending += raw
        need(len(self.pending) <= 2 * 1024 * 1024, "traffic_stream_invalid")
        lines = self.pending.split(b"\n")
        self.pending = lines.pop()
        for line in lines:
            need(len(line) <= 32768, "traffic_stream_invalid")
            point = json.loads(line)
            metric = point.get("metric")
            if point.get("type") != "Point" or metric not in (
                "release_error_ratio",
                "release_requests",
                "dropped_iterations",
            ):
                continue
            data = point["data"]
            value = data["value"]
            tags = data["tags"]
            need(
                all(tags.get(k) == v for k, v in self.labels.items()),
                "traffic_stream_scope_changed",
            )
            need(
                type(value) in (int, float)
                and math.isfinite(value)
                and value in (0, 1),
                "traffic_stream_invalid",
            )
            at = datetime.fromisoformat(data["time"].replace("Z", "+00:00")).timestamp()
            need(math.isfinite(at) and at <= self.now() + 1, "traffic_stream_invalid")
            if metric == "release_error_ratio":
                self.requests += 1
                self.failures += int(value)
                self.first = at if self.first is None else min(self.first, at)
                self.last = at if self.last is None else max(self.last, at)
            elif metric == "release_requests":
                need(
                    tags.get("operation") in self.operations and value == 1,
                    "traffic_stream_invalid",
                )
                self.operations[tags["operation"]] += 1
            else:
                self.dropped += int(value)

    def state(self):
        self.drain()
        need(
            self.last is not None and 0 <= self.now() - self.last <= 5, "traffic_stale"
        )
        return {
            "requests": self.requests,
            "failures": self.failures,
            "dropped": self.dropped,
            "operations": dict(self.operations),
        }


class Cluster:
    def __init__(self, context, clock=time.monotonic):
        self.context, self.clock = context_name(context), clock
        self.cluster_uid = None

    def raw(self, verb, path, deadline, body=None):
        remaining = deadline - self.clock()
        need(remaining > 0, "operation_deadline")
        command = [
            "kubectl",
            "--context",
            self.context,
            "--namespace",
            "staging",
            f"--request-timeout={min(5, remaining):.6f}s",
            verb,
            "--raw",
            path,
        ]
        if body is not None:
            command += ["-f", "-"]
        try:
            result = subprocess.run(
                command,
                input=None if body is None else json.dumps(body),
                capture_output=True,
                text=True,
                check=True,
                timeout=min(10, remaining),
            )
            need(
                self.clock() <= deadline and len(result.stdout) <= 1048576,
                "operation_deadline",
            )
            return json.loads(result.stdout)
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
            if (
                isinstance(error, subprocess.CalledProcessError)
                and verb == "create"
                and path == "/api/v1/namespaces/staging/configmaps"
                and "(AlreadyExists)" in (error.stderr or "")
            ):
                raise Refusal("lock_held") from error
            raise Refusal("kubernetes_request_failed") from error

    def check_cluster(self, deadline):
        uid = self.raw("get", "/api/v1/namespaces/kube-system", deadline)["metadata"][
            "uid"
        ]
        need(self.cluster_uid in (None, uid), "cluster_changed")
        self.cluster_uid = uid

    def snapshot(self, deadline):
        self.check_cluster(deadline)
        return collect(self.context, deadline=deadline, clock=self.clock)

    def service(self, name, namespace, deadline):
        return self.raw(
            "get", f"/api/v1/namespaces/{namespace}/services/{name}", deadline
        )

    def acquire(self, nonce, plan, deadline):
        body = {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": "backend-pod-recovery-lock",
                "namespace": "staging",
                "labels": {
                    "app.kubernetes.io/name": "howl2go",
                    "app.kubernetes.io/component": "backend",
                },
                "ownerReferences": [
                    {
                        "apiVersion": "apps/v1",
                        "kind": "Deployment",
                        "name": "backend",
                        "uid": plan["deployment"]["uid"],
                    }
                ],
            },
            "data": {
                "owner": nonce,
                "version": plan["version"],
                "cluster_uid": self.cluster_uid,
            },
        }
        lock = self.raw(
            "create", "/api/v1/namespaces/staging/configmaps", deadline, body
        )
        need(lock["data"]["owner"] == nonce, "lock_unconfirmed")
        return lock["metadata"]["uid"]

    def release(self, nonce, uid, deadline):
        path = "/api/v1/namespaces/staging/configmaps/backend-pod-recovery-lock"
        lock = self.raw("get", path, deadline)
        need(
            lock["metadata"]["uid"] == uid and lock["data"]["owner"] == nonce,
            "lock_owner_changed",
        )
        self.raw("delete", path, deadline, {"preconditions": {"uid": uid}})

    def delete(self, target, deadline):
        need(
            re.fullmatch(r"[a-z0-9]([-a-z0-9.]*[a-z0-9])?", target["name"])
            and target["uid"],
            "invalid_target",
        )
        self.check_cluster(deadline)
        result = self.raw(
            "delete",
            "/api/v1/namespaces/staging/pods/" + target["name"],
            deadline,
            {
                "preconditions": {
                    "uid": target["uid"],
                    "resourceVersion": target["resource_version"],
                }
            },
        )
        need(
            (result.get("kind") == "Pod" and result["metadata"]["uid"] == target["uid"])
            or (
                result.get("kind") == "Status"
                and result.get("status") == "Success"
                and result.get("details", {}).get("uid") in (None, target["uid"])
            ),
            "delete_unconfirmed",
        )


def binding(plan):
    return {key: plan[key] for key in ("namespace", "image", "version")} | {
        "deployment": {
            key: plan["deployment"][key] for key in ("name", "uid", "generation")
        },
        "service": plan["service"],
        "pods": [
            {key: p[key] for key in ("name", "uid", "image_id", "restarts", "node")}
            for p in plan["pods"]
        ],
    }


def invariants(before, current, plan):
    """Preserve the existing Deployment/Service and unaffected replica throughout deletion."""
    for kind in ("Deployment", "Service"):
        original = next(o for o in before if o["kind"] == kind)
        matches = [o for o in current if o["kind"] == kind]
        need(
            len(matches) == 1
            and matches[0]["metadata"]["namespace"] == "staging"
            and matches[0]["metadata"]["uid"] == original["metadata"]["uid"]
            and not matches[0]["metadata"].get("deletionTimestamp")
            and matches[0]["spec"] == original["spec"],
            "configuration_changed",
        )
        if kind == "Deployment":
            need(
                matches[0]["metadata"]["generation"]
                == original["metadata"]["generation"],
                "configuration_changed",
            )
    survivor = next(p for p in plan["pods"] if p["uid"] != plan["target"]["uid"])
    pods = [o for o in current if o["kind"] == "Pod"]
    matches = [p for p in pods if p["metadata"]["uid"] == survivor["uid"]]
    need(len(matches) == 1 and len(pods) <= 3, "survivor_changed")
    pod = matches[0]
    original = next(
        o
        for o in before
        if o["kind"] == "Pod" and o["metadata"]["uid"] == survivor["uid"]
    )
    state = pod["status"]["containerStatuses"][0]
    need(
        not pod["metadata"].get("deletionTimestamp")
        and state.get("ready") is True
        and any(
            c.get("type") == "Ready" and c.get("status") == "True"
            for c in pod["status"]["conditions"]
        )
        and state["imageID"] == survivor["image_id"]
        and state["restartCount"] == survivor["restarts"]
        and pod["spec"] == original["spec"]
        and pod["metadata"]["labels"] == original["metadata"]["labels"]
        and pod["metadata"].get("ownerReferences")
        == original["metadata"].get("ownerReferences"),
        "survivor_changed",
    )
    owner = next(
        o["uid"]
        for o in original["metadata"]["ownerReferences"]
        if o.get("controller") is True
    )
    need(
        all(
            p["metadata"]["namespace"] == "staging"
            and controller(p, "ReplicaSet", owner)
            for p in pods
        ),
        "owner_changed",
    )
    need(
        all(
            not s.get("imageID") or s["imageID"] == survivor["image_id"]
            for p in pods
            for s in p["status"].get("containerStatuses", [])
        ),
        "image_changed",
    )
    service = next(o for o in before if o["kind"] == "Service")
    ips = {entry["ip"] for entry in pod["status"]["podIPs"]}
    ready = {
        ep.get("targetRef", {}).get("uid")
        for o in current
        if o["kind"] == "EndpointSlice"
        and o["metadata"]["namespace"] == "staging"
        and controller(o, "Service", service["metadata"]["uid"])
        for ep in o["endpoints"]
        if ep.get("conditions", {}).get("ready") is True
        and ep.get("conditions", {}).get("terminating", False) is False
        and ep.get("targetRef", {}).get("namespace") == "staging"
        and ep.get("targetRef", {}).get("kind") == "Pod"
        and ep.get("addresses")
        and set(ep["addresses"]) <= ips
    }
    need(survivor["uid"] in ready, "survivor_endpoint_missing")


def candidate(before, current, plan, allow_original=False):
    invariants(before, current, plan)
    try:
        result = build_plan(plan["context"], current)
    except PlanError:
        return None
    uids = {p["uid"] for p in result["pods"]}
    if not allow_original and plan["target"]["uid"] in uids:
        return None
    need(
        result["version"] == plan["version"] and result["image"] == plan["image"],
        "candidate_changed",
    )
    return result


def functional_probe(
    url, env, version, deadline, clock=time.monotonic, sleep=time.sleep, *, opener=None
):
    """Verify authenticated behavior without seeding accounts or destructive data operations."""
    opener = opener or urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        NoRedirect(),
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
    )

    def request(path, payload=None, token=None):
        need(clock() < deadline, "cleanup_deadline")
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(
            url + path,
            headers=headers,
            data=None if payload is None else json.dumps(payload).encode(),
        )
        with opener.open(req, timeout=min(2, deadline - clock())) as response:
            need(response.status == 200, "functional_probe_failed")
            raw = response.read(1048577)
        need(len(raw) <= 1048576, "functional_probe_failed")
        value = json.loads(raw)
        sleep(min(1, max(0, deadline - clock())))
        return value

    need(
        request("/api/health/ready").get("status") == "ready", "functional_probe_failed"
    )
    need(request("/api/health").get("version") == version, "functional_probe_failed")
    login = request(
        "/api/users/login",
        {"email": env["TEST_EMAIL"], "password": env["TEST_PASSWORD"]},
    )
    data = login["data"]
    token, user = data["accessToken"], data["user"]
    need(
        login.get("success") is True
        and isinstance(token, str)
        and token
        and user["email"] == env["TEST_EMAIL"]
        and isinstance(user["id"], str)
        and user["id"],
        "functional_probe_failed",
    )
    cart = request("/api/cart", token=token)
    profile = request("/api/users/profile", token=token)
    need(
        cart.get("success") is True
        and cart["data"]["cart"]["userId"] == user["id"]
        and isinstance(cart["data"]["cart"]["items"], list)
        and profile.get("success") is True
        and profile["data"]["user"]["id"] == user["id"]
        and profile["data"]["user"]["email"] == env["TEST_EMAIL"],
        "functional_probe_failed",
    )
    value = cart["data"]["cart"]
    need(
        isinstance(value.get("id"), str)
        and value["id"]
        and type(value.get("totalPrice")) in (int, float)
        and math.isfinite(value["totalPrice"])
        and profile["data"]["user"].get("isActive") is True,
        "functional_probe_failed",
    )
    return {
        "user_id": user["id"],
        "cart_id": value["id"],
        "items": len(value["items"]),
        "total_price": value["totalPrice"],
    }


def cancelled():
    need(not CANCELLED, "interrupted")


def execute(
    env,
    *,
    client=None,
    start=start_load,
    stop=stop_load,
    probe=functional_probe,
    clock=time.monotonic,
    now=time.time,
    sleep=time.sleep,
    ledger_factory=Traffic,
):
    labels = identity(env, "backend-pod-recovery")
    context = context_name(env.get("KUBE_CONTEXT"))
    need(
        env.get("TARGET_ENV") == "staging"
        and env.get("KUBE_NAMESPACE", "staging") == "staging",
        "explicit_staging_required",
    )
    need(env.get("TEST_EMAIL") and env.get("TEST_PASSWORD"), "test_account_required")
    limits = policy((ROOT / "monitoring/slo-thresholds.conf").read_text())
    need(limits["WINDOW_SECONDS"] == TRAFFIC_SECONDS, "unsupported_traffic_window")
    directory = (
        ROOT / "artifacts/release-checks" / labels["run_id"] / "backend-pod-recovery"
    )
    directory.mkdir(parents=True, exist_ok=False)
    report = dict(
        schema_version=1,
        **labels,
        passed=False,
        reason="incomplete",
        client=None,
        server=None,
        delete_attempted=False,
        delete_confirmed=False,
        cleanup={"verified": False},
        observations=[],
        limits={
            "traffic_seconds": TRAFFIC_SECONDS,
            "requests_per_second": 5,
            "recovery_seconds": RECOVERY_SECONDS,
            "stable_seconds": STABLE_SECONDS,
        },
    )
    client = client or Cluster(context, clock)
    if probe is functional_probe:
        # Carts are session-owned: cleanup must verify the same session, not create another cart.
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            NoRedirect(),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        )
        probe = partial(functional_probe, opener=opener)
    nonce, lock, child, before, plan = uuid.uuid4().hex, None, None, None, None
    ledger = None
    temporary = None
    stable_accepted = False
    functional_before = None
    began, began_wall = clock(), now()
    fault = ready_at = functional_at = None
    ready_counts = stable_identity = fault_counts = None
    end_wall = began_wall

    def save():
        report.update(started_at=iso(began_wall), ended_at=iso(now()))
        temp = directory / "report.tmp"
        temp.write_text(json.dumps(report, indent=2) + "\n")
        temp.replace(directory / "report.json")

    try:
        cancelled()
        before = client.snapshot(clock() + 20)
        plan = build_plan(context, before)
        need(
            plan["version"] == labels["version"]
            and plan["image"].rsplit(":", 1)[-1] == labels["version"],
            "candidate_changed",
        )
        backend = service_url(
            next(o for o in before if o["kind"] == "Service"), 4000, "staging"
        )
        prom = service_url(
            client.service(
                "monitoring-kube-prometheus-prometheus", "monitoring", clock() + 10
            ),
            9090,
            "monitoring",
        )
        functional_before = probe(
            backend, env, labels["version"], clock() + 20, clock, sleep
        )
        report["plan"] = plan
        report["cluster_uid"] = client.cluster_uid
        save()
        cancelled()
        report["lock_claim"] = nonce
        report["lock_attempted"] = True
        save()
        lock = client.acquire(nonce, plan, clock() + 10)
        report["lock_uid"] = lock
        save()
        temporary = tempfile.mkdtemp(prefix="howl2go-recovery-")
        config = dict(
            **labels,
            backend_url=backend,
            prometheus_url=prom,
            seconds=TRAFFIC_SECONDS,
            limits=limits,
        )
        began_wall = now()
        child = start(
            config, env, directory, points_path=Path(temporary) / "points.jsonl"
        )
        ledger = ledger_factory(Path(temporary) / "points.jsonl", labels, now)
        traffic_deadline = clock() + TRAFFIC_SECONDS + 60
        while child.poll() is None:
            cancelled()
            need(clock() < traffic_deadline, "traffic_deadline")
            ledger.drain()
            if ledger.first is None:
                sleep(POLL_SECONDS)
                continue
            traffic = ledger.state()
            current = client.snapshot(min(clock() + 15, traffic_deadline))
            if fault is None:
                fresh = build_plan(context, current)
                need(binding(fresh) == binding(plan), "target_changed")
                need(
                    traffic["failures"] == traffic["dropped"] == 0, "unhealthy_control"
                )
                if now() - ledger.first < WARMUP_SECONDS:
                    sleep(POLL_SECONDS)
                    continue
                traffic = ledger.state()
                need(
                    child.poll() is None
                    and traffic["failures"] == traffic["dropped"] == 0,
                    "unhealthy_control",
                )
                need(
                    all(traffic["operations"].values()) and traffic["requests"] >= 100,
                    "unhealthy_control",
                )
                cancelled()
                fault_counts = traffic
                fault = clock()
                target = next(
                    p for p in fresh["pods"] if p["uid"] == plan["target"]["uid"]
                )
                report.update(delete_attempted=True, delete_requested_at=now())
                save()
                client.delete(target, fault + 10)
                report.update(delete_confirmed=True, fault_at=now())
                save()
            else:
                recovered = candidate(before, current, plan)
                identity_now = (
                    None
                    if recovered is None
                    else sorted((p["uid"], p["restarts"]) for p in recovered["pods"])
                )
                # Once the agreed stable window passes, later errors belong to the SLO budget.
                if not stable_accepted:
                    if recovered is None or (
                        stable_identity is not None and identity_now != stable_identity
                    ):
                        ready_at = functional_at = ready_counts = None
                    elif ready_at is None:
                        ready_at, ready_counts, stable_identity = (
                            clock(),
                            traffic,
                            identity_now,
                        )
                    if ready_at is not None:
                        if (
                            traffic["failures"] != ready_counts["failures"]
                            or traffic["dropped"] != ready_counts["dropped"]
                        ):
                            ready_at = functional_at = ready_counts = None
                        elif functional_at is None and all(
                            traffic["operations"][k] > ready_counts["operations"][k]
                            for k in traffic["operations"]
                        ):
                            functional_at = clock()
                            need(
                                functional_at - fault <= RECOVERY_SECONDS,
                                "recovery_deadline",
                            )
                    if functional_at is None:
                        need(clock() - fault <= RECOVERY_SECONDS, "recovery_deadline")
                    elif clock() - functional_at >= STABLE_SECONDS:
                        stable_accepted = True
                        report.update(
                            recovery_seconds=functional_at - fault,
                            readiness_seconds=ready_at - fault,
                            stable_seconds=clock() - functional_at,
                            recovery_window_requests=traffic["requests"]
                            - fault_counts["requests"],
                            recovery_window_failures=traffic["failures"]
                            - fault_counts["failures"],
                        )
                report["observations"].append(
                    {
                        "elapsed_seconds": clock() - fault,
                        "ready": recovered is not None,
                        **traffic,
                    }
                )
            sleep(POLL_SECONDS)
        end_wall = now()
        ledger.drain()
        report["load_exit_code"] = child.returncode
        need(
            fault is not None
            and functional_at is not None
            and clock() - functional_at >= STABLE_SECONDS,
            "recovery_incomplete",
        )
        need(
            functional_at - fault <= RECOVERY_SECONDS
            and now() - ledger.first >= TRAFFIC_SECONDS,
            "short_traffic_window",
        )
        summary = directory / "client.json"
        need(
            summary.exists() and summary.stat().st_size <= 1048576,
            "client_summary_missing",
        )
        report["client"] = client_measurement(json.loads(summary.read_text()), limits)
        need(
            ledger.requests == report["client"]["requests"]
            and ledger.failures == report["client"]["failures"]
            and ledger.dropped == report["client"]["dropped_iterations"],
            "traffic_summary_mismatch",
        )
        report["server"] = assess_window(
            {"start": iso(began_wall), "end": iso(end_wall)},
            labels["version"],
            limits,
            Prometheus(prom).query,
        )
        report["passed"] = (
            child.returncode == 0
            and report["client"]["passed"]
            and report["server"]["server_slo_pass"]
        )
        report["reason"] = "passed" if report["passed"] else "slo_failed"
    except (Exception, KeyboardInterrupt) as error:
        allowed = {
            "explicit_staging_required",
            "candidate_changed",
            "target_changed",
            "traffic_stale",
            "traffic_stream_invalid",
            "traffic_stream_scope_changed",
            "traffic_deadline",
            "unhealthy_control",
            "recovery_deadline",
            "recovery_incomplete",
            "short_traffic_window",
            "client_summary_missing",
            "traffic_summary_mismatch",
            "configuration_changed",
            "survivor_changed",
            "owner_changed",
            "image_changed",
            "survivor_endpoint_missing",
            "cluster_changed",
            "delete_unconfirmed",
            "lock_held",
            "operation_deadline",
            "kubernetes_request_failed",
            "interrupted",
            "functional_probe_failed",
        }
        report["reason"] = (
            str(error)
            if isinstance(error, Refusal) and str(error) in allowed
            else "preflight_or_collection_failed"
        )
        if isinstance(error, KeyboardInterrupt):
            report["reason"] = "interrupted"
        report["passed"] = False
    finally:
        report["failure_reason"] = report["reason"]
        if ledger is not None:
            try:
                ledger.drain()
            except Exception:
                pass
            report["traffic_observed"] = {
                "requests": ledger.requests,
                "failures": ledger.failures,
                "dropped_iterations": ledger.dropped,
                "operations": ledger.operations,
            }
        try:
            report["load_stopped"] = child is None or stop(child)
        except Exception:
            report["load_stopped"] = False
        if temporary is not None and report["load_stopped"]:
            try:
                shutil.rmtree(temporary)
            except OSError:
                report["private_stream_cleanup_failed"] = True
        if lock is None and child is None and not report["delete_attempted"]:
            report["cleanup"] = {"verified": True, "not_required": True}
        elif before is not None and plan is not None:
            deadline = clock() + CLEANUP_SECONDS
            while clock() < deadline:
                try:
                    current = client.snapshot(min(clock() + 15, deadline))
                    restored = candidate(
                        before,
                        current,
                        plan,
                        allow_original=not report["delete_confirmed"],
                    )
                    if (
                        restored is not None
                        and probe(
                            backend, env, labels["version"], deadline, clock, sleep
                        )
                        == functional_before
                    ):
                        report["cleanup"] = {
                            "verified": True,
                            "ready_replicas": 2,
                            "configuration_unchanged": True,
                            "functional_state_preserved": True,
                        }
                        break
                except Exception:
                    pass
                sleep(min(POLL_SECONDS, max(0, deadline - clock())))
        if (
            lock is not None
            and report["cleanup"]["verified"]
            and report["load_stopped"]
        ):
            try:
                client.release(nonce, lock, clock() + 10)
                report["lock_released"] = True
            except Exception:
                report["lock_released"] = False
        report["passed"] = (
            report["passed"]
            and report["cleanup"]["verified"]
            and report["load_stopped"]
            and report.get("lock_released", False)
        )
        if not report["cleanup"]["verified"]:
            report["reason"] = "cleanup_incomplete"
        elif not report["load_stopped"]:
            report["reason"] = "load_cleanup_failed"
        elif report["reason"] == "passed" and not report.get("lock_released"):
            report["reason"] = "lock_release_failed"
        if report.get("private_stream_cleanup_failed"):
            report["passed"] = False
            report["reason"] = "private_stream_cleanup_failed"
        save()
    print(
        "Staging pod recovery: "
        + ("PASS" if report["passed"] else "FAIL")
        + "; "
        + report["reason"]
    )
    return 0 if report["passed"] else 1


def interrupted(*_):
    global CANCELLED
    CANCELLED = True


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    try:
        need(len(sys.argv) == 1, "no_arguments_expected")
        raise SystemExit(execute(os.environ))
    except Exception:
        print(
            "Staging pod recovery preflight failed; no deletion authorized",
            file=sys.stderr,
        )
        raise SystemExit(1)
