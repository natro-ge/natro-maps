"""Who's asking. The page only listens on this computer, so a request comes from it (the owner), or through Tailscale,
which says who it is in a header and lets nobody else write that header. On its public address, access.py says."""
import json
import os
import shutil
import subprocess

OWNER = "me"
HEADER = "tailscale-user-login"


def owners():
    """The owner's logins (emails): NATRO_NAVIGATION_OWNER, else whoever this computer is signed in as."""
    if said := os.environ.get("NATRO_NAVIGATION_OWNER"):
        return {one.strip().lower() for one in said.split(",") if one.strip()}
    program = shutil.which("tailscale")
    try:
        told = json.loads(subprocess.run([program, "status", "--json", "--peers=false"], capture_output=True,
                                         timeout=5, check=True).stdout) if program else {}
        return {told["User"][str(told["Self"]["UserID"])]["LoginName"].lower()}
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return set()


def who(request, mine=frozenset()):
    signed_in = getattr(request.state, "login", None)
    login = signed_in or request.headers.get(HEADER, "").strip().lower()
    return OWNER if not login or login in mine else login
