"""Linux sidecar metrics only; this does not measure the Tauri/WebKit process tree."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.request

executable = str(Path(sys.argv[1]).resolve())
samples = []
with tempfile.TemporaryDirectory(prefix="billflow-metrics-") as directory:
    for launch in range(3):
        start = time.perf_counter()
        with tempfile.TemporaryFile() as log:
            process = subprocess.Popen([executable, "--data-dir", directory], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True)
            try:
                line = process.stdout.readline()
                assert line, "Backend failed before readiness"
                connection = json.loads(line)
                ready_ms = (time.perf_counter() - start) * 1000
                request = urllib.request.Request(connection["url"].replace('/api/v1', '/health'), headers={"X-BillFlow-Desktop": connection["token"]})
                with urllib.request.urlopen(request, timeout=5) as response:
                    assert json.load(response)["status"] == "ok"
                def ticks():
                    fields = Path(f"/proc/{process.pid}/stat").read_text().split()
                    return int(fields[13]) + int(fields[14])
                cpu_start = ticks()
                cpu_time = time.perf_counter()
                time.sleep(1)
                elapsed = time.perf_counter() - cpu_time
                import os
                cpu_percent = (ticks() - cpu_start) / os.sysconf('SC_CLK_TCK') / elapsed * 100
                status = dict(line.split(':', 1) for line in Path(f"/proc/{process.pid}/status").read_text().splitlines() if ':' in line)
                samples.append({"launch": launch + 1, "ready_ms": ready_ms, "idle_rss_kib": int(status['VmRSS'].split()[0]), "idle_cpu_percent_one_second": cpu_percent})
            finally:
                process.stdin.close()
                process.wait(timeout=15)
                process.stdout.close()
                assert process.returncode == 0
print(json.dumps({"scope": "Linux packaged sidecar only; first fresh-data launch then two restarts. Warm filesystem cache, no GUI, no OS cold-cache reset; one-second CPU samples.", "samples": samples}, indent=2))
