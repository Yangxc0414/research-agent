"""Local, per-attempt activity for the M2 technical radar."""

from .storage import now_iso, read_json, write_json_atomic


class RadarActivity:
    def __init__(self, root, attempt):
        self.path = root / "radar-activity" / ("%d.json" % attempt)
        self.record = {"attempt": attempt, "status": "running", "events": []}

    @staticmethod
    def history(root, latest):
        files = (root / "radar-activity").glob("*.json")
        paths = sorted((p for p in files if p.stem.isdigit() and int(p.stem) <= latest),
                       key=lambda p: int(p.stem))
        return [read_json(path) for path in paths]

    def report(self, label, **details):
        self.record["events"].append(dict(details, label=label, at=now_iso()))
        self.save()

    def save(self):
        write_json_atomic(self.path, self.record)

    def finish(self, status, error):
        self.record.update(status=status, finished_at=now_iso())
        if error:
            self.record["error"] = error
        self.save()


class RadarModelCall:
    """Record the public completion returned by the same port used for validation."""

    def __init__(self, model, activity, label, inputs):
        self.model, self.activity = model, activity
        self.label, self.inputs = label, inputs

    def complete(self, messages, json_mode=True):
        self.activity.report(self.label, model=getattr(self.model, "model_id", ""),
                             task=messages[0]["content"], inputs=self.inputs)
        event = self.activity.record["events"][-1]
        try:
            reply = self.model.complete(messages, json_mode=json_mode)
            event["reply"] = reply
            return reply
        finally:
            event["finished_at"] = now_iso()
            self.activity.save()
