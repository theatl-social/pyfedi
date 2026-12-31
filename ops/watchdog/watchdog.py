"""PeachPie slowness watchdog: probes the site and the host, alerts by email or webhook.

Stdlib only, so it runs in the PeachPie image already on the server.
It shares that server, so it cannot report the whole host being down.
"""

import json
import os
import shutil
import smtplib
import time
import urllib.parse
import urllib.request
from email.message import EmailMessage

E = os.environ.get
SITE = E("SITE_HOST", "peachpie.theatl.social")
INTERNAL = E("INTERNAL_URL", "http://pyfed:5000")
INTERVAL = int(E("INTERVAL", "60"))
SLOW = float(E("SLOW_SECONDS", "5"))
TRIP = int(E("TRIP_AFTER", "3"))
REPEAT = int(E("REPEAT_SECONDS", "3600"))
MAX_LOAD = float(E("MAX_LOAD_PER_CPU", "1.0"))
MIN_MEM = float(E("MIN_MEM_PERCENT", "10"))
MAX_DISK = float(E("MAX_DISK_PERCENT", "90"))


def probe(url, headers):
    """Return (problem or None, seconds)."""
    start = time.monotonic()
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "peachpie-watchdog", **headers}
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            resp.read()
    except Exception as exc:
        return f"{url} failed: {exc}", time.monotonic() - start
    took = time.monotonic() - start
    return (f"{url} took {took:.1f}s (limit {SLOW}s)" if took > SLOW else None), took


def host_problems():
    found = []
    load = os.getloadavg()[1]
    cpus = os.cpu_count() or 1
    if load / cpus > MAX_LOAD:
        found.append(f"5-minute load {load:.1f} on {cpus} CPUs")
    try:
        with open("/proc/meminfo") as f:
            mem = {line.split(":")[0]: int(line.split()[1]) for line in f}
        free = 100 * mem["MemAvailable"] / mem["MemTotal"]
        if free < MIN_MEM:
            found.append(f"only {free:.0f}% of memory available")
    except FileNotFoundError:
        pass
    disk = shutil.disk_usage("/")
    used = 100 * disk.used / disk.total
    if used > MAX_DISK:
        found.append(f"disk {used:.0f}% full")
    return found


class Alerter:
    """Alert after TRIP bad rounds, remind every REPEAT seconds, report recovery after TRIP good ones."""

    def __init__(self, send):
        self.send = send
        self.bad = self.good = 0
        self.alerting = False
        self.last = 0.0

    def update(self, problems, now):
        if problems:
            self.bad, self.good = self.bad + 1, 0
            due = not self.alerting or now - self.last >= REPEAT
            if (
                self.bad >= TRIP
                and due
                and self.send("PeachPie is slow or unhealthy", "\n".join(problems))
            ):
                self.alerting, self.last = True, now
        else:
            self.good, self.bad = self.good + 1, 0
            if (
                self.alerting
                and self.good >= TRIP
                and self.send("PeachPie has recovered", "All checks pass.")
            ):
                self.alerting = False


def webhook_request(url, subject, body):
    """Google Chat takes JSON {"text": ...}; everything else gets a plain-text POST (ntfy style)."""
    text = f"{subject}\n{body}"
    headers = {"User-Agent": "peachpie-watchdog"}
    if urllib.parse.urlsplit(url).hostname == "chat.googleapis.com":
        data = json.dumps({"text": text}).encode()
        headers["Content-Type"] = "application/json; charset=UTF-8"
    else:
        data = text.encode()
        headers["Title"] = subject
    return urllib.request.Request(url, data=data, headers=headers)


def send(subject, body):
    """Deliver to every configured channel. True if at least one accepted it."""
    sent = False
    if E("ALERT_WEBHOOK_URL"):
        try:
            req = webhook_request(E("ALERT_WEBHOOK_URL"), subject, body)
            urllib.request.urlopen(req, timeout=20).close()
            sent = True
        except Exception as exc:
            print(f"webhook failed: {type(exc).__name__}", flush=True)
    if E("ALERT_TO"):
        try:
            msg = EmailMessage()
            msg["Subject"], msg["From"], msg["To"] = (
                subject,
                E("MAIL_FROM"),
                E("ALERT_TO"),
            )
            msg.set_content(body)
            port = int(E("MAIL_PORT", "587"))
            cls = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
            with cls(E("MAIL_SERVER"), port, timeout=20) as smtp:
                if port != 465 and E("MAIL_USE_TLS"):
                    smtp.starttls()
                if E("MAIL_USERNAME"):
                    smtp.login(E("MAIL_USERNAME"), E("MAIL_PASSWORD"))
                smtp.send_message(msg)
            sent = True
        except Exception as exc:
            print(f"email failed: {exc}", flush=True)
    if not sent:
        print(f"ALERT NOT DELIVERED: {subject}: {body}", flush=True)
    return sent


def check():
    results = [
        probe(INTERNAL + "/", {"Host": SITE, "X-Forwarded-Proto": "https"}),
        probe(f"https://{SITE}/", {}),
    ]
    problems = [p for p, _ in results if p] + host_problems()
    print(
        f"app={results[0][1]:.2f}s public={results[1][1]:.2f}s problems={problems}",
        flush=True,
    )
    return problems


def main():
    if E("SEND_TEST"):
        raise SystemExit(
            0 if send("PeachPie watchdog test", "Alerts are working.") else 1
        )
    alerter = Alerter(send)
    while True:
        alerter.update(check(), time.monotonic())
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
