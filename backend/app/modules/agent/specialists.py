"""The seven specialist agents of the PRD "EnterprateAI as an AI Agent", as code (agent audit G11, step 3).

Each specialist owns a set of capabilities (workflows, direct analyses, or a specialist conversation). The coordinator assigns
every task to the specialist that owns it and the executor refuses a task whose capability the assigned specialist doesn't own
(tool limits per specialist). A specialist can ask the coordinator for another specialist's work through ``needs``: for
example Quote-to-Cash needs a customer on record, which Business Operations creates.

Nothing here runs anything: it is the registry the planner, the executor and the chat coordinator read.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Specialist:
    key: str
    number: int
    name: str
    remit: str
    capabilities: tuple[str, ...]
    # Work this specialist needs from another before it can start, asked of the coordinator: need -> capability that meets it
    needs: dict[str, str] = field(default_factory=dict)


SPECIALISTS: tuple[Specialist, ...] = (
    Specialist("planning_launch", 1, "Business Planning & Launch",
               "Assess business ideas, write business plans, prepare launch and registration checklists.",
               ("idea_assessment", "idea_validation", "business_plan_draft", "launch_checklist", "registration_checklist",
                "launch_evidence_gaps", "market_size", "readiness_refresh")),
    Specialist("enquiry_proposal", 2, "Customer Enquiry & Proposal",
               "Find and review customer enquiries, answer service questions, draft proposals.",
               ("enquiry_lookup", "service_answer", "new_proposal", "sales_letter_draft"),
               needs={"customer": "add_customer"}),
    Specialist("quote_to_cash", 3, "Quote-to-Cash",
               "Quotations, invoices, payment reminders, receipts, credit notes and contracts.",
               ("enquiry_to_quote", "new_invoice", "quote_to_cash", "payment_followup", "receipt_send", "credit_note", "new_contract",
                "record_payment"),
               needs={"customer": "add_customer"}),
    Specialist("operations", 4, "Business Operations",
               "Customers, vendors, catalogue items, expenses, supplier bills, purchase orders and record quality.",
               ("add_customer", "add_vendor", "add_catalogue_item", "record_expense", "supplier_bill", "new_purchase_order",
                "update_record", "record_gaps", "records_question")),
    Specialist("procurement_marketplace", 5, "Sales, Procurement & Marketplace",
               "RFQs and RFPs, supplier matching, vendor proposal comparison, tenders and the Marketplace.",
               ("procurement", "proposal_comparison", "rfq_opportunities", "marketplace_profile", "marketplace_offering")),
    Specialist("funding", 6, "Funding Readiness",
               "Funding readiness, how much to raise and why, investor and lender materials.",
               ("funding_readiness", "funding_pack_draft", "funding_need")),
    Specialist("intelligence", 7, "Business Intelligence & Simulation",
               "Survival risk early warning, health checks, scenarios and simulations, pricing, risks, and why the numbers move.",
               ("survival_risk", "health_check", "hire_comparison", "price_change", "cash_vs_sales", "risk_check", "scenario_help", "price_test",
                "risk_concentration", "capacity_check", "expansion_scenario", "offer_review", "client_loss", "expansion_check")),
)

BY_KEY = {s.key: s for s in SPECIALISTS}
OWNER = {cap: s for s in SPECIALISTS for cap in s.capabilities}


def owner_of(capability: str) -> Specialist | None:
    return OWNER.get(capability)


def label(capability: str) -> str:
    s = owner_of(capability)
    return f"Agent {s.number}, {s.name}" if s else "the Agent"


def check(specialist_key: str | None, capability: str) -> Specialist:
    """The specialist that may run ``capability``. A task given to the wrong specialist is reassigned to the owner (the
    coordinator decides who does what, never a specialist reaching outside its remit); an unknown capability is refused."""
    owner = owner_of(capability)
    if owner is None:
        raise PermissionError(f"No specialist owns '{capability}'.")
    return owner


def catalogue() -> list[dict]:
    """For the coordinator's instructions: who does what."""
    return [{"specialist": s.key, "agent": s.number, "name": s.name, "does": s.remit} for s in SPECIALISTS]
