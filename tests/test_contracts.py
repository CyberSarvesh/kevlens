import pytest
import yaml

from kevlens.contracts import STARTER, load, parse
from kevlens.errors import ContractError


def p(text: str):
    return parse(yaml.safe_load(text), "k.yaml")


def test_starter_contract_is_valid():
    c = p(STARTER)
    (s,) = c.sections
    assert s.name == "ctrl_loop"
    assert s.period_us == 2000 and s.deadline_us == 1000
    assert {l.key for l in s.limits} == {"max_start_latency_us", "p99_exec_us"}


def test_limit_keys_are_decoded():
    c = p("version: 1\nsections:\n  a:\n    period_us: 100\n    p999_response_us: 90\n    max_period_us: 120\n")
    lims = {(l.stat, l.metric): l.value_us for l in c.sections[0].limits}
    assert lims == {("p999", "response"): 90.0, ("max", "period"): 120.0}


def test_section_matches_by_name_or_id():
    c = p("version: 1\nsections:\n  '#7':\n    max_exec_us: 5\n  loop:\n    max_exec_us: 5\n")
    assert c.for_section(7, "whatever").name == "#7"
    assert c.for_section(1, "loop").name == "loop"
    assert c.for_section(2, "other") is None


@pytest.mark.parametrize("text, msg", [
    ("sections: {a: {max_exec_us: 1}}", "version"),
    ("version: 2\nsections: {a: {max_exec_us: 1}}", "version"),
    ("version: 1", "sections"),
    ("version: 1\nsections: {a: {max_exce_us: 1}}", "unknown key 'max_exce_us'"),
    ("version: 1\nsections: {a: {max_exec_us: fast}}", "must be a number"),
    ("version: 1\nsections: {a: {max_exec_us: -1}}", "negative"),
    ("version: 1\nsections: {a: {allowed_misses: 1.5}}", "whole number"),
    ("version: 1\nsections: {a: {max_start_latency_us: 5}}", "needs period_us"),
    ("version: 1\nsections: {a: {period_us: 0}}", "greater than 0"),
    ("version: 1\nextra: 1\nsections: {a: {max_exec_us: 1}}", "unknown top-level"),
])
def test_invalid_contracts_are_rejected_with_a_reason(text, msg):
    with pytest.raises(ContractError, match=msg):
        p(text)


def test_missing_file_hints_at_init(tmp_path):
    with pytest.raises(ContractError) as e:
        load(tmp_path / "nope.yaml")
    assert "kevlens init" in e.value.hint


def test_bad_yaml(tmp_path):
    f = tmp_path / "k.yaml"
    f.write_text("version: 1\nsections: [\n")
    with pytest.raises(ContractError, match="not valid YAML"):
        load(f)
