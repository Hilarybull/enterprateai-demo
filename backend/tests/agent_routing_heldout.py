"""A held-out routing set (agent audit 04): owner requests written for this purpose, none taken from the PRD's examples, each
with the capability the coordinator should plan. Measured by tests/test_agent_routing_heldout.py, which reports the accuracy
and fails below the bar set there. New phrasings are added here, never tuned one by one in the planner.
(request, expected capability)
"""

HELDOUT = [
    # Agent 1 - planning and launch
    ("I'm thinking of opening a dog grooming salon in Leeds, is the idea any good?", "idea_assessment"),
    ("Write me a business plan for my bakery", "business_plan_draft"),
    ("Are we ready to start trading next month?", "launch_checklist"),
    ("Validate my idea for a mobile car wash", "idea_validation"),
    # Agent 2 - enquiries and proposals
    ("Pull up the enquiry from Harbour Hotels", "enquiry_lookup"),
    ("Which products do we sell?", "service_answer"),
    ("Draft a proposal for Northwind Foods for a new booking system", "new_proposal"),
    # Agent 3 - quote to cash
    ("Bill Northwind Foods £750 for the October retainer", "new_invoice"),
    ("Put together a quote for Harbour Hotels for 3 strategy workshops", "enquiry_to_quote"),
    ("Chase everyone who hasn't paid", "payment_followup"),
    ("Nudge BrightTech about their overdue invoice", "payment_followup"),
    ("Send the receipt for INV-4", "receipt_send"),
    # Agent 4 - operations
    ("Add Harbour Hotels as a new client, their email is dana@harbour.test", "add_customer"),
    ("Set up Kit Ltd as a vendor", "add_vendor"),
    ("Log £45 spent on train tickets to London", "record_expense"),
    ("Put 'Payroll Bureau' on our price list at £120", "add_catalogue_item"),
    ("Which suppliers are missing an email address?", "record_gaps"),
    # Agent 5 - procurement and marketplace
    ("Rank the bids we received for the website RFP", "proposal_comparison"),
    ("Any quote requests waiting that we could answer this week?", "rfq_opportunities"),
    ("Draft an RFQ for 200 branded mugs", "procurement"),
    ("Find me suppliers for office cleaning in Leeds", "procurement"),
    # Agent 6 - funding
    ("How much money should we raise?", "funding_need"),
    ("Prepare an investor pack", "funding_pack_draft"),
    ("We want a £50,000 bank loan, are we ready?", "funding_readiness"),
    # Agent 7 - intelligence and simulation
    ("How is the business doing overall?", "health_check"),
    ("Could we survive if Greenfield pays two months late?", "survival_risk"),
    ("Will there be enough in the bank to pay the team at the end of the month?", "survival_risk"),
    ("Is there a cash crunch coming?", "survival_risk"),
    ("What would taking on a part-time bookkeeper at £15,000 do to us?", "hire_comparison"),
    ("If we put our prices up 5%, how much business can we afford to lose?", "price_change"),
    ("We're busier than ever, so why is the bank balance going down?", "cash_vs_sales"),
    ("What if Northwind Foods stops buying from us?", "client_loss"),
    ("Do we have the money to open a second office?", "expansion_check"),
    ("What could go wrong for the business?", "risk_check"),
    ("What are the main threats to the business right now?", "risk_check"),
    # Beyond the PRD - the product's other workflows
    ("Raise a purchase order to Kit Ltd for 10 chairs", "new_purchase_order"),
    ("Issue a credit note against INV-2", "credit_note"),
    ("Write a sales letter for our new bookkeeping package", "sales_letter_draft"),
    ("Draw up a service agreement for BrightTech Ltd", "new_contract"),
    ("Check whether we have capacity for two more clients", "capacity_check"),
]


