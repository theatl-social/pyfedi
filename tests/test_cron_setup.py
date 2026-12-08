"""Guards for the in-container scheduled jobs (docker.cron).

Until 2026-12 these jobs never ran in production: the image started Debian's
`cron` with no crontab installed, and the job scripts call a bare `flask`
that is not on PATH in this image. See CLAUDE.md, "cron" entry.

These are source-level checks; they do not build the image.
"""

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _cron_lines():
    lines = []
    for raw in (ROOT / "docker.cron").read_text().splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            lines.append(line)
    return lines


def _cron_scripts():
    scripts = []
    for line in _cron_lines():
        m = re.search(r"\./([\w.-]+\.sh)", line)
        assert m, f"docker.cron line does not run a ./script.sh: {line!r}"
        scripts.append(m.group(1))
    return scripts


def _registered_cli_commands():
    src = (ROOT / "app" / "cli.py").read_text()
    return set(re.findall(r'cli\.command\("([\w-]+)"\)', src))


def test_cron_file_has_the_four_jobs():
    assert sorted(_cron_scripts()) == sorted(
        ["daily.sh", "send_queue.sh", "email_notifs.sh", "remove_orphan_files.sh"]
    )


def test_cron_lines_have_five_schedule_fields_and_no_user_field():
    # supercronic uses the user-crontab format: 5 schedule fields, then the
    # command. A /etc/cron.d-style user field would be run as a command.
    for line in _cron_lines():
        fields = line.split()
        assert fields[5] == "cd", f"unexpected crontab format: {line!r}"


def test_cron_scripts_exist_and_are_executable():
    for name in _cron_scripts():
        path = ROOT / name
        assert path.is_file(), f"{name} named in docker.cron is missing"
        assert os.access(path, os.X_OK), f"{name} is not executable"


def test_cron_scripts_only_call_registered_flask_commands():
    registered = _registered_cli_commands()
    for name in _cron_scripts():
        for line in (ROOT / name).read_text().splitlines():
            m = re.match(r"\s*(?:uv run (?:--no-sync )?)?flask ([\w-]+)", line)
            if m:
                assert (
                    m.group(1) in registered
                ), f"{name} calls `flask {m.group(1)}`, which app/cli.py does not register"


def test_cron_scripts_do_not_use_uv_run_with_sync():
    # /app/.venv is root-owned and built --no-dev; a plain `uv run` as the
    # python user tries to sync dev dependencies into it and fails.
    for name in _cron_scripts():
        for line in (ROOT / name).read_text().splitlines():
            if re.match(r"\s*uv run\b", line):
                assert "--no-sync" in line, f"{name}: {line.strip()!r}"


def test_dockerfile_puts_project_venv_on_path():
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert re.search(
        r'^ENV PATH="/app/\.venv/bin:\$PATH"', dockerfile, re.M
    ), "the cron scripts call a bare `flask`; /app/.venv/bin must be on PATH"


def test_dockerfile_installs_supercronic_with_sha256_check():
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert "/usr/local/bin/supercronic" in dockerfile
    assert "sha256sum -c" in dockerfile
    # Debian cron is not used: it gives jobs a bare environment.
    apt_block = re.search(r"apt-get install[^&]*", dockerfile, re.S).group(0)
    assert not re.search(r"^\s*cron\s*\\", apt_block, re.M)


def test_entrypoint_starts_supercronic_only_when_cron_is_set():
    src = (ROOT / "entrypoint.sh").read_text()
    code = "\n".join(
        line for line in src.splitlines() if not line.lstrip().startswith("#")
    )
    assert not re.search(r"^\s*cron\s*$", code, re.M), "bare cron daemon is back"
    m = re.search(
        r'if \[\[ "\$\{CRON:-\}" == \[YyTt1\]\* \]\]; then\s*\n(.*?)\nfi', code, re.S
    )
    assert m, "supercronic must be gated on CRON"
    assert re.search(
        r"gosu python supercronic .*/app/docker\.cron &", m.group(1)
    ), "supercronic must run as the python user, in the background"
    # Started after migrations and before the server takes over the process.
    assert code.index("flask db upgrade") < code.index("supercronic")
    assert code.index("supercronic") < code.index("exec gosu python")


def test_celery_entrypoint_does_not_start_scheduled_jobs():
    src = (ROOT / "entrypoint_celery.sh").read_text()
    assert "supercronic" not in src
    assert not re.search(r"^\s*cron\s*$", src, re.M)
