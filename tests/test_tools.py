import json

import pytest

from llm_fecfile import tools


@pytest.fixture(autouse=True)
def patch_get_filing(monkeypatch):
    store = {}
    monkeypatch.setattr(tools, "get_filing", lambda filing_id: store.get(filing_id))
    return store


def test_filing_summary(patch_get_filing, f3x_filing):
    patch_get_filing["1234567"] = f3x_filing
    fec = tools.FEC()
    result = json.loads(fec.filing_summary("1234567"))
    assert result["committee_id"] == "C00089482"
    assert result["status"] == "Original Filing"
    assert result["total_receipts"] == 42655.80


def test_filing_summary_not_found_raises(patch_get_filing):
    fec = tools.FEC()
    with pytest.raises(ValueError, match="was not found"):
        fec.filing_summary("9999999")


def test_top_contributions_sorted_by_amount(patch_get_filing, f3x_filing):
    patch_get_filing["1234567"] = f3x_filing
    fec = tools.FEC()
    result = json.loads(fec.top_contributions("1234567", n=1))
    assert len(result) == 1
    assert result[0]["contributor"] == "Utah State Tax Check Off"
    assert result[0]["amount"] == 11729.0


def test_top_disbursements_sorted_by_amount(patch_get_filing, f3x_filing):
    patch_get_filing["1234567"] = f3x_filing
    fec = tools.FEC()
    result = json.loads(fec.top_disbursements("1234567", n=1))
    assert result[0]["recipient"] == "Trump National Doral Hotel"


def test_contributions_from_state(patch_get_filing, f3x_filing):
    patch_get_filing["1234567"] = f3x_filing
    fec = tools.FEC()
    result = json.loads(fec.contributions_from_state("1234567", "va"))
    assert result["count"] == 1
    assert result["contributions"][0]["contributor"] == "Adams, Gregory"


def test_contributions_over_amount(patch_get_filing, f3x_filing):
    patch_get_filing["1234567"] = f3x_filing
    fec = tools.FEC()
    result = json.loads(fec.contributions_over("1234567", 2000))
    assert len(result) == 1
    assert result[0]["contributor"] == "Utah State Tax Check Off"


def test_disbursements_by_purpose(patch_get_filing, f3x_filing):
    patch_get_filing["1234567"] = f3x_filing
    fec = tools.FEC()
    result = json.loads(fec.disbursements_by_purpose("1234567", "training"))
    assert result["count"] == 1
    assert result["disbursements"][0]["recipient"] == "Trump National Doral Hotel"


def test_schedule_counts(patch_get_filing, f3x_filing):
    patch_get_filing["1234567"] = f3x_filing
    fec = tools.FEC()
    result = json.loads(fec.schedule_counts("1234567"))
    assert result == {"Schedule A": 2, "Schedule B": 2}


def test_search_committees_delegates_to_fec_api(monkeypatch):
    monkeypatch.setattr(
        tools.fec_api,
        "search_committees",
        lambda query, limit: [{"committee_id": "C00089482", "name": query}],
    )
    fec = tools.FEC()
    result = json.loads(fec.search_committees("utah gop"))
    assert result[0]["committee_id"] == "C00089482"


def test_committee_filings_delegates_to_fec_api(monkeypatch):
    captured = {}

    def fake_committee_filings(committee_id, form_type=None, limit=10):
        captured["args"] = (committee_id, form_type, limit)
        return [{"file_number": 123}]

    monkeypatch.setattr(tools.fec_api, "committee_filings", fake_committee_filings)
    fec = tools.FEC()
    result = json.loads(fec.committee_filings("C00089482", form_type="F3X"))
    assert result == [{"file_number": 123}]
    assert captured["args"] == ("C00089482", "F3X", 10)


def test_shared_expenses_sorted_and_filtered(patch_get_filing, shared_expense_filing):
    patch_get_filing["1234567"] = shared_expense_filing
    fec = tools.FEC()
    (top,) = json.loads(fec.shared_expenses("1234567", n=1))
    assert top == {
        "recipient": "NationBuilder",
        "amount": 4398.97,
        "federal_share": 659.85,
        "purpose": "Software",
        "date": "2025-05-30",
    }
    (match,) = json.loads(fec.shared_expenses("1234567", keyword="PRINTING"))
    assert match["recipient"] == "Deseret News"


@pytest.mark.parametrize(
    "filters,expected",
    [
        ({}, ["Utah State Tax Check Off", "Adams, Gregory"]),
        ({"state": "va"}, ["Adams, Gregory"]),
        ({"name": "gregory adams"}, ["Adams, Gregory"]),
        ({"city": "salt lake"}, ["Utah State Tax Check Off"]),
        ({"max_amount": 1650}, ["Adams, Gregory"]),
        ({"min_amount": 1650.01}, ["Utah State Tax Check Off"]),
        ({"start_date": "2025-05-14", "end_date": "2025-05-14"}, ["Utah State Tax Check Off"]),
        ({"state": "VA", "min_amount": 5000}, []),
    ],
)
def test_search_contributions_filters(patch_get_filing, f3x_filing, filters, expected):
    patch_get_filing["1234567"] = f3x_filing
    result = json.loads(tools.FEC().search_contributions("1234567", **filters))
    assert [r["contributor"] for r in result["records"]] == expected
    assert result["matches"] == len(expected)
    assert result["total"] == sum(r["amount"] for r in result["records"])


def test_search_payments_covers_schedules_b_and_h4(patch_get_filing, shared_expense_filing):
    patch_get_filing["1234567"] = shared_expense_filing
    result = json.loads(tools.FEC().search_payments("1234567", min_amount=1000))
    assert [(r["recipient"], r["schedule"]) for r in result["records"]] == [
        ("NationBuilder", "H4"),
        ("Deseret News", "H4"),
        ("Trump National Doral Hotel", "B"),
    ]


def test_search_payments_filters_by_purpose(patch_get_filing, shared_expense_filing):
    patch_get_filing["1234567"] = shared_expense_filing
    result = json.loads(tools.FEC().search_payments("1234567", purpose="software"))
    assert [r["recipient"] for r in result["records"]] == ["NationBuilder", "Google"]


def test_search_payments_covers_independent_expenditures(patch_get_filing, f24_filing):
    patch_get_filing["1234567"] = f24_filing
    result = json.loads(tools.FEC().search_payments("1234567", recipient="tko"))
    (record,) = result["records"]
    assert (record["schedule"], record["date"]) == ("E", "2026-07-01")
    assert record["candidate"] == "EL-SAYED, ABDUL"
    assert record["support_oppose"] == "S"


def test_search_reports_records_beyond_the_limit(patch_get_filing, f3x_filing):
    f3x_filing["itemizations"]["Schedule A"] *= 200  # 400 records
    patch_get_filing["1234567"] = f3x_filing
    result = json.loads(tools.FEC().search_contributions("1234567"))
    assert len(result["records"]) == 200
    assert result["matches"] == 400
    assert result["not_shown"] == 200


def test_search_rejects_unreadable_dates(patch_get_filing, f3x_filing):
    patch_get_filing["1234567"] = f3x_filing
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        tools.FEC().search_contributions("1234567", start_date="May 31")


def test_search_limit_returns_the_largest_records(patch_get_filing, shared_expense_filing):
    patch_get_filing["1234567"] = shared_expense_filing
    result = json.loads(tools.FEC().search_payments("1234567", limit=1))
    assert [r["recipient"] for r in result["records"]] == ["NationBuilder"]
    assert (result["matches"], result["not_shown"]) == (5, 4)
