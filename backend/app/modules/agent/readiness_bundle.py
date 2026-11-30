"""Case-scoped coverage for filling and pack preparation already paid for."""


def paid(data, case_id, topic="funding"):
    from app.modules.agent import research
    if topic == "funding" and int(((data.get("funding_preparation_bundles") or {}).get(str(case_id)) or {}).get("charged") or 0) > 0:
        return True
    goal = "need_funding" if topic == "funding" else "launch"
    return any(str(row.get("case_id")) == str(case_id) and row.get("goal") == goal
               and row.get("status") in ("review", "adopted") and not row.get("only") and int(row.get("charged") or 0) > 0
               for row in research._runs(data).values())


def included(data, case_id, topic="funding"):
    """A full preparation already purchased or completed under an allowed free grant."""
    if paid(data,case_id,topic):
        return True
    from app.modules.agent import research
    goal="need_funding" if topic=="funding" else "launch"
    return any(str(row.get("case_id") or "") == str(case_id) and row.get("goal") == goal
               and row.get("status") in ("review","adopted") and not row.get("only")
               for row in research._runs(data).values())