# Written after the rules above were widened on HELDOUT, and never tuned on: the honest held-out measure (agent audit 04).
# The first measured score is recorded in docs/agent-audit/04-complete.md; misses are left for the model path and the team.
FRESH = [
    ("Can you look at whether the cleaning franchise idea stacks up?", "idea_assessment"),
    ("I need a business plan to show the bank", "business_plan_draft"),
    ("Is everything in place for us to launch?", "launch_checklist"),
    ("Find the message Northwind sent us last week", "enquiry_lookup"),
    ("What do we offer customers?", "service_answer"),
    ("Invoice Harbour Hotels £2,400 for the workshop series", "new_invoice"),
    ("Quote BrightTech for a financial review", "enquiry_to_quote"),
    ("Send reminders for the late invoices", "payment_followup"),
    ("New customer: Lagos Logistics, sam@lagos.test", "add_customer"),
    ("Record that we paid £1,200 rent to Office Lets", "record_expense"),
    ("Add a 'Quarterly Review' service at £450 to the catalogue", "add_catalogue_item"),
    ("Show me customers with incomplete details", "record_gaps"),
    ("Which of the proposals we got for the website job is best?", "proposal_comparison"),
    ("Are there any RFQs open for us?", "rfq_opportunities"),
    ("Source a printer supplier near Manchester", "procurement"),
    ("How much investment do we need to grow?", "funding_need"),
    ("Put together our investor deck", "funding_pack_draft"),
    ("Assess if we're ready for a grant application", "funding_readiness"),
    ("Run a health check on the company", "health_check"),
    ("Can we meet payroll if Greenfield pays late?", "survival_risk"),
    ("Are we heading for a cash shortfall?", "survival_risk"),
    ("Should we hire an apprentice on £18,000?", "hire_comparison"),
    ("What happens to profit if we cut our prices by 15%?", "price_change"),
    ("Why does cash keep dropping when sales are up?", "cash_vs_sales"),
    ("What if we lose Northwind Foods as a client?", "client_loss"),
    ("Can our finances support opening a new branch?", "expansion_check"),
    ("List our biggest business risks", "risk_check"),
    ("Create a purchase order for 5 laptops from Kit Ltd", "new_purchase_order"),
    ("Credit INV-3 back to Northwind", "credit_note"),
    ("Prepare a contract for Harbour Hotels' monthly retainer", "new_contract"),
]


# Written after FRESH was measured (77% first time) and the rules widened on it; measured once and never tuned on (agent audit 04).
UNSEEN = [
    ("Is my idea for a vegan food truck viable?", "idea_assessment"),
    ("Draft a business plan for a nail salon", "business_plan_draft"),
    ("Have we got everything we need to open the shop?", "launch_checklist"),
    ("What services can customers buy from us?", "service_answer"),
    ("Make an invoice for Northwind Foods, £980, due in 30 days", "new_invoice"),
    ("Give Harbour Hotels a quotation for 4 financial reviews", "enquiry_to_quote"),
    ("Remind Greenfield to pay INV-6", "payment_followup"),
    ("Add a new supplier called Paper Co", "add_vendor"),
    ("I spent £85 on stationery at Ryman, log it", "record_expense"),
    ("Who in our customer list has no phone number?", "record_gaps"),
    ("Compare the supplier bids for the office fit-out", "proposal_comparison"),
    ("Show open quote requests we could reply to", "rfq_opportunities"),
    ("How much should we borrow?", "funding_need"),
    ("Are we investor ready?", "funding_readiness"),
    ("Give me an overview of how healthy the business is", "health_check"),
    ("Will we be able to pay wages next month?", "survival_risk"),
    ("Can we afford a new marketing manager at £35k?", "hire_comparison"),
    ("What if we drop our prices by 20%?", "price_change"),
    ("What if BrightTech walks away?", "client_loss"),
    ("Where is the business most exposed?", "risk_check"),
]


# Written before the small routing model (routing_model.py) was first run, and never used to build or tune it or the rules:
# the clean held-out measure of rules + model (agent audit 04).
HIDDEN = [
    ("Help me figure out if a home baking business would work", "idea_assessment"),
    ("Can you write our business plan?", "business_plan_draft"),
    ("What's left to do before we can launch?", "launch_checklist"),
    ("Look up what Harbour Hotels asked us for", "enquiry_lookup"),
    ("Tell me what we sell", "service_answer"),
    ("Send Greenfield Cleaning a bill for £640", "new_invoice"),
    ("Price up 3 workshops for Lagos Logistics", "enquiry_to_quote"),
    ("Follow up on unpaid invoices", "payment_followup"),
    ("Save Paper Co as one of our suppliers", "add_vendor"),
    ("We paid £300 for a new printer, please record it", "record_expense"),
    ("Are any customer records incomplete?", "record_gaps"),
    ("Which bidder should win the website contract?", "proposal_comparison"),
    ("Anything in the marketplace we could quote for?", "rfq_opportunities"),
    ("Work out what size of loan we need", "funding_need"),
    ("Would a lender take us seriously right now?", "funding_readiness"),
    ("How are we doing as a business?", "health_check"),
    ("Is there a risk we can't cover salaries this quarter?", "survival_risk"),
    ("Would a second engineer at £40,000 pay for itself?", "hire_comparison"),
    ("Should we charge 10% more?", "price_change"),
    ("Why is there less money in the account even though we're selling more?", "cash_vs_sales"),
    ("How bad would it be if Greenfield left us?", "client_loss"),
    ("Is now a good time financially to grow?", "expansion_check"),
    ("What keeps you up at night about our business?", "risk_check"),
    ("Order 10 desks from Kit Ltd", "new_purchase_order"),
]
