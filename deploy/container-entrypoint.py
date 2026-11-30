"""Prepare the mounted volume before handing the service to an unprivileged account."""
import os
import shutil
from tempfile import TemporaryFile
from pathlib import Path
import sys

DATA = Path("/data")
SERVICE_UID = 10001


def main():
    mountpoints = {line.split()[4] for line in Path("/proc/self/mountinfo").read_text().splitlines()}
    root = Path(os.environ["STUDY_WEB_ROOT"]).resolve()
    if str(DATA) not in mountpoints or not root.is_relative_to(DATA) or root == DATA:
        raise SystemExit("Mount a persistent volume at /data and put STUDY_WEB_ROOT beneath it")
    if os.getuid() == 0:
        for directory in (root, DATA / "backups"):
            if directory.is_symlink() or not directory.resolve().is_relative_to(DATA):
                raise SystemExit("Data directories must be inside the mounted volume")
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chown(directory, SERVICE_UID, SERVICE_UID)
            # Move ownership of data created by the previous root-run image once.
            for parent, dirs, files in os.walk(directory):
                for name in dirs + files:
                    path = Path(parent) / name
                    if not path.is_symlink() and (path.stat().st_uid, path.stat().st_gid) != (SERVICE_UID, SERVICE_UID):
                        os.chown(path, SERVICE_UID, SERVICE_UID, follow_symlinks=False)
        os.setgroups([])
        os.setgid(SERVICE_UID)
        os.setuid(SERVICE_UID)
    if not os.access(root, os.W_OK | os.X_OK):
        raise SystemExit("The workspace volume is not writable by the service account")
    minimum = int(os.environ.get("STUDY_WEB_MIN_FREE_BYTES", 16 * 1024**2))
    if minimum < 0 or shutil.disk_usage(root).free < minimum:
        raise SystemExit("The workspace volume does not have the configured free space")
    with TemporaryFile(dir=root) as probe:
        probe.write(b"ready")
        probe.flush()
    os.umask(0o077)
    print("Workspace volume mount and write checks passed", flush=True)
    os.execvp(sys.argv[1], sys.argv[1:])


if __name__ == "__main__":
    main()
