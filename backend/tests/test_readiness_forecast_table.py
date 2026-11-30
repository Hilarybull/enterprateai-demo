from app.modules.readiness import materials


def test_saved_structured_suggestions_are_readable_and_preserve_approval_status():
    import json
    raw = json.dumps([{'id':'private-record-id','risk':'Power interruption', 'action':'Plan backup power'}])
    content = {'title':'Team summary','sections':[{'heading':'Suggestions awaiting approval',
        'paragraphs':[], 'gaps':[], 'items':[{'label':'Risks','value':raw,'note':'Proposed only; awaiting approval'}]}]}
    shown = materials.tabular_content(content)
    value = shown['sections'][0]['items'][0]['value']
    assert value == 'Risk: Power interruption\nAction: Plan backup power'
    text = materials.to_text(content)
    assert 'private-record-id' not in text and '[{' not in text
    assert 'Proposed only; awaiting approval' in text
    assert content['sections'][0]['items'][0]['value'] == raw
    assert materials.to_pdf(content).startswith(b'%PDF')


def test_funding_fills_missing_planning_proposals_without_fabricating_ownership(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock
    from app.modules.agent import research
    monkeypatch.setattr(research, '_draft_once', AsyncMock(return_value={}))
    fallback = AsyncMock(return_value={'team.gaps':'Proposed backup cover for review'})
    monkeypatch.setattr(research, 'draft_estimates', fallback)
    result = asyncio.run(research.draft_case_fields(object(), 'need_funding', {},
        only={'team.gaps':'Gaps', 'ownership':'Actual ownership'}))
    assert result == {'team.gaps':'Proposed backup cover for review'}
    assert fallback.call_args.args[3] == {'team.gaps':'Gaps'}


def saved_content():
    return {"title": "Monthly cash forecast", "sections": [{"heading": "Monthly cash forecast", "paragraphs": [], "gaps": [], "items": [
        {"label": "Opening cash", "value": "GBP 600.00", "note": "2026-11-01"},
        {"label": "Nov 2026", "value": "Opening cash: GBP 600.00\nTrading receipts: GBP 600.00\nFinancing receipts: GBP 0.00\nPayments: GBP 10,200.00\nClosing cash: GBP -9,000.00", "note": "Basis: forecast"}]}]}


def test_existing_forecast_documents_become_tables_without_changing_saved_content():
    original = saved_content()
    table = materials.tabular_content(original)["sections"][0]
    assert table["table"]["rows"] == [["Nov 2026", "GBP 600.00", "GBP 600.00", "GBP 0.00", "GBP 10,200.00", "GBP -9,000.00", "forecast"]]
    assert len(table["items"]) == 1
    assert "table" not in original["sections"][0]
    assert "| Month | Opening cash |" in materials.to_text(original)
    assert materials.to_pdf(original).startswith(b"%PDF")
    assert materials.to_pdf(original, materials.to_text(original)).startswith(b"%PDF")
