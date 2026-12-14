"""Phase 2, Step 5: compare a rescan with the stored inspection and repair locators.

Everything here is plain code: no model. A rescan is a new inspection of the same URL.
Each element of the stored inspection is scored against the rescan's elements of the
same kind, and sorted into:

- unchanged: the old locator still finds exactly one element, and it is the best match;
- changed:   a clear best match exists, but the old locator doesn't find it any more
             (or finds another element). The repair is the best match's locator;
- ambiguous: the best match is weak, or the runner-up is close to it. The tester picks
             a candidate or "none of these";
- missing:   no candidate of the same kind scores at least MATCH_MIN.

Rescan elements that no old element matched are "new".

Element numbers change on every scan. Plans and code keep the numbers of the inspection
they were built from, so an applied rescan stores id_map {rescan element id: plan
element id}. effective_inspection() renumbers the rescan with it, and every check after
the repair runs against that renumbered inspection.
"""
import copy
import re
from difflib import SequenceMatcher

from backend.codegen import choose_locator, element_comment
from backend.plan_design import CHECKS, describe_element

MATCH_MIN = 0.35   # a candidate scoring less isn't listed
CONFIDENT = 0.6    # the best match must score at least this to be proposed without asking
MARGIN = 0.1       # ...and beat the runner-up by more than this
NEAR_PX = 400      # position counts fully at 0 px and not at all from NEAR_PX on

# (feature, weight). A feature only counts when the old element has it.
WEIGHTS = (("test_id", 3.0), ("id", 2.0), ("name", 2.0), ("label", 2.0), ("text", 2.0),
           ("placeholder", 1.5), ("href", 1.5), ("type", 1.0), ("form", 1.0), ("position", 2.0))
TEST_ID_ATTRS = ("data-testid", "data-test", "data-cy", "data-qa")
TEXT_INPUTS = {"text", "email", "password", "search", "tel", "url", "number", ""}
LABELS = {"unchanged": "Unchanged", "changed": "Locator changed", "ambiguous": "Ambiguous",
          "missing": "Missing"}


# ---------- scoring ----------

def element_kind(element):
    """What an element is, for matching: a link never matches a button, nor a checkbox a text field."""
    attrs = element.get("attributes", {})
    if attrs.get("role"):
        return "role:" + attrs["role"].split(" ")[0].lower()
    tag = element["tag"]
    if tag == "input":
        kind = attrs.get("type", "text").lower()
        if kind in TEXT_INPUTS:
            return "input:text"
        if kind in ("submit", "button", "reset", "image"):
            return "button"
        return "input:" + kind
    if tag == "button":
        return "button"
    return tag


def _test_id(element):
    attrs = element.get("attributes", {})
    return next((f"{a}={attrs[a]}" for a in TEST_ID_ATTRS if attrs.get(a)), "")


def _feature(element, name):
    attrs = element.get("attributes", {})
    if name == "test_id":
        return _test_id(element)
    if name in ("label", "text"):
        return (element.get(name) or "").strip()
    if name == "form":
        return element.get("form") or ""
    if name == "type":
        return attrs.get("type", "") if element["tag"] in ("input", "button") else ""
    return attrs.get(name, "")


def _same(a, b):
    """1 = the same, 0.5 = nearly (case, spacing or a small edit), 0 = different."""
    if a == b:
        return 1.0
    squash = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    if squash(a) and squash(a) == squash(b):
        return 0.5
    if len(a) > 3 and SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.8:
        return 0.5
    return 0.0


def _center(box):
    return (box["x"] + box["w"] / 2, box["y"] + box["h"] / 2)


def _distance(old, new):
    if not old.get("box") or not new.get("box"):
        return None
    (x1, y1), (x2, y2) = _center(old["box"]), _center(new["box"])
    return round(((x1 - x2) ** 2 + (y1 - y2) ** 2) ** 0.5)


def score(old, new):
    """(score 0..1, evidence lines) for how likely `new` is the same element as `old`.

    None if they are of different kinds. Evidence says what matched and what changed,
    so the tester can judge the proposal.
    """
    if element_kind(old) != element_kind(new):
        return None
    got = possible = 0.0
    same, changed = [], []
    for name, weight in WEIGHTS:
        if name == "position":
            dist = _distance(old, new)
            if dist is None:
                continue
            possible += weight
            got += weight * max(0.0, 1 - dist / NEAR_PX)
            (same if dist <= 20 else changed).append(
                "same position" if dist <= 20 else f"moved {dist} px")
            continue
        a, b = _feature(old, name), _feature(new, name)
        if not a:
            continue
        possible += weight
        match = _same(a, b) if b else 0.0
        got += weight * match
        label = name.replace("_", " ")
        if match == 1.0:
            same.append(f'same {label} "{a}"')
        elif match:
            changed.append(f'{label} nearly the same: "{a}" → "{b}"')
        elif b:
            changed.append(f'{label} changed: "{a}" → "{b}"')
        else:
            changed.append(f'{label} "{a}" is gone')
    if not possible:
        return 0.0, ["no attributes to compare"]
    return round(got / possible, 2), same + changed


