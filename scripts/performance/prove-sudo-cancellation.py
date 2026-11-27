"""Disposable sudo-boundary test, using a sleeping surrogate, never Kubernetes."""

import os, json, subprocess, tempfile, time
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
# This path-only setup creates no users, services or sudoers permissions.
setup = r'''
import hashlib,json,os,tempfile
from pathlib import Path
root=Path(tempfile.mkdtemp(prefix='howl2go-sudo-proof-'));root.chmod(0o755)
base=root/'state';private=base/'private';private.mkdir(parents=True);private.chmod(0o700)
(private/'environment.json').write_text('{}');(private/'environment.json').chmod(0o600)
trusted=root/'install/trusted';(trusted/'.git').mkdir(parents=True)
code=trusted/'scripts/performance';code.mkdir(parents=True)
controller="""import pathlib,signal,time,sys
root=pathlib.Path(ROOT)
out=pathlib.Path(sys.argv[sys.argv.index('--output')+1]);out.mkdir()
def stop(*args):
 time.sleep(2);(root/'restored').write_text('restored');(root/'restored').chmod(0o644);sys.exit(0)
signal.signal(signal.SIGTERM,stop)
(root/'ready').write_text('ready');(root/'ready').chmod(0o644)
end=time.monotonic()+35
while time.monotonic()<end:time.sleep(.05)
sys.exit(99)
""".replace('ROOT',repr(str(root)))
(code/'endurance.py').write_text(controller)
(code/'export_endurance.py').write_text("import pathlib,sys\nout=pathlib.Path(sys.argv[2]);out.mkdir(parents=True);(out/'summary.json').write_text('{}')\n")
manifest=root/'install/trusted.sha256';manifest.write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+str(p.relative_to(trusted))+'\n' for p in code.iterdir()))
for p in (root/'install').rglob('*'):p.chmod(0o755 if p.is_dir() else 0o644)
text=Path(LAUNCHER).read_text().replace('/var/lib/howl2go-performance',str(base)).replace('/opt/howl2go-performance',str(root/'install'))
(root/'launcher.sh').write_text(text);(root/'launcher.sh').chmod(0o644)
print(root)
'''
launcher = SOURCE / "endurance-launcher.sh"
root = Path(
    subprocess.check_output(
        ["sudo", "-n", "python3", "-c", setup.replace("LAUNCHER", repr(str(launcher)))],
        text=True,
    ).strip()
)
assert root.parent == Path("/tmp") and root.name.startswith("howl2go-sudo-proof-")
client_text = (
    (SOURCE / "endurance-client.py")
    .read_text()
    .replace(
        '["sudo", "-n", "/usr/local/libexec/howl2go-endurance"]',
        repr(["sudo", "-n", "bash", str(root / "launcher.sh")]),
    )
)
with tempfile.TemporaryDirectory(prefix="howl2go-unpriv-client-") as tmp:
    client = Path(tmp) / "client.py"
    client.write_text(client_text)
    child = subprocess.Popen(
        ["python3", str(client)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        end = time.monotonic() + 15
        while (
            not (root / "ready").exists()
            and time.monotonic() < end
            and child.poll() is None
        ):
            time.sleep(0.05)
        assert (root / "ready").exists(), "Root surrogate did not start"
        child.kill()
        child.wait(timeout=5)
        end = time.monotonic() + 30
        while not (root / "restored").exists() and time.monotonic() < end:
            time.sleep(0.1)
        assert (
            root / "restored"
        ).exists(), "Root workload survived loss of runner client"
        # Export and release the host lock must follow restoration, independent of the killed client.
        for _ in range(50):
            paths = list((root / "state/public").glob("*/summary.json"))
            if paths:
                break
            time.sleep(0.1)
        assert len(paths) == 1, "No invocation-scoped export after restoration"
        print(
            json.dumps(
                {
                    "test": "sudo-boundary-surrogate",
                    "client_uid": os.getuid(),
                    "client_sigkill": True,
                    "root_cleanup_after_client_death": True,
                    "one_export": True,
                    "real_cluster_used": False,
                }
            )
        )
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        child.stdout.close()
        child.stderr.close()
        subprocess.run(
            [
                "sudo",
                "-n",
                "python3",
                "-c",
                "import shutil;shutil.rmtree(" + repr(str(root)) + ")",
            ],
            check=True,
        )
