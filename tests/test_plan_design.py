"""Tests for backend/plan_design.py: case format, validation, prompt, schema, model call."""
import json

import pytest

from backend import plan_design as pd
from backend.model_client import ModelError


def element(id, tag="input", unique=True, stable=True, visible=True, enabled=True, **attrs):
    locators = [{"code": f'locator("#e{id}")', "unique": unique, "stable": stable, "match_count": 1 if unique else 2}]
    return {"id": id, "tag": tag, "text": "", "label": "", "attributes": attrs,
            "visible": visible, "enabled": enabled, "locators": locators}


INSPECTION = {
    "url": "https://example.com/login",
    "title": "Login",
    "elements": [
        element(1, placeholder="Username"),
        element(2, placeholder="Password"),
        element(3, tag="button", name="login"),
        element(4, tag="a", unique=False),            # no unique locator
        element(5, tag="button", stable=False),       # only a position-based locator
        element(6, visible=False, enabled=False),     # hidden and disabled
    ],
}


def good_case(**changes):
    case = {
        "id": "TC1",
        "title": "Wrong password is rejected",
        "steps": [
            {"action": "fill", "element_id": 1, "value": "user"},
            {"action": "fill", "element_id": 2, "value": "bad"},
            {"action": "click", "element_id": 3, "value": ""},
        ],
        "expected": [{"check": "alert_text", "element_id": None, "value": "validation failed",
                      "basis": "requirement", "confirmed": False}],
        "assumptions": [],
    }
    case.update(changes)
    return case


def plan(*cases, clarifications=()):
    return {"goal": "g", "requirements": "", "clarifications": list(clarifications), "cases": list(cases)}


def levels(problems):
    return [p["level"] for p in problems]


# ---------- validation ----------

def test_a_good_plan_has_no_problems():
    problems = pd.validate_plan(plan(good_case()), INSPECTION)
    assert problems == []
    assert pd.summarize(problems) == {"errors": 0, "to_confirm": 0, "warnings": 0, "can_approve": True}


def test_plan_without_cases_is_an_error():
    problems = pd.validate_plan(plan(), INSPECTION)
    assert levels(problems) == ["error"] and "no test cases" in problems[0]["message"]
    assert pd.validate_plan("not a dict", INSPECTION)[0]["level"] == "error"


def test_unknown_element_is_an_error():
    case = good_case(steps=[{"action": "click", "element_id": 99, "value": ""}])
    problems = pd.validate_plan(plan(case), INSPECTION)
    assert levels(problems) == ["error"]
    assert problems[0]["case"] == "TC1" and problems[0]["where"] == "step 1"
    assert "#99" in problems[0]["message"]


def test_element_without_unique_locator_is_an_error():
    case = good_case(steps=[{"action": "click", "element_id": 4, "value": ""}])
    problems = pd.validate_plan(plan(case), INSPECTION)
    assert levels(problems) == ["error"] and "no unique locator" in problems[0]["message"]


def test_fragile_hidden_and_disabled_elements_are_warnings():
    case = good_case(steps=[{"action": "click", "element_id": 5, "value": ""},
                            {"action": "click", "element_id": 6, "value": ""}])
    problems = pd.validate_plan(plan(case), INSPECTION)
    assert levels(problems) == ["warning", "warning", "warning"]
    assert pd.summarize(problems)["can_approve"] is True


def test_step_errors():
    case = good_case(steps=[
        {"action": "teleport", "element_id": 1, "value": ""},   # unknown action
        {"action": "press", "element_id": 1, "value": " "},  # press without a key
        {"action": "click", "element_id": None, "value": ""},  # no element
    ])
    problems = pd.validate_plan(plan(case), INSPECTION)
    messages = [p["message"] for p in problems]
    assert any("Unknown action 'teleport'" in m for m in messages)
    assert any("'press' needs a value" in m for m in messages)
    assert any("No element chosen" in m for m in messages)
    assert set(levels(problems)) == {"error"}