# ---------- comparing two inspections ----------

def _locator_target(code, inspection):
    """The element an old locator now finds: the one whose observed locator has this code and is unique."""
    if not code:
        return None
    for element in inspection["elements"]:
        if any(l["code"] == code and l.get("unique") for l in element.get("locators", [])):
            return element["id"]
    return None


def _old_locator(element, current):
    """The locator the code uses for this element, or the one the page object would choose."""
    if element["id"] in current:
        return current[element["id"]]
    try:
        return choose_locator(element)["code"]
    except ValueError:
        return None


def _summary(element):
    return {"id": element["id"], "tag": element["tag"], "name": describe_element(element).partition(" · ")[2],
            "box": element.get("box")}


def compare(old, new, used=None, current=None):
    """Compare the stored inspection `old` with the rescan `new`.

    used:    {element id: [case ids]} for the elements the plan uses (they get repairs);
    current: {element id: locator code} the page object uses now.
    Returns {"items": [...] one per old element, "new": [rescan element summaries],
             "counts": {...}}.
    """
    used, current = used or {}, current or {}
    by_id = {e["id"]: e for e in new["elements"]}
    items = []
    for element in old["elements"]:
        code = _old_locator(element, current)
        located = _locator_target(code, new)
        candidates = []
        for other in new["elements"]:
            scored = score(element, other)
            if scored is None:
                continue
            value, evidence = scored
            if value >= MATCH_MIN or other["id"] == located:
                candidates.append({"element_id": other["id"], "score": value, "evidence": evidence,
                                   "located": other["id"] == located})
        if located is not None and not any(c["located"] for c in candidates):
            # the old locator finds an element of another kind: list it, it is evidence too
            candidates.append({"element_id": located, "score": 0.0, "located": True,
                               "evidence": ["a different kind of element"]})
        candidates.sort(key=lambda c: (-c["score"], not c["located"]))
        for c in candidates:
            if c["located"]:
                c["evidence"] = ["the old locator finds this element now"] + c["evidence"]
            try:
                c["locator"] = choose_locator(by_id[c["element_id"]])["code"]
            except ValueError:
                c["locator"] = None
            c["element"] = _summary(by_id[c["element_id"]])

        listed = [c for c in candidates if c["score"] >= MATCH_MIN]
        best = listed[0] if listed else None
        gap = best["score"] - listed[1]["score"] if len(listed) > 1 else 1.0
        clear = best is not None and gap > MARGIN
        if best is None:
            status = "ambiguous" if located is not None else "missing"
        elif best["located"] and clear:
            status = "unchanged"
        elif best["score"] >= CONFIDENT and clear and best["locator"]:
            status = "changed"
        else:
            status = "ambiguous"
        items.append({
            "element_id": element["id"],
            "element": _summary(element),
            "used_by": used.get(element["id"], []),
            "status": status,
            "old_locator": code,
            "located_id": located,
            "match_id": best["element_id"] if status in ("unchanged", "changed") else None,
            "candidates": candidates[:3] if status != "unchanged" else candidates[:1],
        })

    # Two old elements can't both be the same new element: ask instead.
    taken = {}
    for item in items:
        if item["match_id"] is not None:
            taken.setdefault(item["match_id"], []).append(item)
    for clash in (c for c in taken.values() if len(c) > 1):
        for item in clash:
            item["status"], item["match_id"] = "ambiguous", None
            item["note"] = "Another old element matches the same new element."

    matched = {i["match_id"] for i in items if i["match_id"] is not None}
    counts = {s: sum(i["status"] == s for i in items) for s in LABELS}
    fresh = [_summary(e) for e in new["elements"] if e["id"] not in matched]
    for summary in fresh:  # say when a "new" element is also a candidate the tester may pick
        summary["candidate_for"] = [i["element_id"] for i in items if i["status"] == "ambiguous"
                                    and any(c["element_id"] == summary["id"] for c in i["candidates"])]
    counts["new"] = len(fresh)
    return {"items": items, "new": fresh, "counts": counts}


# ---------- what the tests check that may change ----------

