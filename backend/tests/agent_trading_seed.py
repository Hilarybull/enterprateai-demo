"""A trading business for the agent tests and the PRD probe (docs/agent-audit/04): invoices paid and unpaid, running costs,
two staff, a loan, an RFP with four vendor proposals, requests for a quotation and an enquiry. The clock is 1 Oct 2026 (T0).

Hand-checked figures:
  money received (paid invoices)  BrightTech 12,000 + 6,000, Northwind 3,000, Greenfield 2,000              = 23,000
  paid out                        rent 3 x 1,500, software 3 x 200, loan repayment 500                       =  5,600
  cash on record                  23,000 - 5,600                                                              = 17,400
  sales by customer, 12 months    BrightTech 24,000 (incl. the unpaid 6,000), Greenfield 11,000, Northwind 3,000 = 38,000
                                  BrightTech is 63.2% of sales
  overdue on 1 Oct                BrightTech's INV-5 (6,000, due 25 Sep)
"""

STAFF = [{"id": "e1", "name": "Ann", "salary_amount": 2500, "salary_frequency": "monthly"},
         {"id": "e2", "name": "Bo", "salary_amount": 2500, "salary_frequency": "monthly"}]

INVOICES = [
    {"id": "i1", "reference": "INV-1", "customer_name": "BrightTech Ltd", "total_amount": 12000, "status": "paid", "issued_at": "2026-07-01", "due_date": "2026-07-31", "paid_at": "2026-08-20"},
    {"id": "i2", "reference": "INV-2", "customer_name": "BrightTech Ltd", "total_amount": 6000, "status": "paid", "issued_at": "2026-08-01", "due_date": "2026-08-31", "paid_at": "2026-08-30"},
    {"id": "i3", "reference": "INV-3", "customer_name": "Northwind Foods", "total_amount": 3000, "status": "paid", "issued_at": "2026-08-15", "due_date": "2026-09-14", "paid_at": "2026-09-14"},
    {"id": "i4", "reference": "INV-4", "customer_name": "Greenfield Cleaning", "total_amount": 2000, "status": "paid", "issued_at": "2026-09-01", "due_date": "2026-10-01", "paid_at": "2026-09-20"},
    {"id": "i5", "reference": "INV-5", "customer_name": "BrightTech Ltd", "total_amount": 6000, "status": "sent", "issued_at": "2026-09-10", "due_date": "2026-09-25"},
    {"id": "i6", "reference": "INV-6", "customer_name": "Greenfield Cleaning", "total_amount": 9000, "status": "sent", "issued_at": "2026-09-20", "due_date": "2026-10-20"},
]

EXPENSES = [
    *[{"id": f"r{m}", "vendor_name": "Office Lets", "description": "Rent", "category": "rent", "amount": 1500, "total_amount": 1500, "status": "paid",
       "date": f"2026-{m:02d}-05"} for m in (7, 8, 9)],
    *[{"id": f"s{m}", "vendor_name": "SoftCo", "description": "Software", "category": "software", "amount": 200, "total_amount": 200, "status": "paid",
       "date": f"2026-{m:02d}-10"} for m in (7, 8, 9)],
    {"id": "l9", "vendor_name": "City Bank", "description": "Loan repayment", "category": "loan repayment", "amount": 500, "total_amount": 500, "status": "paid",
     "date": "2026-09-15"},
]

RFP = {"id": "r1", "title": "Website development", "description": "A new company website", "status": "PUBLISHED", "sourcing_kind": "RFP",
       "requirements": [{"text": "Responsive design for mobile", "mandatory": True, "weight": 2},
                        {"text": "Content management system", "weight": 1},
                        {"text": "Hosting and support for 12 months", "weight": 1}]}


def _proposal(pid, name, answers, summary):
    return {"id": pid, "request_id": "r1", "status": "SUBMITTED", "proposer_name": name, "title": f"{name} proposal", "summary": summary,
            "requirement_responses": [{"requirement": r, "response": a} for r, a in answers]}


PROPOSALS = [
    _proposal("p1", "PixelWorks", [("Responsive design for mobile", "Yes, every page"), ("Content management system", "WordPress"),
                                    ("Hosting and support for 12 months", "Included for 12 months")], "Total price £8,500, delivered in 6 weeks."),
    _proposal("p2", "WebCraft", [("Responsive design for mobile", "Yes"), ("Content management system", "Our own editor")],
              "Total price £6,900, delivered in 8 weeks."),
    _proposal("p3", "CodeNest", [("Responsive design for mobile", "Yes"), ("Content management system", "Headless CMS"),
                                  ("Hosting and support for 12 months", "Yes, 12 months")], "Total price £11,000, delivered in 5 weeks."),
    _proposal("p4", "QuickSites", [("Content management system", "Templates")], "Total price £4,000, delivered in 3 weeks."),
]

RFQS = [
    {"id": "q1", "customer_name": "Dana Lee", "customer_company": "Harbour Hotels", "items": [{"name": "Strategy Workshop", "quantity": 2}],
     "status": "pending", "needed_by": "2026-10-05", "created_at": "2026-09-29"},
    {"id": "q2", "customer_name": "Sam Ojo", "customer_company": "Lagos Logistics", "items": [{"name": "Financial Review", "quantity": 1}],
     "status": "pending", "needed_by": "2026-11-20", "created_at": "2026-09-30"},
    {"id": "q3", "customer_name": "Kim Park", "items": [{"name": "Strategy Workshop", "quantity": 1}], "status": "responded", "created_at": "2026-09-01"},
]


def seed(env, business="A"):
    import copy
    d = env.businesses[business]["data"]
    d["catalogue"]["customers"] = [{"id": "c1", "name": "BrightTech Ltd", "email": "buyer@brighttech.test", "payment_terms": 14},
                                   {"id": "c2", "name": "Greenfield Cleaning", "email": "accounts@greenfield.test"},
                                   {"id": "c3", "name": "Northwind Foods", "email": "ap@northwind.test"}]
    d["catalogue"]["employees"] = copy.deepcopy(STAFF)
    d["financials"]["invoices"] = copy.deepcopy(INVOICES)
    d["financials"]["expenses"] = copy.deepcopy(EXPENSES)
    d["financials"]["rfq_requests"] = copy.deepcopy(RFQS)
    d["proposal_requests"] = [copy.deepcopy(RFP)]
    d["proposal_inbox"] = copy.deepcopy(PROPOSALS)
    d["workspace_profile"] = {**d.get("workspace_profile", {}), "country": "United Kingdom", "company_size": "2-5"}
    env.store.enquiries["en1"] = {"id": "en1", "business_id": business, "sender_name": "Greenfield Cleaning", "sender_email": "accounts@greenfield.test",
                                  "body": "We need a new website that our customers can book cleans on, ideally live before Christmas.",
                                  "created_at": "2026-09-28T10:00:00+00:00", "status": "new"}
    return d