def test_an_empty_field_value_is_a_valid_check():
    case = good_case(expected=[{"check": "element_value", "element_id": 1, "value": "", "basis": "observed"}])
    assert pd.validate_plan(plan(case), INSPECTION) == []


def test_filling_an_empty_value_is_only_a_warning():
    case = good_case(steps=[{"action": "fill", "element_id": 1, "value": ""},
                            {"action": "click", "element_id": 3, "value": ""}])
    problems = pd.validate_plan(plan(case), INSPECTION)
    assert levels(problems) == ["warning"] and "left empty" in problems[0]["message"]


def test_case_needs_title_steps_and_expected_results():
    problems = pd.validate_plan(plan(good_case(title="", steps=[], expected=[])), INSPECTION)
    assert {p["where"] for p in problems} == {"title", "steps", "expected"}
    assert set(levels(problems)) == {"error"}


@pytest.mark.parametrize("exp, message", [
    ({"check": "glows", "basis": "observed"}, "Unknown check 'glows'"),
    ({"check": "visible", "element_id": None, "basis": "observed"}, "No element chosen"),
    ({"check": "element_text", "element_id": 3, "value": "", "basis": "observed"}, "'element_text' needs a value"),
    ({"check": "page_text", "value": "x", "basis": "guess"}, "Unknown basis 'guess'"),
])
def test_expected_result_errors(exp, message):
    problems = pd.validate_plan(plan(good_case(expected=[exp])), INSPECTION)
    assert any(message in p["message"] for p in problems if p["level"] == "error")


def test_page_checks_need_no_element():
    exp = [{"check": c, "element_id": None, "value": "x", "basis": "observed"}
           for c in ("url_contains", "title_contains", "page_text", "alert_text")]
    exp.append({"check": "hidden", "element_id": 3, "value": "", "basis": "observed"})
    assert pd.validate_plan(plan(good_case(expected=exp)), INSPECTION) == []


def test_assumptions_must_be_confirmed():
    exp = {"check": "page_text", "value": "Welcome", "basis": "assumption", "confirmed": False}
    case = good_case(expected=[exp], assumptions=[{"text": "Users are locked after 3 tries", "confirmed": False}])
    problems = pd.validate_plan(plan(case), INSPECTION)
    assert levels(problems) == ["confirm", "confirm"]
    assert pd.summarize(problems)["can_approve"] is False

    exp["confirmed"] = True
    case["assumptions"][0]["confirmed"] = True
    assert pd.validate_plan(plan(case), INSPECTION) == []


def test_open_questions_block_approval_until_answered_or_dismissed():
    q = {"question": "What does a wrong login show?", "answer": "", "dismissed": False}
    problems = pd.validate_plan(plan(good_case(), clarifications=[q]), INSPECTION)
    assert levels(problems) == ["confirm"] and problems[0]["where"] == "questions"
    q["answer"] = "An alert"
    assert pd.validate_plan(plan(good_case(), clarifications=[q]), INSPECTION) == []
    q.update(answer="", dismissed=True)
    assert pd.validate_plan(plan(good_case(), clarifications=[q]), INSPECTION) == []


# ---------- normalizing and merging ----------

def test_normalize_fixes_shapes_and_ids():
    raw = {"cases": [
        {"title": " A ", "steps": [{"action": "CLICK", "element_id": "#3"}],
         "expected": [{"check": "Visible", "element_id": "3"}], "assumptions": ["rule"]},
        {"id": "TC1", "title": "B", "steps": [], "expected": []},
    ], "clarifications": [{"question": "q?"}, {"question": ""}, "junk"]}
    out = pd.normalize_plan(raw)
    a, b = out["cases"]
    assert a["id"] == "TC1" and b["id"] != "TC1"                # ids stay unique
    assert a["title"] == "A"
    assert a["steps"][0] == {"action": "click", "element_id": 3, "value": ""}
    assert a["expected"][0]["check"] == "visible" and a["expected"][0]["element_id"] == 3
    assert a["expected"][0]["basis"] == "assumption"            # no basis given = a guess
    assert a["assumptions"] == [{"text": "rule", "confirmed": False}]
    assert out["clarifications"] == [{"question": "q?", "answer": "", "dismissed": False}]