def text_warnings(plan, mapping, old, new):
    """Expected results that check an element's text, when the matched element shows other text.

    The repair never changes them: if the new text is right, the tester revises the case.
    """
    old_by_id = {e["id"]: e for e in old["elements"]}
    new_by_id = {e["id"]: e for e in new["elements"]}
    warnings = []
    for case in plan["cases"]:
        for exp in case["expected"]:
            if exp["check"] != "element_text" or exp["element_id"] not in mapping:
                continue
            target = new_by_id.get(mapping[exp["element_id"]])
            shown = (target or {}).get("text") or ""
            if target and exp["value"].lower() not in shown.lower():
                before = (old_by_id.get(exp["element_id"]) or {}).get("text") or ""
                warnings.append({
                    "case": case["id"], "element_id": exp["element_id"],
                    "message": f"{case['id']} checks that element #{exp['element_id']} shows "
                               f"\"{exp['value']}\", but the page now shows \"{shown}\""
                               + (f" (it was \"{before}\")" if before and before != shown else "")
                               + ". The repair keeps this check; if the new text is right, revise the case.",
                })
    return warnings


# ---------- applying a repair ----------

def resolve(comparison, choices):
    """{old element id: rescan element id} after the tester's answers.

    choices: {old element id: candidate element id or None} for ambiguous elements.
    Unchanged and changed elements map to their match; missing ones and "none of these"
    stay unmapped. Raises ValueError for an answer that isn't one of the candidates.
    """
    mapping = {}
    for item in comparison["items"]:
        eid = item["element_id"]
        if item["status"] in ("unchanged", "changed"):
            mapping[eid] = item["match_id"]
        elif item["status"] == "ambiguous" and choices.get(eid) is not None:
            allowed = {c["element_id"] for c in item["candidates"]}
            if choices[eid] not in allowed:
                raise ValueError(f"Element #{eid}: #{choices[eid]} isn't one of its candidates.")
            mapping[eid] = choices[eid]
    targets = list(mapping.values())
    if len(targets) != len(set(targets)):
        raise ValueError("Two old elements can't be the same new element.")
    return mapping


def id_map(old, new, mapping):
    """{rescan element id: plan element id}: matched elements keep their old number,
    the others get numbers after the old inspection's highest one."""
    result = {new_id: old_id for old_id, new_id in mapping.items()}
    next_id = max([e["id"] for e in old["elements"]] + [0]) + 1
    for element in new["elements"]:
        if element["id"] not in result:
            result[element["id"]] = next_id
            next_id += 1
    return result


def renumber(inspection, ids, kept=()):
    """A copy of the rescan with the plan's element numbers, in page order.

    kept: elements the code uses that the rescan didn't find (missing, or "none of these").
    They stay, marked missing and without a box, so the code that uses them still passes
    the checks and only the tests that use them fail at run time, which is the honest
    result. The checks warn about them.
    """
    out = copy.deepcopy(inspection)
    for element in out["elements"]:
        element["rescan_id"] = element["id"]
        element["id"] = ids[element["id"]]
    for element in kept:
        out["elements"].append({**copy.deepcopy(element), "missing": True, "box": None})
    return out


def repair_page_object(source, props, repairs):
    """Change only the locator lines (and their comments) of the repaired elements.

    props:   {element id: property name} from the code checks;
    repairs: {element id: renumbered rescan element}.
    Returns (new source, [{element_id, prop, old, new}]).
    """
    lines = source.split("\n")
    changes = []
    for element_id, element in repairs.items():
        prop = props[element_id]
        loc = choose_locator(element)
        pattern = re.compile(rf"^(\s*)self\.{re.escape(prop)} = page\.(.+)$")
        for i, line in enumerate(lines):
            m = pattern.match(line)
            if not m:
                continue
            if m.group(2) == loc["code"]:
                break
            lines[i] = f"{m.group(1)}self.{prop} = page.{loc['code']}"
            if i and lines[i - 1].strip().startswith("# element #"):
                lines[i - 1] = element_comment(element, loc)
            changes.append({"element_id": element_id, "prop": prop, "old": m.group(2), "new": loc["code"]})
            break
        else:
            raise ValueError(f"The page object has no locator line for {prop}.")
    # a repaired locator may match its name with a pattern (icon characters in the name)
    if any("re.compile(" in c["new"] for c in changes) and "import re" not in lines:
        at = next((i for i, line in enumerate(lines) if line.startswith("from playwright")), None)
        if at is not None:
            lines[at:at] = ["import re", ""]
    return "\n".join(lines), changes


def used_elements(plan):
    """{element id: [case ids]} for every element a step or element check uses."""
    used = {}
    for case in plan["cases"]:
        ids = [s["element_id"] for s in case["steps"]]
        ids += [e["element_id"] for e in case["expected"] if CHECKS.get(e["check"], (False,))[0]]
        for eid in ids:
            if eid is not None and case["id"] not in used.setdefault(eid, []):
                used[eid].append(case["id"])
    return used
