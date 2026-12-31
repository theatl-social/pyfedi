import watchdog as w

sent = []
a = w.Alerter(lambda s, b: sent.append(s) or True)
for t in range(2):
    a.update(["slow"], t)
assert sent == []
a.update(["slow"], 2)
a.update(["slow"], 3)
assert len(sent) == 1
a.update(["slow"], 2 + w.REPEAT)
assert len(sent) == 2
for t in range(3):
    a.update([], t)
assert sent[-1] == "PeachPie has recovered" and not a.alerting

# an undelivered alert is retried
tries = []
b = w.Alerter(lambda s, x: tries.append(s) and False)
for t in range(5):
    b.update(["slow"], t)
assert len(tries) == 3 and not b.alerting

assert "failed" in w.probe("http://127.0.0.1:1/", {})[0]
print("ok")

# Google Chat needs JSON; ntfy-style endpoints get plain text.
import json
from watchdog import webhook_request

chat = webhook_request(
    "https://chat.googleapis.com/v1/spaces/X/messages?key=k&token=t", "Subj", "Body"
)
assert json.loads(chat.data) == {"text": "Subj\nBody"}
assert chat.get_header("Content-type").startswith("application/json")
plain = webhook_request("https://ntfy.sh/topic", "Subj", "Body")
assert plain.data == b"Subj\nBody" and plain.get_header("Title") == "Subj"
print("webhook formats ok")
