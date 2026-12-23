"""Checkpoint full reviews as JSON-compatible state after every agent."""

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import TypeAdapter

from agents.assembly import assemble
from agents.compliance import review_deterministic
from agents.corrections import apply_corrections
from agents.escalation import escalate
from agents.extraction import ExtractionAgent
from agents.risk_summary import assess
from agents.semantic import complete_review
from backend.domain.models import Escalation, ExecutiveSummary, Gap, RiskItem, RuleResult
from backend.orchestration.extract_verify import ExtractVerifyResult, verify_with_retries

EXTRACT = TypeAdapter(ExtractVerifyResult)
FINDINGS = TypeAdapter(list[RuleResult])
RISKS = TypeAdapter(list[RiskItem])
GAPS = TypeAdapter(list[Gap])
QUEUE = TypeAdapter(list[Escalation])


def run_graph(doc, policy, llm, engine, changes, db, thread, identity, pause, acknowledge):
    agent = ExtractionAgent(llm, doc.chunks)

    def extract(state):
        raw = ExtractVerifyResult(agent.extract_all())
        return {**state, "result": EXTRACT.dump_python(raw, mode="json")}

    def verify(state):
        raw = EXTRACT.validate_python(state["result"])
        checked = verify_with_retries(agent, doc.chunks, raw.terms)
        apply_corrections(checked, doc.chunks, changes)
        return {**state, "result": EXTRACT.dump_python(checked, mode="json")}

    def compliance(state):
        result = EXTRACT.validate_python(state["result"])
        findings = review_deterministic(
            policy, result.terms, unreadable_pages=doc.unreadable_pages, engine=engine
        )
        errors = complete_review(policy, doc, result, llm, findings)
        return {
            **state,
            "errors": errors,
            "findings": FINDINGS.dump_python(findings, mode="json"),
            "result": EXTRACT.dump_python(result, mode="json"),
        }

    def risk(state):
        errors = list(state["errors"])
        risks, gaps, summary = assess(
            policy,
            FINDINGS.validate_python(state["findings"]),
            EXTRACT.validate_python(state["result"]),
            llm,
            errors,
        )
        return {
            **state,
            "errors": errors,
            "risks": RISKS.dump_python(risks, mode="json"),
            "gaps": GAPS.dump_python(gaps, mode="json"),
            "executive": summary.model_dump(mode="json"),
        }

    def escalation(state):
        queue = escalate(
            FINDINGS.validate_python(state["findings"]),
            RISKS.validate_python(state["risks"]),
            GAPS.validate_python(state["gaps"]),
            state["errors"],
        )
        return {**state, "queue": QUEUE.dump_python(queue, mode="json")}

    def human(state):
        if state["pause"] and state["queue"]:
            reviewer = interrupt({"queue": state["queue"]})
            return {**state, "acknowledged_by": reviewer}
        return state

    def assembly(state):
        report = assemble(
            policy,
            doc,
            FINDINGS.validate_python(state["findings"]),
            RISKS.validate_python(state["risks"]),
            GAPS.validate_python(state["gaps"]),
            ExecutiveSummary.model_validate(state["executive"]),
            QUEUE.validate_python(state["queue"]),
            state["errors"],
        )
        return {**state, "report": report}

    def instrument(node):
        def execute(state):
            if node is human or not hasattr(llm, "trace"):
                return node(state)
            llm.trace.guard()
            with llm.trace.span(node.__name__):
                return node(state)

        return execute

    graph = StateGraph(dict)
    previous = START
    for node in (extract, verify, compliance, risk, escalation, human, assembly):
        graph.add_node(node.__name__, instrument(node))
        graph.add_edge(previous, node.__name__)
        previous = node.__name__
    graph.add_edge(previous, END)
    config = {"configurable": {"thread_id": thread}}
    with SqliteSaver.from_conn_string(str(db)) as saver:
        flow = graph.compile(checkpointer=saver)
        snapshot = flow.get_state(config)
        if snapshot.values:
            if snapshot.values["identity"] != identity:
                raise ValueError("Checkpoint input mismatch")
            if not snapshot.next:
                return snapshot.values
            if snapshot.interrupts and not acknowledge:
                return snapshot.values
            payload = Command(resume=acknowledge) if snapshot.interrupts else None
        else:
            if acknowledge:
                raise ValueError("No paused review found")
            payload = {"identity": identity, "pause": pause}
        flow.invoke(payload, config, durability="sync")
        return flow.get_state(config).values