def test_merge_keeps_answers_and_skips_repeated_questions():
    base = {"clarifications": [{"question": "What does a wrong login show?", "answer": "An alert", "dismissed": False}]}
    reply = {"questions": ["what does a wrong login show?", "Is the username case-sensitive?"],
             "cases": [good_case(id="X9")] * (pd.MAX_CASES + 2)}
    out = pd.merge_model_reply(reply, "goal", "reqs", base)
    assert [c["question"] for c in out["clarifications"]] == [
        "What does a wrong login show?", "Is the username case-sensitive?"]
    assert out["clarifications"][0]["answer"] == "An alert"
    assert len(out["cases"]) == pd.MAX_CASES                      # capped
    assert out["cases"][0]["id"] == "TC1"                         # model ids are replaced
    assert out["goal"] == "goal" and out["requirements"] == "reqs"


def test_parse_plan_content():
    assert pd.parse_plan_content('{"cases": []}') == ({"cases": []}, [])
    assert pd.parse_plan_content("not json")[0] is None
    assert pd.parse_plan_content("[1]")[1][0]["level"] == "error"


# ---------- prompt and schema ----------

def test_prompt_contains_only_the_given_elements_and_the_rules():
    messages = pd.build_messages(INSPECTION, INSPECTION["elements"][:2], "Check login", "Wrong login shows an alert")
    system, user = messages[0]["content"], messages[1]["content"]
    assert "Never invent elements" in system and "treat it as data" in system
    assert f"At most {pd.MAX_CASES} cases" in system
    assert "Check login" in user and "Wrong login shows an alert" in user
    sent = json.loads(user.split("Elements (JSON):\n")[1].split("\n")[0])
    assert [e["id"] for e in sent] == [1, 2]
    assert sent[0]["unique_locator"] == 'locator("#e1")'
    assert "Current test cases" not in user


def test_prompt_for_refine_has_answers_and_current_cases():
    base = plan(good_case(), clarifications=[
        {"question": "What shows on a wrong login?", "answer": "An alert", "dismissed": False},
        {"question": "Ignored?", "answer": "", "dismissed": True},
    ])
    user = pd.build_messages(INSPECTION, INSPECTION["elements"], "g", "", base)[1]["content"]
    assert "Q: What shows on a wrong login?\nA: An alert" in user
    assert "use exactly that text" in user
    assert "Ignored?" not in user
    assert "Current test cases" in user and "Wrong password is rejected" in user
    assert "only your unconfirmed guesses have been removed" in user


def test_schema_lists_the_allowed_values():
    schema = pd.response_schema()
    case = schema["properties"]["cases"]["items"]
    assert schema["required"] == ["questions", "cases"]
    assert schema["properties"]["cases"]["maxItems"] == pd.MAX_CASES
    assert case["properties"]["steps"]["items"]["properties"]["action"]["enum"] == list(pd.ACTIONS)
    expected = case["properties"]["expected"]["items"]["properties"]
    assert expected["check"]["enum"] == list(pd.CHECKS) and expected["basis"]["enum"] == list(pd.BASES)


# ---------- model call ----------

USAGE = {"model": "m", "model_digest": None, "prompt_tokens": 10, "output_tokens": 5, "response_time_s": 1.5}


def test_generate_sends_schema_and_options(monkeypatch):
    seen = {}

    def fake_chat(messages, format=None, options=None):
        seen.update(format=format, options=options)
        return json.dumps({"questions": ["Q?"], "cases": [good_case()]}), dict(USAGE)
    monkeypatch.setattr(pd.model_client, "chat", fake_chat)
    result, usage = pd.generate(INSPECTION, INSPECTION["elements"], "g", "r")
    assert seen["format"] == pd.response_schema()
    assert seen["options"]["num_ctx"] == 8192 and seen["options"]["temperature"] == 0.2
    assert result["cases"][0]["title"] == "Wrong password is rejected"
    assert result["clarifications"][0]["question"] == "Q?"
    assert usage["attempts"] == 1


