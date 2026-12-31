"""llm templates for common filing questions, used as `llm -t fec:<name>`."""

import llm

from .fragments import RESPONSE_STYLE

_COMMON = """You analyze Federal Election Commission (FEC) campaign finance filings.

Filings may be supplied in the prompt, each marked with a FILING ID. Use the FEC tools with \
that ID to look up records that are not in the prompt, or to find a committee and its filings \
by name. If no filing is supplied or named, say so rather than guessing.

The tables in a filing often show only the largest records; each heading says how many are not \
shown. When a question is limited to certain records, such as one state, name, purpose, date \
range or amount, you must call FEC_search_contributions or FEC_search_payments with those \
limits before answering, even if some matches are already visible. Answer from the result of \
that call. Never fill in a record you expect to exist but have not seen.

Take totals and rankings from the aggregate tables or the tools, not from adding up a partial \
list of records. Only report names, amounts and dates that appear in the data. Contributions \
and expenditures are generally itemized only above $200, so itemized records may not add up \
to the filing's totals."""

# llm fills in $input, which is "None" when nothing was typed
_REQUEST_PROMPT = "USER REQUEST: $input"

_LIST_TASK = """The prompt ends with a USER REQUEST line, after any filing data.

If USER REQUEST is None, list the 10 largest {records}: call {tool} with a limit of 10 and no \
filters.

Otherwise the request replaces that default. Call {tool} with filters matching the request, \
even if some matching {records} are visible in the filing's tables, because those tables are \
incomplete.

Either way, return every record from the tool result, in the same order, and no others."""

_JSON_RULES = """Return only data matching the schema. This replaces any response style \
instructions included with a filing. Set filing_id to the FILING ID each row came from. Use \
an empty string for any text value that is not available. Copy dates exactly as the data shows \
them. Amounts are plain dollar numbers. If the filing has no relevant records, return an empty list."""


def _rows_schema(key, **columns):
    """Schema for an object holding one list of rows. Every property is
    required because some providers reject schemas with optional ones."""
    properties = {"filing_id": {"type": "string"}, **columns}
    row = {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {key: {"type": "array", "items": row}},
        "required": [key],
        "additionalProperties": False,
    }


def _text(description=None):
    return {"type": "string", **({"description": description} if description else {})}


def _analyze():
    return _COMMON + "\n\n" + "\n".join(RESPONSE_STYLE), None


def _donors():
    task = _LIST_TASK.format(tool="FEC_search_contributions", records="contributions")
    schema = _rows_schema(
        "donors",
        name=_text("Contributor as listed in the filing"),
        amount={"type": "number"},
        date=_text(),
        city=_text(),
        state=_text("Two-letter code"),
    )
    return "\n\n".join([_COMMON, task, _JSON_RULES]), schema


def _spending():
    task = _LIST_TASK.format(tool="FEC_search_payments", records="payments") + (
        " Payments cover disbursements (Schedule B), independent expenditures (Schedule E) "
        "and shared operating expenses (Schedule H4)."
    )
    schema = _rows_schema(
        "payments",
        recipient=_text("Payee as listed in the filing"),
        amount={"type": "number"},
        date=_text(),
        purpose=_text("Purpose as described in the filing"),
        schedule={"type": "string", "enum": ["B", "E", "H4"]},
    )
    return "\n\n".join([_COMMON, task, _JSON_RULES]), schema


def _flags():
    task = (
        "List aspects of the filing that a campaign finance reporter should look at more "
        "closely, most notable first. Examples are spending far above receipts, large debts, "
        "money concentrated in a few donors or vendors, and vague purposes on large payments. "
        "Low or no activity is not unusual by itself. These are leads to check, not findings: "
        "do not allege wrongdoing, and cite the specific figures behind each one."
    )
    schema = _rows_schema(
        "flags",
        issue=_text("What stands out, in one sentence"),
        evidence=_text("The specific names, amounts and dates from the filing"),
    )
    return "\n\n".join([_COMMON, task, _JSON_RULES]), schema


TEMPLATES = {
    "analyze": _analyze,
    "donors": _donors,
    "flags": _flags,
    "spending": _spending,
}


def fec_template_loader(name):
    """Analyze FEC filings, with the FEC tools enabled.

    fec:analyze   Plain-language analysis of a filing
    fec:donors    Largest contributions, as JSON
    fec:flags     Aspects of a filing worth a closer look, as JSON
    fec:spending  Largest payments, as JSON
    """
    if name not in TEMPLATES:
        raise ValueError(
            f"Unknown FEC template '{name}'. Use one of: {', '.join(sorted(TEMPLATES))}."
        )
    system, schema = TEMPLATES[name]()
    return llm.Template(
        name=f"fec:{name}",
        # llm treats $ as the start of a template variable, so escape dollar amounts
        system=system.replace("$", "$$"),
        prompt=_REQUEST_PROMPT if name in ("donors", "spending") else None,
        schema_object=schema,
        tools=["FEC"],
    )
