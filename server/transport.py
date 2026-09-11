"""SSH transport. Reuses one multiplexed connection per host so a 3 s poll
does not pay a TCP + key exchange every cycle."""
import os
import subprocess
import tempfile

from . import config

_CTL = os.path.join(tempfile.gettempdir(), "mcm-ssh-%d" % os.getuid())
os.makedirs(_CTL, exist_ok=True)
os.chmod(_CTL, 0o700)


def _base(host):
    return [
        "ssh",
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=6",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "ControlMaster=auto",
        "-o", "ControlPath=%s/%%r@%%h:%%p" % _CTL,
        "-o", "ControlPersist=120",
        "-i", config.SSH_KEY,
        "%s@%s%s" % (config.SSH_USER, host, config.DOMAIN),
    ]


def run(host, command, timeout=None):
    """Run a command on `host`. Returns (ok, stdout, error_text)."""
    timeout = timeout or config.SSH_TIMEOUT_S
    try:
        p = subprocess.run(
            _base(host) + [command],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, "", "ssh timeout after %ss" % timeout
    except OSError as exc:
        return False, "", str(exc)
    if p.returncode != 0:
        return False, p.stdout, (p.stderr or "exit %d" % p.returncode).strip()[:200]
    return True, p.stdout, ""


def shutdown():
    """Tear down the persistent masters so no connection outlives the app."""
    for host in set(config.NODES + [config.HEAD]):
        try:
            subprocess.run(_base(host)[:-1] + ["-O", "exit",
                           "%s@%s%s" % (config.SSH_USER, host, config.DOMAIN)],
                           capture_output=True, timeout=5)
        except Exception:
            pass
