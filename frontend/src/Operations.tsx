import { useEffect, useState } from "react";
import App from "./App";
import "./operations.css";

type Body = Record<string, string>;
type Issue = { id: number; version: number; body: Body; updated: string };
type Run = {
  id: string;
  created: string;
  status: string;
  attempts: number;
  model: string;
  heartbeat: string;
  error: string;
  stage: string;
  updated: string;
};
type Incident = {
  id: number;
  review: string;
  issue: number | null;
  stage: string;
  code: string;
  recorded: string;
};
type Overview = {
  editable: boolean;
  states: string[];
  issues: Issue[];
  runs: Run[];
  incidents: Incident[];
};
type Event = {
  seq: number;
  stage: string;
  state: string;
  error?: string;
  seconds?: number;
  timestamp: string;
  input_tokens?: number;
  output_tokens?: number;
};
type Revision = { time: string; version: number; actor: string; body: Body };
const fields: Body = {
  observation: "What happened",
  next_action: "Next action",
  reproduction: "Reproduction steps",
  cause: "Confirmed cause",
  proposal: "Proposed solution",
  fix: "Changes implemented",
  tests: "Regression tests",
  verification: "Verification evidence",
  prevention: "Prevention",
};
const blank = {
  id: 0,
  version: 0,
  updated: "",
  body: {
    title: "",
    status: "RECORDED",
    priority: "P1",
    severity: "S2",
    stage: "Review",
    owner: "",
    reason: "Initial report",
    observation: "",
    next_action: "",
  },
};
const label = (s: string) => s.replaceAll("_", " ");
const bug = (id: number) => "BUG-" + String(id).padStart(3, "0");
const date = (s: string) =>
  s
    ? new Date(s).toLocaleString(undefined, {
        dateStyle: "medium",
        timeStyle: "medium",
      })
    : "Unknown";
const clean = (e: unknown) =>
  e instanceof Error ? e.message : "Connection unavailable";
