"""Sample node pressure and k6 resource usage on an exclusive VM without reading environments."""

import os
from pathlib import Path
import time


class Resources:
    def __init__(self, proc=Path("/proc"), clock=time.monotonic, executable=None):
        self.proc, self.clock, self.previous = proc, clock, None
        self.executable = Path(executable).resolve() if executable else None
        self.hz = os.sysconf("SC_CLK_TCK")
        self.page = os.sysconf("SC_PAGE_SIZE")

    def sample(self):
        now = self.clock()
        cpu = [
            int(n)
            for n in (self.proc / "stat").read_text().splitlines()[0].split()[1:9]
        ]
        memory = {}
        for line in (self.proc / "meminfo").read_text().splitlines():
            key, value = line.split(":", 1)
            if key in ("MemTotal", "MemAvailable"):
                memory[key] = int(value.split()[0]) * 1024
        processes = {}
        for p in self.proc.iterdir():
            if not p.name.isdigit():
                continue
            try:
                # A start-time identity prevents PID reuse from creating negative CPU deltas.
                stat = (p / "stat").read_text()
                name = stat[stat.index("(") + 1 : stat.rindex(")")]
                if name != "k6" or (
                    self.executable and (p / "exe").resolve() != self.executable
                ):
                    continue
                fields = stat[stat.rindex(")") + 2 :].split()
                processes[(p.name, fields[19])] = (
                    int(fields[11]) + int(fields[12]),
                    int(fields[21]) * self.page,
                )
            except (OSError, ValueError, IndexError):
                continue
        result = {
            "monotonic_seconds": now,
            "unix_seconds": time.time(),
            "node_memory_total_bytes": memory.get("MemTotal"),
            "node_memory_available_bytes": memory.get("MemAvailable"),
            "generator_processes": len(processes),
            "generator_rss_bytes": sum(v[1] for v in processes.values()),
            "generator_cpu_cores": None,
            "node_busy_cores": None,
            "node_steal_cores": None,
            "node_iowait_cores": None,
        }
        if self.previous:
            before, old_cpu, old_processes = self.previous
            elapsed = now - before
            total = sum(cpu) - sum(old_cpu)
            idle = cpu[3] + cpu[4] - old_cpu[3] - old_cpu[4]
            if elapsed > 0:
                ticks = sum(
                    max(0, value[0] - old_processes.get(key, (0, 0))[0])
                    for key, value in processes.items()
                )
                result["generator_cpu_cores"] = ticks / self.hz / elapsed
            if total > 0:
                result["node_busy_cores"] = (
                    (total - idle) / total * (os.cpu_count() or 1)
                )
                result["node_steal_cores"] = (
                    (cpu[7] - old_cpu[7]) / total * (os.cpu_count() or 1)
                )
                result["node_iowait_cores"] = (
                    (cpu[4] - old_cpu[4]) / total * (os.cpu_count() or 1)
                )
        self.previous = now, cpu, processes
        return result
