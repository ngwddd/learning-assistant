"""Inventory installed components in the exact container smoke-tested by CI."""

from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys


def docker(*args):
    return subprocess.check_output(["docker", *args], encoding="utf-8").strip()


def main(image, destination):
    image_id = docker("image", "inspect", "--format", "{{.Id}}", image)
    packages = docker("run", "--rm", "--entrypoint", "dpkg-query", image, "-W", "-f=${binary:Package}\t${Version}\n")
    runtime = docker("run", "--rm", "--entrypoint", "python", image, "-m", "pip", "inspect")
    components = []
    for name, version in (line.split("\t", 1) for line in packages.splitlines()):
        components.append({"type": "library", "name": name, "version": version, "group": "debian"})
    for package in json.loads(runtime)["installed"]:
        metadata = package["metadata"]
        components.append({"type": "library", "name": metadata["name"], "version": metadata["version"], "group": "pypi"})
    digest = image_id.removeprefix("sha256:")
    bom = {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
           "metadata": {"timestamp": datetime.now(timezone.utc).isoformat(),
                        "component": {"type": "container", "name": image,
                                      "hashes": [{"alg": "SHA-256", "content": digest}]}},
           "components": components}
    Path(destination).write_text(json.dumps(bom, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
