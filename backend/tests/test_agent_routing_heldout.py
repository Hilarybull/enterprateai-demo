"""The held-out routing set (agent_routing_heldout.py): how often the coordinator plans the right capability, with no model.
The accuracy is printed; the test fails below BAR. Misses are listed so the team can see what the rules don't yet read
(with a model configured, the chat conductor and coordinator.place handle what the rules miss)."""
from datetime import date

from agent_routing_heldout import HELDOUT
from app.modules.agent import planner

BAR = 0.9


def planned(text: str) -> str | None:
    p = planner.plan(text, date(2026, 10, 1))
    if not p.tasks:
        return None
    cap = p.tasks[0].capability
    return "funding_readiness" if cap == "funding_readiness_raise" else cap


def test_held_out_routing_accuracy():
    misses = [(text, want, planned(text)) for text, want in HELDOUT if planned(text) != want]
    accuracy = 1 - len(misses) / len(HELDOUT)
    print(f"\nheld-out routing: {len(HELDOUT) - len(misses)}/{len(HELDOUT)} = {accuracy:.0%}")
    for text, want, got in misses:
        print(f"  MISS {text!r}: wanted {want}, planned {got}")
    assert accuracy >= BAR, misses


FRESH_BAR = 0.8


def test_fresh_routing_accuracy():
    """The set written after the rules were last widened (never tuned on). Lower bar: it measures generalisation."""
    from agent_routing_heldout import FRESH
    misses = [(text, want, planned(text)) for text, want in FRESH if planned(text) != want]
    accuracy = 1 - len(misses) / len(FRESH)
    print(f"\nfresh routing: {len(FRESH) - len(misses)}/{len(FRESH)} = {accuracy:.0%}")
    for text, want, got in misses:
        print(f"  MISS {text!r}: wanted {want}, planned {got}")
    assert accuracy >= FRESH_BAR, misses


UNSEEN_BAR = 0.7


def test_unseen_routing_accuracy():
    """Measured once, never tuned on: the honest held-out score (recorded in docs/agent-audit/04-complete.md)."""
    from agent_routing_heldout import UNSEEN
    misses = [(text, want, planned(text)) for text, want in UNSEEN if planned(text) != want]
    accuracy = 1 - len(misses) / len(UNSEEN)
    print(f"\nunseen routing: {len(UNSEEN) - len(misses)}/{len(UNSEEN)} = {accuracy:.0%}")
    for text, want, got in misses:
        print(f"  MISS {text!r}: wanted {want}, planned {got}")
    assert accuracy >= UNSEEN_BAR, misses


def test_hidden_routing_is_measured_and_noise_is_never_routed():
    """HIDDEN was written before the routing model was first run and never used to tune anything. Its first score
    (rules 5/24; rules + routing model 9/24) is recorded in docs/agent-audit/04-complete.md: indirect wording needs the AI
    model path. This keeps it from getting worse, and checks that small talk is never turned into a task."""
    from agent_routing_heldout import HIDDEN
    hits = sum(planned(text) == want for text, want in HIDDEN)
    print(f"\nhidden routing (no AI model): {hits}/{len(HIDDEN)}")
    assert hits >= 9
    for chat in ("hello", "thanks!", "who are you", "my name is Sam", "ok great", "tell me a joke", "I'm tired today"):
        assert planned(chat) is None, chat