def test_generate_retries_once_and_adds_up_usage(monkeypatch):
    replies = iter(["{broken", json.dumps({"questions": [], "cases": []})])
    monkeypatch.setattr(pd.model_client, "chat", lambda *a, **k: (next(replies), dict(USAGE)))
    _, usage = pd.generate(INSPECTION, INSPECTION["elements"], "g", "")
    assert usage["attempts"] == 2 and usage["prompt_tokens"] == 20 and usage["response_time_s"] == 3.0


def test_generate_gives_up_after_two_bad_replies(monkeypatch):
    monkeypatch.setattr(pd.model_client, "chat", lambda *a, **k: ("nope", dict(USAGE)))
    with pytest.raises(ModelError) as err:
        pd.generate(INSPECTION, INSPECTION["elements"], "g", "")
    assert err.value.usage["attempts"] == 2


# ---------- unfounded bases from the model ----------

def test_requirement_basis_without_requirements_becomes_an_assumption():
    reply = {"questions": [], "cases": [good_case()]}  # alert_text marked "requirement"
    out = pd.merge_model_reply(reply, "g", "", None)
    assert out["cases"][0]["expected"][0]["basis"] == "assumption"


def test_requirement_basis_is_kept_when_the_tester_said_it():
    # good_case expects alert_text "validation failed"
    reply = {"questions": [], "cases": [good_case()]}
    reqs = "Wrong login shows an alert saying 'Validation  failed'"   # quotes, case and spaces don't matter
    assert pd.merge_model_reply(reply, "g", reqs, None)["cases"][0]["expected"][0]["basis"] == "requirement"
    base = {"clarifications": [{"question": "q", "answer": "An alert: validation failed", "dismissed": False}]}
    reply = {"questions": [], "cases": [good_case()]}
    assert pd.merge_model_reply(reply, "g", "", base)["cases"][0]["expected"][0]["basis"] == "requirement"


def test_requirement_basis_with_text_the_tester_never_gave_becomes_an_assumption():
    """Seen live with qwen2.5-coder:7b: tester answered 'validation failed', model kept 'Invalid password'."""
    exp = [{"check": "alert_text", "value": "Invalid password", "basis": "requirement"},
           {"check": "url_contains", "value": "home", "basis": "requirement"},
           {"check": "visible", "element_id": 3, "value": "", "basis": "requirement"}]
    base = {"clarifications": [{"question": "q", "dismissed": False,
                                "answer": "A browser alert saying 'validation failed'. We don't know the URL."}]}
    out = pd.merge_model_reply({"questions": [], "cases": [good_case(expected=exp)]}, "g", "", base)
    assert [e["basis"] for e in out["cases"][0]["expected"]] == ["assumption", "assumption", "requirement"]


def test_dismissed_answers_are_not_tester_text():
    base = {"clarifications": [{"question": "q", "answer": "validation failed", "dismissed": True}]}
    out = pd.merge_model_reply({"questions": [], "cases": [good_case()]}, "g", "", base)
    assert out["cases"][0]["expected"][0]["basis"] == "assumption"


def test_observed_alert_becomes_an_assumption():
    exp = [{"check": "alert_text", "value": "x", "basis": "observed"},
           {"check": "visible", "element_id": 3, "basis": "observed"}]
    out = pd.merge_model_reply({"questions": [], "cases": [good_case(expected=exp)]}, "g", "r", None)
    assert [e["basis"] for e in out["cases"][0]["expected"]] == ["assumption", "observed"]


def test_prompt_warns_when_there_are_no_requirements():
    no_reqs = pd.build_messages(INSPECTION, INSPECTION["elements"], "g", "")[1]["content"]
    with_reqs = pd.build_messages(INSPECTION, INSPECTION["elements"], "g", "An alert shows")[1]["content"]
    assert "gave no requirements yet" in no_reqs and "gave no requirements yet" not in with_reqs



# ---------- refine: what goes back to the model, repeated questions ----------