async function request<T>(
  url: string,
  body?: unknown,
  method = "POST",
): Promise<T> {
  const r = await fetch(
    "/api" + url,
    body === undefined
      ? { cache: "no-store" }
      : {
          method,
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  if (!r.ok) {
    const err = await r.json().catch(() => null);
    throw Error(
      typeof err?.detail === "string"
        ? err.detail
        : err?.detail?.[0]?.msg || "Request failed (" + r.status + ").",
    );
  }
  return r.json();
}

function Editor({
  issue,
  options,
  close,
  saved,
  incident,
}: {
  issue: Issue;
  options: Overview;
  close: () => void;
  saved: () => void;
  incident?: number;
}) {
  const [form, set] = useState<Body>({
    ...issue.body,
    reason: issue.id ? "" : issue.body.reason,
  });
  const [edit, toggle] = useState(!issue.id);
  const [history, versions] = useState<Revision[]>([]);
  const [error, fail] = useState("");
  const [busy, pending] = useState(false);
  useEffect(() => {
    if (issue.id)
      request<Revision[]>("/issues/" + issue.id)
        .then(versions)
        .catch((e) => fail(clean(e)));
  }, [issue.id]);
  function bind(k: string) {
    return {
      value: form[k] || "",
      onChange: (e: { target: { value: string } }) =>
        set({ ...form, [k]: e.target.value }),
    };
  }
  async function submit() {
    pending(true);
    fail("");
    try {
      await request(
        issue.id
          ? "/issues/" + issue.id + "?version=" + issue.version
          : "/issues" + (incident ? "?incident=" + incident : ""),
        form,
        issue.id ? "PATCH" : "POST",
      );
      saved();
    } catch (e) {
      fail(clean(e));
    } finally {
      pending(false);
    }
  }
  return (
    <section className="sheet">
      <button onClick={close}>Back to list</button>
      <p className="caps">
        {issue.id
          ? bug(issue.id) + " / Revision " + issue.version
          : "New issue"}
      </p>
      {error && <p role="alert">{error}</p>}
      {edit ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          <label>
            Issue title
            <input required minLength={3} maxLength={140} {...bind("title")} />
          </label>
          <div className="formcols">
            {Object.entries({
              priority: ["P0", "P1", "P2", "P3"],
              severity: ["S1", "S2", "S3", "S4"],
              status: issue.id ? options.states : ["RECORDED"],
            }).map(([k, values]) => (
              <label key={k}>
                {k}
                <select {...bind(k)}>
                  {values.map((v) => (
                    <option key={v} value={v}>
                      {label(v)}
                    </option>
                  ))}
                </select>
              </label>
            ))}
            <label>
              Component
              <input required {...bind("stage")} />
            </label>
            <label>
              Owner
              <input maxLength={80} {...bind("owner")} />
            </label>
          </div>
          <p>
            Keep customer details and credentials out of this register. Record a
            test reference before marking a fix regression tested.
          </p>
          {Object.entries({ ...fields, reason: "Reason for this change" }).map(
            ([k, name]) => (
              <label key={k}>
                {name}
                <textarea
                  required={["observation", "next_action", "reason"].includes(
                    k,
                  )}
                  maxLength={2000}
                  {...bind(k)}
                />
              </label>
            ),
          )}
          <button className="solid" disabled={busy}>
            Save issue
          </button>{" "}
          <button type="button" onClick={close}>
            Cancel
          </button>
          {error && <p role="alert">{error}</p>}
        </form>
      ) : (
        <>
          <div className="line">
            <h1>{form.title}</h1>
            {options.editable && (
              <button className="solid" onClick={() => toggle(true)}>
                Edit issue
              </button>
            )}
          </div>
          <p>
            {form.priority} / {form.severity} / {label(form.status)} /{" "}
            {form.stage} / {form.owner || "Unassigned"}
          </p>
          <dl>
            {Object.entries(fields).map(([k, name]) => (
              <div key={k}>
                <dt>{name}</dt>
                <dd>{form[k] || (k === "cause" ? "Unknown" : "Pending")}</dd>
              </div>
            ))}
          </dl>
          <h2>Change history</h2>
          {history.map((h) => (
            <details key={h.version}>
              <summary>
                Revision {h.version} / {date(h.time)} / {h.actor} /{" "}
                {label(h.body.status)}
              </summary>
              <p>{h.body.reason}</p>
              {Object.entries(h.body).map(
                ([k, v]) =>
                  v && (
                    <p key={k}>
                      <strong>{label(k)}</strong> {v}
                    </p>
                  ),
              )}
            </details>
          ))}
        </>
      )}
    </section>
  );
}

function Timeline({
  run,
  refresh,
  editable,
}: {
  run: Run;
  refresh: () => void;
  editable: boolean;
}) {
  const [rows, set] = useState<Event[]>([]);
  const [error, fail] = useState("");
  const [key] = useState(() => crypto.randomUUID());
  useEffect(() => {
    let active = true;
    request<{ events: Event[] }>("/reviews/" + run.id + "/events")
      .then((d) => {
        if (active) {
          set(d.events);
          fail("");
        }
      })
      .catch((e) => {
        if (active) fail(clean(e));
      });
    return () => {
      active = false;
    };
  }, [run]);
  const last = rows
    .slice()
    .reverse()
    .find((r) => ["REUSED", "SUCCEEDED", "CHECKPOINT_SAVED"].includes(r.state));
  return (
    <section>
      <h2>Execution log</h2>
      <p>{run.id}</p>
      <p>
        Last heartbeat: {date(run.heartbeat)}. Last success:{" "}
        {last?.stage || "Unknown"}. Attempts: {run.attempts} of 3.
      </p>
      {run.status === "stale" && (
        <p role="alert">
          No recent heartbeat. Check worker availability before attempting
          recovery.
        </p>
      )}
      {run.error && <p>{label(run.error)}</p>}
      {editable &&
        run.status === "failed" &&
        run.attempts < 3 &&
        !["ValueError", "ValidationError", "RESTART_LIMIT"].includes(
          run.error,
        ) && (
          <button
            onClick={() =>
              request("/reviews/" + run.id + "/retry?key=" + key, {})
                .then(refresh)
                .catch((e) => fail(clean(e)))
            }
          >
            Retry failed run
          </button>
        )}
      {error && <p role="alert">{error}</p>}
      <div className="scroll">
        <table>
          <thead>
            <tr>
              {["Time", "Stage", "Event", "Seconds", "Tokens in / out"].map(
                (x) => (
                  <th key={x}>{x}</th>
                ),
              )}
            </tr>
          </thead>
          <tbody>
            {rows
              .slice()
              .reverse()
              .map((r) => (
                <tr key={r.seq}>
                  <td>{date(r.timestamp)}</td>
                  <td>{r.stage}</td>
                  <td>
                    {label(r.state)} {r.error}
                  </td>
                  <td>{r.seconds ?? "—"}</td>
                  <td>
                    {r.input_tokens ?? "—"} / {r.output_tokens ?? "—"}
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
      {!rows.length && <p>Waiting for the first worker event.</p>}
    </section>
  );
}

export default function Operations() {
  const [data, set] = useState<Overview>();
  const [tab, go] = useState("Issues");
  const [query, search] = useState("");
  const [filter, choose] = useState("");
  const [selected, select] = useState<Issue>();
  const [incident, link] = useState<number>();
  const [reviewId, openReview] = useState<string>();
  const [run, inspect] = useState("");
  const [error, fail] = useState("");
  const [updated, time] = useState("");
  const [tick, change] = useState(0);
  const refresh = () => change((x) => x + 1);
  useEffect(() => {
    let active = true,
      timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const d = await request<Overview>("/operations");
        if (active) {
          set(d);
          time(new Date().toLocaleTimeString());
          fail("");
        }
      } catch (e) {
        if (active) fail("Data may be stale. " + clean(e));
      } finally {
        if (active) timer = setTimeout(load, 5000);
      }
    }
    void load();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [tick]);
  const close = () => {
    select(undefined);
    link(undefined);
  };
  function switchTo(t: string) {
    go(t);
    close();
    search("");
    choose("");
    inspect("");
  }
  const issues = data?.issues || [];
  const open = issues.filter(
    (i) => !["CLOSED", "VERIFIED"].includes(i.body.status),
  );
  const active = issues
    .filter(
      (i) =>
        (!filter || i.body.status === filter) &&
        [bug(i.id), ...Object.values(i.body)]
          .join(" ")
          .toLowerCase()
          .includes(query.trim().toLowerCase()),
    )
    .sort((a, b) => a.body.priority.localeCompare(b.body.priority));
  const current = data?.runs.find((r) => r.id === run);
  return (
    <>
      <div className="ops top">
        <b>Dealer</b>
        {import.meta.env.VITE_NEON_AUTH_URL && <a href="/signup">Account</a>}
        {[
          "Issues",
          "Runs",
          "Incidents",
          ...(data?.editable ? ["Reviews"] : []),
        ].map((t) => (
          <button
            key={t}
            aria-pressed={tab === t}
            onClick={() => {
              openReview(undefined);
              switchTo(t);
            }}
          >
            {t}
          </button>
        ))}
      </div>
      {tab === "Reviews" ? (
        <App initial={reviewId} />
      ) : (
        <div className="ops page">
          <div className="line stamp">
            <span>
              {data?.editable ? "Reviewer" : "Read only"} /{" "}
              {Intl.DateTimeFormat().resolvedOptions().timeZone}
            </span>
            <span>
              Updated {updated || "—"}{" "}
              <button onClick={refresh}>Refresh</button>
            </span>
          </div>
          {error && <p role="alert">{error}</p>}
          {!data && !error && <p>Loading workspace…</p>}
          {data &&
            (selected ? (
              <Editor
                issue={selected}
                options={data}
                close={close}
                incident={incident}
                saved={() => {
                  switchTo("Issues");
                  refresh();
                }}
              />
            ) : (
              <>
                <div className="line">
                  <h1>
                    {
                      {
                        Issues: "Issue register",
                        Runs: "Review runs",
                        Incidents: "Incident log",
                      }[tab]
                    }
                  </h1>
                  {tab === "Issues" && data.editable && (
                    <button className="solid" onClick={() => select(blank)}>
                      New issue
                    </button>
                  )}
                </div>
                {tab === "Issues" && (
                  <>
                    <div className="numbers">
                      {[
                        ["Needs work", open.length],
                        [
                          "Immediate priority",
                          open.filter((i) => i.body.priority === "P0").length,
                        ],
                        [
                          "Verified",
                          issues.filter((i) => i.body.status === "VERIFIED")
                            .length,
                        ],
                        [
                          "Closed",
                          issues.filter((i) => i.body.status === "CLOSED")
                            .length,
                        ],
                      ].map(([name, count]) => (
                        <div key={name}>
                          <span>{name}</span>
                          <strong>{count}</strong>
                        </div>
                      ))}
                    </div>
                    <div className="tools">
                      <input
                        aria-label="Search issues"
                        placeholder="Search by issue, component or owner"
                        value={query}
                        onChange={(e) => search(e.target.value)}
                      />
                      <select
                        aria-label="Issue status"
                        value={filter}
                        onChange={(e) => choose(e.target.value)}
                      >
                        <option value="">All statuses</option>
                        {data.states.map((s) => (
                          <option key={s} value={s}>
                            {label(s)}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div className="issue headings">
                      <span>Issue</span>
                      <span>Priority</span>
                      <span>Status</span>
                      <span>Next action</span>
                    </div>
                    {active.map((i) => (
                      <button
                        className="issue item"
                        key={i.id}
                        onClick={() => select(i)}
                      >
                        <span>
                          <small>
                            {bug(i.id)} / {i.body.stage}
                          </small>
                          <b>{i.body.title}</b>
                        </span>
                        <span>
                          {i.body.priority} / {i.body.severity}
                        </span>
                        <span className="mono">{label(i.body.status)}</span>
                        <span>{i.body.next_action}</span>
                      </button>
                    ))}
                    {!active.length && <p>No issues match these filters.</p>}
                    <details>
                      <summary>How to read the register</summary>
                      <p>
                        P0 is immediate. P1 is this cycle. P2 is next cycle. P3
                        is backlog. Severity ranges from S1 critical to S4 low.
                      </p>
                      <p>
                        Fixed means implemented. Verified requires evidence from
                        the intended environment. Closed also requires a
                        prevention decision.
                      </p>
                    </details>
                  </>
                )}
                {tab === "Runs" && (
                  <>
                    <p>
                      Latest 100 worker reviews. Select a run to see its
                      timeline. Local CLI reviews use the inspect command.
                    </p>
                    {!data.runs.length && (
                      <p>
                        No worker reviews yet.{" "}
                        {data.editable
                          ? "Open Reviews to upload an agreement."
                          : ""}
                      </p>
                    )}
                    {data.runs.map((r) => (
                      <button
                        key={r.id}
                        className="issue item"
                        aria-pressed={run === r.id}

                        onClick={() => inspect(r.id)}
                      >
                        <span>
                          <small>{date(r.created)}</small>
                          {r.id.slice(0, 8)} / {r.model || "Model pending"}
                        </span>
                        <b>{r.status.toUpperCase()}</b>
                        <span>{r.stage || "Awaiting worker"}</span>
                        <span>Last event {date(r.updated)}</span>
                      </button>
                    ))}
                    {current && data.editable && (
                      <button
                        className="solid"
                        onClick={() => {
                          openReview(current.id);
                          switchTo("Reviews");
                        }}
                      >
                        Open selected review
                      </button>
                    )}
                    {current && (
                      <Timeline
                        key={current.id + current.attempts}
                        run={current}
                        editable={data.editable}
                        refresh={refresh}
                      />
                    )}
                  </>
                )}
                {tab === "Incidents" && (
                  <>
                    <p>
                      Each entry records one occurrence. Link repeats to the
                      same issue.
                    </p>
                    {!data.incidents.length && (
                      <p>
                        No worker incidents recorded yet. Historical G2 details
                        are in BUG-008.
                      </p>
                    )}
                    {data.incidents.map((i) => (
                      <section key={i.id}>
                        <small>
                          INC-{i.id} / {date(i.recorded)}
                        </small>
                        <h2>{label(i.code)}</h2>
                        <p>
                          {i.stage} / Review {i.review}
                        </p>
                        {i.issue ? (
                          <button
                            onClick={() =>
                              select(issues.find((b) => b.id === i.issue))
                            }
                          >
                            {bug(i.issue)}
                          </button>
                        ) : (
                          data.editable && (
                            <>
                              <button
                                onClick={() => {
                                  link(i.id);
                                  select({
                                    ...blank,
                                    body: {
                                      ...blank.body,
                                      title: label(i.code),
                                      stage: i.stage,
                                      observation:
                                        "INC-" + i.id + " / " + i.code,
                                    },
                                  });
                                }}
                              >
                                Create issue
                              </button>{" "}
                              <select
                                aria-label="Link existing issue"
                                value=""
                                onChange={(e) => {
                                  if (e.target.value)
                                    void request(
                                      "/incidents/" +
                                        i.id +
                                        "/link?number=" +
                                        e.target.value,
                                      {},
                                    )
                                      .then(refresh)
                                      .catch((e) => fail(clean(e)));
                                }}
                              >
                                <option value="">Link existing issue</option>
                                {issues.map((b) => (
                                  <option value={b.id} key={b.id}>
                                    {bug(b.id)} / {b.body.title}
                                  </option>
                                ))}
                              </select>
                            </>
                          )
                        )}
                      </section>
                    ))}
                  </>
                )}
              </>
            ))}
        </div>
      )}
    </>
  );
}
