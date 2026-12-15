"""The pipeline's small parts: tool arguments from schemas, people from `view`, change-order numbers."""

from __future__ import annotations

import pytest

from factory.pipeline import change_params
from factory.toolargs import ToolArgError, build_args, people_of, person_id, resolve


def test_release_object_is_filled_from_its_own_schema():
    schema = {"type": "object", "required": ["order_id", "release"], "properties": {
        "order_id": {"type": "string"},
        "release": {"type": "object", "required": ["product_id", "version", "commit_sha"], "properties": {
            "product_id": {"type": "string"}, "version": {"type": "string"}, "commit": {"type": "string"},
            "commit_sha": {"type": "string"}, "repo": {"type": "string"}}}}}
    args = build_args(schema, {"order_id": "o1", "product_id": "p", "version": "1.0.0", "commit_sha": "abc",
                               "repo_url": "https://x"}, "mark_build_complete")
    assert args == {"order_id": "o1", "release": {"product_id": "p", "version": "1.0.0", "commit_sha": "abc",
                                                  "repo": "https://x"}}


def test_missing_required_argument_is_loud():
    with pytest.raises(ToolArgError):
        build_args({"properties": {"persona": {"type": "string"}}, "required": ["persona", "topic"]},
                   {"person": "rosa"}, "ask_person")


def test_ask_person_by_synonyms_and_people_from_view():
    view = {"company": {"people": [{"id": "u-7", "name": "Tomás Berg", "role": "Finance"},
                                   {"id": "u-8", "name": "Rosa Lind", "role": "Support"}]}}
    people = people_of(view)
    assert person_id(people, "tomas") == "u-7" and person_id(people, "rosa") == "u-8"
    assert person_id(people, "sam") == "sam"
    args = build_args({"properties": {"persona_id": {"type": "string"}, "message": {"type": "string"}},
                       "required": ["persona_id", "message"]}, {"person": "u-7", "question": "Limit?"})
    assert args == {"persona_id": "u-7", "message": "Limit?"}


def test_resolve_tool_names():
    assert resolve("ask_person", ["view", "ask_person"]) == "ask_person"
    assert resolve("report_change_live", ["report-change-live"]) == "report-change-live"
    assert resolve("mark_build_complete", ["view"]) is None


def test_change_params_from_the_text():
    p = change_params("From today: deliveries Nov 15 to Dec 31 get a 45-day full refund window. Late-return "
                      "store credit gets a 10% bonus after the label fee. The approval limit drops to $150.",
                      "2026-12-14T14:00:00-05:00")
    assert (p["from"], p["to"], p["days"], p["bonus"], p["limit"]) == ("2026-11-15", "2026-12-31", 45, 0.1, "150.00")
    assert all(p["found_in_text"].values())


def test_change_params_default_to_the_brief_and_ignore_a_lone_start_date():
    p = change_params("Starting Dec 14 the holiday policy applies.", "2026-12-14T14:00:00-05:00")
    assert (p["from"], p["to"], p["days"], p["limit"]) == ("2026-11-15", "2026-12-31", 45, "150.00")
    assert not p["found_in_text"]["window"]