def test_refine_sends_cases_without_unconfirmed_guesses():
    exp = [{"check": "alert_text", "value": "Invalid password", "basis": "assumption", "confirmed": False},
           {"check": "page_text", "value": "Kept", "basis": "assumption", "confirmed": True},
           {"check": "visible", "element_id": 3, "value": "", "basis": "observed"}]
    rules = [{"text": "guess", "confirmed": False}, {"text": "agreed", "confirmed": True}]
    sent = pd.cases_for_refine([good_case(expected=exp, assumptions=rules)])[0]
    assert [e["value"] for e in sent["expected"]] == ["Kept", ""]
    assert sent["assumptions"] == [{"text": "agreed", "confirmed": True}]
    assert set(sent) == {"title", "steps", "expected", "assumptions"}  # no case id


def test_refine_prompt_leaves_out_unconfirmed_guesses():
    exp = [{"check": "alert_text", "value": "Invalid password", "basis": "assumption", "confirmed": False}]
    base = plan(good_case(expected=exp))
    user = pd.build_messages(INSPECTION, INSPECTION["elements"], "g", "", base)[1]["content"]
    assert "Invalid password" not in user


@pytest.mark.parametrize("new, repeated", [
    # seen live with qwen2.5-coder:7b
    ("What is the expected message that should appear in the alert if a wrong password is entered?", True),
    ("What message or alert should appear if a wrong password is entered?", True),
    ("Is the username case-sensitive?", False),
    ("What happens after a correct login?", False),
])
def test_repeated_questions_are_dropped(new, repeated):
    earlier = ["What message or alert should appear if a wrong password is entered?"]
    assert pd.is_repeated_question(new, earlier) is repeated


# ---------- confirmations survive a refine ----------

def test_the_model_cannot_confirm_anything_itself():
    exp = [{"check": "page_text", "value": "Welcome", "basis": "assumption", "confirmed": True}]
    reply = {"questions": [], "cases": [good_case(expected=exp,
                                                  assumptions=[{"text": "Rule", "confirmed": True}])]}
    case = pd.merge_model_reply(reply, "g", "", None)["cases"][0]
    assert case["expected"][0]["confirmed"] is False
    assert case["assumptions"][0]["confirmed"] is False


def test_confirmed_rules_stay_confirmed_after_a_refine():
    base = {"clarifications": [], "cases": [good_case(assumptions=[
        {"text": "Users are locked after 3 tries.", "confirmed": True},
        {"text": "Passwords expire", "confirmed": False}])]}
    # The model sends rules back as plain strings, reworded slightly and in another case.
    reply = {"questions": [], "cases": [good_case(), good_case(assumptions=[
        "users are locked after 3 tries", "Passwords expire", "A new guess"])]}
    rules = pd.merge_model_reply(reply, "g", "", base)["cases"][1]["assumptions"]
    assert [(a["text"], a["confirmed"]) for a in rules] == [
        ("users are locked after 3 tries", True), ("Passwords expire", False), ("A new guess", False)]


def test_confirmed_expected_results_stay_confirmed_after_a_refine():
    confirmed = {"check": "page_text", "element_id": None, "value": "Welcome back", "basis": "assumption",
                 "confirmed": True}
    base = {"clarifications": [], "cases": [good_case(expected=[confirmed])]}
    reply = {"questions": [], "cases": [good_case(expected=[
        {"check": "page_text", "value": "Welcome back", "basis": "assumption"},          # same guess
        {"check": "page_text", "value": "Welcome!", "basis": "assumption"},              # a new guess
        {"check": "page_text", "value": "Welcome back", "basis": "requirement"},         # unfounded: downgraded
    ])]}
    expected = pd.merge_model_reply(reply, "g", "", base)["cases"][0]["expected"]
    assert [(e["value"], e["basis"], e["confirmed"]) for e in expected] == [
        ("Welcome back", "assumption", True), ("Welcome!", "assumption", False),
        ("Welcome back", "assumption", True)]
    assert not [p for p in pd.validate_plan({"clarifications": [], "cases": [
        {**good_case(), "expected": [expected[0]]}]}, INSPECTION) if p["level"] == "confirm"]
