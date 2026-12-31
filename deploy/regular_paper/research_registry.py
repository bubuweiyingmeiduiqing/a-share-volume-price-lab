"""Pre-register every research attempt. Requires the user's KAI on PYTHONPATH."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import uuid


def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,
                                      allow_nan=False,default=str).encode()).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1048576),b''):
            h.update(block)
    return h.hexdigest()


def git_head(base):
    r = subprocess.run(["git","-C",str(base),"rev-parse","HEAD"],capture_output=True,text=True)
    return r.stdout.strip() if r.returncode==0 else "uncommitted"


def save(path, obj):
    with path.open("x",encoding="utf8") as f:
        json.dump(obj,f,sort_keys=True,ensure_ascii=False,allow_nan=False,default=str)
        f.flush()
        os.fsync(f.fileno())


@contextmanager
def experiment(root, name, *, sources, data, policy, fees, params, windows, seed=42):
    from kai.governance import experiments as kai
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("invalid family")
    if not sources or not data or not policy or not fees:
        raise ValueError("incomplete registration")
    family = Path(root)/name
    folder = family/uuid.uuid4().hex
    folder.mkdir(parents=True,mode=0o700)
    files = {str(i)+"-"+Path(p).name:file_hash(p) for i,p in enumerate(sources)}
    metadata = dict(commit=git_head(Path(sources[0]).parent),family=name,
                    trial=folder.name,parameters=params,source_hashes=files,inputs=data,
                    execution=policy,fees=fees,live_execution_allowed=False)
    spec = kai.ExperimentSpec(name, digest(files),digest(data),digest(policy),digest(fees),
                              metadata,seed,*windows)
    p = kai.publish_experiment_spec(folder,spec)
    if kai.load_experiment_spec(p).fingerprint != spec.fingerprint:
        raise ValueError("KAI spec verification failed")
    save(folder/"started.json",dict(start=datetime.now(timezone.utc),
                                    fingerprint=spec.fingerprint))
    output = {}
    try:
        yield output
        if not output:
            raise ValueError("no research evidence")
        save(folder/"result.json",output)
        m = kai.RunManifest.create(experiment=spec,completed_at=datetime.now(timezone.utc),
                                   output_hashes={"result.json":file_hash(folder/"result.json")})
        verify(kai.publish_run_manifest(folder,m))
    except BaseException as exc:
        save(folder/"failed.json",dict(error=type(exc).__name__,at=datetime.now(timezone.utc)))
        raise


def verify(path):
    from kai.governance import experiments as kai
    path = Path(path)
    m = kai.verify_run_manifest(path)
    spec = kai.load_experiment_spec(next(path.parent.glob("*.experiment.json")))
    if (spec.fingerprint != m.experiment.fingerprint or (path.parent/"failed.json").exists()
            or path.name != f"run-{m.manifest_hash}.json"):
        raise ValueError("invalid run or spec")
    for rel,h in m.output_hashes.items():
        if file_hash(path.parent/rel) != h:
            raise ValueError("changed output")
    return m


def trials(root,name):
    rows = []
    for path in sorted((Path(root)/name).glob("*/started.json")):
        status = "incomplete"
        if (path.parent/"failed.json").exists():
            status = "failed"
        elif manifest := next(path.parent.glob("run-*.json"),None):
            verify(manifest)
            status = "complete"
        rows.append((path.parent.name,status))
    return rows
