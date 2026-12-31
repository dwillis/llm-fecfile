import re

import llm
import pytest
from click.testing import CliRunner
from llm.cli import cli
from llm.plugins import load_plugins, pm

from llm_fecfile import FEC, fragments, templates

JSON_TEMPLATES = {"donors": "donors", "spending": "payments", "flags": "flags"}


class RecordingModel(llm.Model):
    model_id = "fec-recorder"
    can_stream = False
    supports_tools = True
    supports_schema = True

    def __init__(self):
        self.prompts = []

    def execute(self, prompt, stream, response, conversation):
        self.prompts.append(prompt)
        yield "{}"


@pytest.fixture
def recorder(monkeypatch, tmp_path, f3x_filing):
    """A fake model registered with llm, so templates run through the real CLI."""
    monkeypatch.setenv("LLM_USER_PATH", str(tmp_path))
    monkeypatch.setattr(fragments, "get_filing", lambda filing_id: f3x_filing)
    load_plugins()
    model = RecordingModel()

    class Plugin:
        @llm.hookimpl
        def register_models(self, register):
            register(model)

    pm.register(Plugin(), name="fec-recorder")
    yield model
    pm.unregister(name="fec-recorder")


@pytest.mark.parametrize("name", ["analyze", *JSON_TEMPLATES])
def test_template_runs_from_cli_without_a_typed_prompt(recorder, name):
    result = CliRunner().invoke(
        cli, ["-m", "fec-recorder", "-t", f"fec:{name}", "-f", "fec:1234567/summary"]
    )
    assert result.exit_code == 0, result.output
    (prompt,) = recorder.prompts
    assert "FEC_top_contributions" in [tool.name for tool in prompt.tools]
    assert "UTAH REPUBLICAN PARTY" in prompt.prompt
    assert prompt.system
    assert bool(prompt.schema) == (name in JSON_TEMPLATES)


@pytest.mark.parametrize("name", ["donors", "spending"])
@pytest.mark.parametrize("typed,shown", [(["Only Virginia"], "Only Virginia"), ([], "None")])
def test_request_is_labeled_so_it_stands_apart_from_filing_data(recorder, name, typed, shown):
    args = ["-m", "fec-recorder", "-t", f"fec:{name}", "-f", "fec:1234567/summary", *typed]
    result = CliRunner().invoke(cli, args)
    assert result.exit_code == 0, result.output
    assert recorder.prompts[0].prompt.endswith(f"USER REQUEST: {shown}")


def test_typed_question_reaches_analyze_unchanged(recorder):
    CliRunner().invoke(cli, ["-m", "fec-recorder", "-t", "fec:analyze", "Any big debts?"])
    assert recorder.prompts[0].prompt == "Any big debts?"


@pytest.mark.parametrize("name,key", JSON_TEMPLATES.items())
def test_json_template_returns_rows_tied_to_a_filing(name, key):
    schema = templates.fec_template_loader(name).schema_object
    row = schema["properties"][key]["items"]
    assert "filing_id" in row["properties"]
    # Some providers reject schemas unless every property is required
    for obj in (schema, row):
        assert set(obj["required"]) == set(obj["properties"])
        assert obj["additionalProperties"] is False


def test_dollar_amounts_survive_template_interpolation():
    _, system = templates.fec_template_loader("donors").evaluate("")
    assert "$200" in system
    assert "$$" not in system


def test_unknown_template_lists_available_names():
    with pytest.raises(ValueError, match="analyze, donors, flags, spending"):
        templates.fec_template_loader("bogus")


def test_templates_do_not_share_mutable_state():
    templates.fec_template_loader("donors").schema_object["properties"].clear()
    assert templates.fec_template_loader("donors").schema_object["properties"]


def test_loader_is_listed_with_its_templates():
    load_plugins()
    result = CliRunner().invoke(cli, ["templates", "loaders"])
    assert "fec:" in result.output
    for name in ["analyze", *JSON_TEMPLATES]:
        assert name in result.output


def test_fragment_states_filing_id_so_tools_can_use_it(monkeypatch, f3x_filing):
    monkeypatch.setattr(fragments, "get_filing", lambda filing_id: f3x_filing)
    assert "FILING ID: 1234567" in str(fragments.fec_fragment_loader("1234567/summary"))


def test_spending_covers_shared_expenses():
    template = templates.fec_template_loader("spending")
    row = template.schema_object["properties"]["payments"]["items"]
    assert "H4" in row["properties"]["schedule"]["enum"]
    assert "H4" in template.system


@pytest.mark.parametrize("name", JSON_TEMPLATES)
def test_date_format_is_not_given_as_a_copyable_placeholder(name):
    # gpt-4.1-mini returned the literal string "YYYY-MM-DD" when it had no date
    assert "YYYY-MM-DD" not in templates.fec_template_loader(name).system


@pytest.mark.parametrize("name", ["analyze", *JSON_TEMPLATES])
def test_filtered_questions_must_use_real_tools(name):
    # gpt-5.4-mini invented a donor when a match fell outside the top 20 table
    system = templates.fec_template_loader(name).system
    assert "must call" in system
    available = {tool.name for tool in FEC().tools()}
    mentioned = set(re.findall(r"FEC_\w+", system))
    assert mentioned and mentioned <= available
