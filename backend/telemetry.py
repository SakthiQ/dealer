"""Per-attempt diagnostics and private, validated extraction checkpoints."""

import hashlib
import json
import os
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def error_code(exc):
    cause = exc
    seen = set()
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, TimeoutError):
            return "INFERENCE_TIMEOUT"
        if isinstance(cause, ConnectionRefusedError):
            return "CONNECTION_REFUSED"
        cause = cause.__cause__
    return type(exc).__name__


def atomic(path, text):
    tmp = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        with tmp.open("x", encoding="utf8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


class Trace:
    def __init__(self, directory, run, model, sink=None, guard=None):
        self.folder = Path(directory) / run
        self.folder.mkdir(parents=True, exist_ok=True)
        self.run = run
        self.attempt = uuid4().hex
        self.model = model
        self.sink = sink
        self.guard = guard or (lambda: None)

    def emit(self, stage, state, **details):
        row = dict(
            event_id=uuid4().hex,
            run_id=self.run,
            attempt=self.attempt,
            timestamp=datetime.now(UTC).isoformat(),
            model=self.model,
            stage=stage,
            state=state,
            **details,
        )
        try:
            with (self.folder / "events.jsonl").open("a", encoding="utf8") as stream:
                stream.write(json.dumps(row) + "\n")
        except OSError:
            print("Event log unavailable", self.run, state, file=sys.stderr)
        if self.sink:
            self.sink(row)

    @contextmanager
    def span(self, stage):
        call = uuid4().hex
        start = time.monotonic()
        self.emit(stage, "STARTED", call=call)
        result = {}
        try:
            yield result
        except Exception as exc:
            self.emit(
                stage, "FAILED", call=call, error=error_code(exc), seconds=round(time.monotonic() - start, 3)
            )
            raise
        else:
            self.emit(
                stage,
                result.pop("state", "SUCCEEDED"),
                call=call,
                seconds=round(time.monotonic() - start, 3),
                **result,
            )


class TracedModel:
    def __init__(self, model, trace, identity, cache):
        self.inner = model
        self.trace = trace
        self.cache = cache
        settings = getattr(model, "settings", None)
        self.namespace = digest(
            [
                identity,
                type(model).__name__,
                getattr(settings, "ollama_num_ctx", None),
                getattr(settings, "ollama_base_url", None),
                "extraction-v1-no-think"
                if getattr(settings, "ollama_disable_thinking", False)
                else "extraction-v1",
            ]
        )

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def invoke(self, prompt, schema, *, purpose):
        with self.trace.span(purpose) as meta:
            use = self.cache and purpose.startswith("extract.")
            if use:
                key = digest([self.namespace, purpose, prompt, schema.model_json_schema()])
                path = self.trace.folder / (key + ".json")
                if path.exists():
                    try:
                        raw = path.read_text(encoding="utf8")
                        saved = json.loads(raw)
                        if saved["key"] == key and digest(saved["data"]) == saved["checksum"]:
                            value = schema.model_validate(saved["data"])
                            meta["state"] = "REUSED"
                            return value
                    except ValueError, KeyError, TypeError:
                        pass
                    self.trace.emit(purpose, "CACHE_INVALID")
            timings = getattr(self.inner, "timings", [])
            before = len(timings)
            value = self.inner.invoke(prompt, schema, purpose=purpose)
            if len(timings) > before:
                for name in ("input_tokens", "output_tokens", "tokens_per_second"):
                    meta[name] = timings[-1].get(name)
            if use:
                data = schema.model_validate(value).model_dump(mode="json")
                self.trace.guard()
                atomic(path, json.dumps(dict(data=data, key=key, checksum=digest(data))))
                self.trace.emit(purpose, "CHECKPOINT_SAVED")
            return value


def read_events(path):
    rows = []
    if path.exists():
        for line in path.read_text(encoding="utf8", errors="replace").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return rows


def inspect_events(rows):
    if not rows:
        return {"status": "UNKNOWN"}
    last = rows[-1]
    current = [e for e in rows if e["attempt"] == last["attempt"]]
    done = {e.get("call") for e in current if e["state"] != "STARTED"}
    active = next(
        (e["stage"] for e in reversed(current) if e["state"] == "STARTED" and e["call"] not in done), None
    )
    failure = next((e for e in current if e["state"] == "FAILED"), {})
    success = next(
        (e["stage"] for e in reversed(rows) if e["state"] in ("SUCCEEDED", "REUSED", "CHECKPOINT_SAVED")),
        None,
    )
    return dict(
        status="UNFINISHED" if active else last["state"],
        stage=active or failure.get("stage", last["stage"]),
        error=failure.get("error"),
        last_success=success,
        updated=last["timestamp"],
    )
