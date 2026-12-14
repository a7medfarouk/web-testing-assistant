"""Checks on the generated code (Phase 2, Step 3).

They run after generation and after every save, before any test can run:

- syntax of both files;
- only allowed imports, no ways out of the sandbox (exec, open, page.evaluate, ...);
- the page object's locators are ones the inspection observed and found unique;
- the tests use only the page object, and only members it has;
- intent: one test per approved case, its steps called in order with the approved
  values, and every approved expected result asserted with its approved value.

Each problem is {"level", "file", "line", "message", "case"}. "error" blocks running the
tests; "warning" doesn't.
"""
import ast
import json
import re

from backend.codegen import ACTION_CALLS, ASSERTIONS, assertion_code, choose_locator, module_name, test_prefix
from backend.plan_design import (ACTIONS, CHECKS, DEFAULT_TIMEOUT_S, UPLOAD_FILES, describe_expected,
                                 expected_key)

ERROR, WARNING = "error", "warning"
PAGE_OBJECT, TESTS = "page_object", "tests"

# Playwright calls that build a locator from the page.
LOCATOR_METHODS = {"locator", "get_by_role", "get_by_text", "get_by_label", "get_by_placeholder",
                   "get_by_alt_text", "get_by_title", "get_by_test_id", "frame_locator"}
# Locator calls that narrow a locator further. The inspection didn't verify those.
NARROWING = LOCATOR_METHODS | {"nth", "filter", "first", "last", "and_", "or_"}
# Ways to run code or touch things outside the page under test.
BANNED_NAMES = {"exec", "eval", "compile", "open", "__import__", "globals", "locals", "vars",
                "getattr", "setattr", "delattr", "input", "breakpoint"}
BANNED_ATTRIBUTES = {"evaluate", "evaluate_handle", "eval_on_selector", "eval_on_selector_all",
                     "add_init_script", "add_script_tag", "expose_function", "expose_binding",
                     "route", "set_content", "set_input_files", "context", "request"}
# Playwright method in a page object method → plan action (codegen.ACTION_CALLS reversed).
PLAYWRIGHT_ACTIONS = {call.split("(")[0]: action for action, (_, call) in ACTION_CALLS.items()}
# (what expect() gets, matcher) → the checks written that way (codegen.ASSERTIONS reversed).
MATCHERS = {}
for _check, (_target, _matcher, _args) in ASSERTIONS.items():
    MATCHERS.setdefault((_target, _matcher), []).append(_check)
# Same meaning, other words: also accepted.
for _target, _matcher, _check in (("element", "not_to_be_hidden", "visible"),
                                  ("element", "not_to_be_visible", "hidden"),
                                  ("element", "not_to_be_disabled", "enabled"),
                                  ("element", "not_to_be_enabled", "disabled")):
    MATCHERS.setdefault((_target, _matcher), []).append(_check)
PAGE_OBJECT_IMPORTS = {"re": None, "playwright.sync_api": {"Page", "Locator", "expect"}}
TEST_IMPORTS = {"re": None, "pytest": None, "playwright.sync_api": {"Page", "expect"}}
SKIPPING = {"skip", "xfail", "importorskip", "fail"}


def _problem(level, file, line, message, case=None, hint=None):
    """hint: the exact line the approved case needs, when we can write it (for the fix attempt)."""
    problem = {"level": level, "file": file, "line": line, "message": message, "case": case}
    if hint:
        problem["hint"] = hint
    return problem


def _literal(value):
    return json.dumps(value, ensure_ascii=False)


def _step_hint(po, var, step):
    """The page object call that does an approved step, e.g. login.fill_username_input("x")."""
    action, element_id, value = step
    method = next((name for name, (a, prop, fixed, _) in po["methods"].items()
                   if a == action and po["elements"].get(prop) == element_id and fixed is None), None)
    if method is None:
        return None
    return f"{var}.{method}(" + (_literal(value) if ACTION_CALLS[action][0] else "") + ")"


def _assert_hint(po, var, key):
    """The assertion for an approved expected result, as the check → assertion table writes it."""
    check, element_id, value, attribute, timeout = key
    prop = next((p for p, e in po["elements"].items() if e == element_id), None)
    if element_id is not None and prop is None:
        return None
    return assertion_code(check, var, prop, value, attribute, timeout)


def _parse(source, file, problems):
    try:
        return ast.parse(source or "")
    except SyntaxError as err:
        problems.append(_problem(ERROR, file, err.lineno,
                                 f"Syntax error: {err.msg} (line {err.lineno}, column {err.offset})."))
        return None


def _call_key(call):
    """A locator call without its receiver, ignoring quotes and spacing: comparable."""
    keywords = sorted((k.arg or "", ast.dump(k.value)) for k in call.keywords)
    return call.func.attr, tuple(ast.dump(a) for a in call.args), tuple(keywords)


def observed_locators(inspection):
    """{call key: (element, locator)} for every locator the inspection recorded."""
    found = {}
    for element in inspection.get("elements", []):
        for loc in element.get("locators", []):
            try:
                call = ast.parse("page." + loc["code"], mode="eval").body
            except (SyntaxError, KeyError):
                continue
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute):
                found.setdefault(_call_key(call), (element, loc))
    return found


# ---------- both files ----------

def _check_safety(tree, file, allowed_imports, problems, extra_module=None, allowed_attributes=()):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in allowed_imports or allowed_imports[alias.name] is not None:
                    problems.append(_problem(ERROR, file, node.lineno,
                                             f"Import of '{alias.name}' isn't allowed."))
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module == extra_module and node.level == 0:
                continue
            allowed = allowed_imports.get(module)
            names = {a.name for a in node.names}
            if node.level or allowed is None or not names <= allowed:
                problems.append(_problem(ERROR, file, node.lineno,
                                         f"Import from '{'.' * node.level}{module}' isn't allowed."))
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            problems.append(_problem(ERROR, file, node.lineno, f"'{node.id}' isn't allowed in tests."))
        elif isinstance(node, ast.Attribute):
            if node.attr in BANNED_ATTRIBUTES and node.attr not in allowed_attributes:
                problems.append(_problem(ERROR, file, node.lineno,
                                         f"'.{node.attr}' isn't allowed: it runs code or reaches "
                                         "outside the page under test."))
            elif node.attr.startswith("__"):
                problems.append(_problem(ERROR, file, node.lineno,
                                         f"'.{node.attr}' isn't allowed."))
        elif isinstance(node, (ast.Global, ast.Nonlocal, ast.AsyncFunctionDef, ast.Lambda)):
            problems.append(_problem(ERROR, file, node.lineno,
                                     f"{type(node).__name__} isn't allowed in generated code."))


def _check_uploads(tree, problems):
    """An upload in the page object sends a method parameter (the approved value, which plan
    validation limits to the runner's sample files) or one of those file names: never a path
    of the machine that runs the tests."""
    for func in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
        params = {a.arg for a in func.args.args[1:]}
        for node in ast.walk(func):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "set_input_files"):
                continue
            arg = node.args[0] if len(node.args) == 1 and not node.keywords else None
            if not ((isinstance(arg, ast.Name) and arg.id in params) or _string(arg) in UPLOAD_FILES):
                problems.append(_problem(ERROR, PAGE_OBJECT, node.lineno,
                                         "set_input_files may only upload one of the runner's sample files "
                                         f"({', '.join(UPLOAD_FILES)}), given as the method's parameter."))
    for node in ast.walk(tree):  # outside any method (a class-level call) isn't allowed either
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if not isinstance(item, ast.FunctionDef) and "set_input_files" in ast.unparse(item):
                    problems.append(_problem(ERROR, PAGE_OBJECT, item.lineno,
                                             "set_input_files is only allowed inside an upload method."))


# ---------- page object ----------

def _is_page(node):
    """`page` or `self.page`."""
    return (isinstance(node, ast.Name) and node.id == "page") or (
        isinstance(node, ast.Attribute) and node.attr == "page"
        and isinstance(node.value, ast.Name) and node.value.id == "self")


def _self_attr(node):
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "self":
        return node.attr
    return None


def _string(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def read_page_object(tree, inspection, problems):
    """What the page object offers, after checking its locators against the inspection.

    Returns {"class", "url", "members", "elements": {prop: element id},
    "methods": {name: (action, prop, fixed value or None)}, "locators": [...]}.
    """
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    if len(classes) != 1:
        problems.append(_problem(ERROR, PAGE_OBJECT, None,
                                 f"The page object file must define exactly one class (found {len(classes)})."))
        if not classes:
            return None
    cls = classes[0]
    info = {"class": cls.name, "url": None, "members": set(), "elements": {}, "unverified": set(),
            "methods": {}, "locators": []}
    observed = observed_locators(inspection)

    for node in cls.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    info["members"].add(target.id)
                    if target.id == "URL":
                        info["url"] = _string(node.value)
        elif isinstance(node, ast.FunctionDef):
            info["members"].add(node.name)

    if info["url"] is None:
        problems.append(_problem(ERROR, PAGE_OBJECT, cls.lineno, "The page object needs URL = \"<page address>\"."))
    elif info["url"] != inspection.get("url"):
        problems.append(_problem(ERROR, PAGE_OBJECT, cls.lineno,
                                 f"URL must be the inspected page, {inspection.get('url')}: tests may only "
                                 "visit the approved target."))

    # Locators: every call that builds one must be an observed, unique locator.
    for node in ast.walk(cls):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in NARROWING):
            if isinstance(node, ast.Attribute) and node.attr in ("first", "last") and not _is_page(node.value):
                problems.append(_problem(ERROR, PAGE_OBJECT, node.lineno,
                                         f"'.{node.attr}' picks an element by position; the inspection "
                                         "didn't verify that."))
            continue
        if not _is_page(node.func.value):
            problems.append(_problem(ERROR, PAGE_OBJECT, node.lineno,
                                     f"'.{node.func.attr}(...)' narrows another locator; only locators "
                                     "built straight from the page were verified by the inspection."))
            continue
        if node.func.attr == "locator" and [_string(a) for a in node.args] == ["body"] and not node.keywords:
            continue  # the whole page, for page_text checks
        match = observed.get(_call_key(node))
        if match is None:
            problems.append(_problem(ERROR, PAGE_OBJECT, node.lineno,
                                     f"Locator {ast.unparse(node)} was not observed in the inspection. "
                                     "Rescan the page or pick an observed locator."))
            continue
        element, loc = match
        if not loc.get("unique"):
            problems.append(_problem(ERROR, PAGE_OBJECT, node.lineno,
                                     f"Locator for element #{element['id']} matched {loc.get('match_count')} "
                                     "elements when scanned; an action could hit the wrong one."))
        elif not loc.get("stable", True):
            problems.append(_problem(WARNING, PAGE_OBJECT, node.lineno,
                                     f"Locator for element #{element['id']} depends on the element's "
                                     "position in the page; layout changes can break it."))

    # self.<prop> = page.<locator>: which element each property stands for.
    init = next((n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "__init__"), None)
    for node in ast.walk(init) if init else []:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and _self_attr(node.targets[0]):
            prop = _self_attr(node.targets[0])
            info["members"].add(prop)
            value = node.value
            if (isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute)
                    and value.func.attr in LOCATOR_METHODS and _is_page(value.func.value)):
                match = observed.get(_call_key(value))
                if match is None:
                    info["unverified"].add(prop)
                else:
                    element, loc = match
                    info["elements"][prop] = element["id"]
                    info["locators"].append({
                        "property": prop, "element_id": element["id"], "line": node.lineno,
                        "code": loc["code"], "strategy": loc.get("strategy"),
                        "unique": bool(loc.get("unique")), "stable": bool(loc.get("stable", True)),
                        "best": loc is _safe_choice(element),
                    })

    # Methods that do one plan action on one element: self.<prop>.<action>(param or "value").
    for node in cls.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        body = [s for s in node.body if not (isinstance(s, ast.Expr) and _string(s.value) is not None)]
        if len(body) != 1 or not isinstance(body[0], ast.Expr) or not isinstance(body[0].value, ast.Call):
            continue
        call = body[0].value
        if not isinstance(call.func, ast.Attribute) or call.func.attr not in PLAYWRIGHT_ACTIONS:
            continue
        prop = _self_attr(call.func.value)
        if prop not in info["elements"] and prop not in info["unverified"]:
            continue
        params = [a.arg for a in node.args.args[1:]]
        fixed = None
        if call.args:
            arg = call.args[0]
            if isinstance(arg, ast.Name) and params and arg.id == params[0]:
                fixed = None
            elif _string(arg) is not None:
                fixed = _string(arg)
            else:
                continue
        info["methods"][node.name] = (PLAYWRIGHT_ACTIONS[call.func.attr], prop, fixed, bool(params))

    for required in ("open", "wait_for_alert"):
        if required not in info["members"]:
            problems.append(_problem(ERROR, PAGE_OBJECT, cls.lineno,
                                     f"The page object needs its {required}() method."))
    return info


def _safe_choice(element):
    try:
        return choose_locator(element)
    except ValueError:
        return None


# ---------- tests ----------

def _escaped(node):
    """re.compile(re.escape("text")) → "text" (part of a url or title). None otherwise."""
    if (isinstance(node, ast.Call) and ast.unparse(node.func) == "re.compile" and len(node.args) == 1
            and not node.keywords):
        inner = node.args[0]
        if (isinstance(inner, ast.Call) and ast.unparse(inner.func) == "re.escape"
                and len(inner.args) == 1):
            return _string(inner.args[0])
    return None


class _TestReader:
    """Reads one test function: its page object variables, steps and assertions."""

    def __init__(self, func, po, problems, case_id):
        self.func, self.po, self.problems, self.case_id = func, po, problems, case_id
        self.variables = set()
        self.opened_at = None
        self.steps = []        # (method, action, element id, value, line)
        self.assertions = []   # (plan_design.expected_key form, line)
        self.read()

    def _var_member(self, node):
        """`x.member` with x a page object variable → member name."""
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id in self.variables):
            return node.attr
        return None

    def _target(self, node):
        """What expect(...) is about: ("element", id) / ("body",) / ("page",) / None."""
        member = self._var_member(node)
        if member == "body":
            return ("body",)
        if member == "page":
            return ("page",)
        if member in self.po["elements"]:
            return ("element", self.po["elements"][member])
        return None

    def read(self):
        for node in ast.walk(self.func):
            if (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Name) and node.value.func.id == self.po["class"]):
                self.variables.add(node.targets[0].id)
                args = node.value.args
                if len(args) != 1 or not (isinstance(args[0], ast.Name) and args[0].id == "page"):
                    self.problems.append(_problem(ERROR, TESTS, node.lineno,
                                                  f"Create the page object as {self.po['class']}(page).",
                                                  self.case_id))
        for node in sorted((n for n in ast.walk(self.func) if hasattr(n, "lineno")),
                           key=lambda n: (n.lineno, n.col_offset)):
            if isinstance(node, ast.Call):
                self._call(node)
            elif isinstance(node, ast.Assert):
                self._assert(node)

    def _call(self, node):
        member = self._var_member(node.func)
        if member is not None:
            if member == "open":
                self.opened_at = self.opened_at or node.lineno
            elif member in self.po["methods"]:
                action, prop, fixed, takes_value = self.po["methods"][member]
                value = fixed
                if takes_value:
                    value = _string(node.args[0]) if len(node.args) == 1 and not node.keywords else None
                    if value is None:
                        self.problems.append(_problem(ERROR, TESTS, node.lineno,
                                                      f"{member}(...) needs the approved value written "
                                                      "as a plain string.", self.case_id))
                self.steps.append((member, action, self.po["elements"].get(prop), value, node.lineno))
            return
        # expect(x.prop).matcher(value)
        if (isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Call)
                and isinstance(node.func.value.func, ast.Name) and node.func.value.func.id == "expect"):
            matcher = node.func.attr
            inner = node.func.value
            target = self._target(inner.args[0]) if len(inner.args) == 1 and not inner.keywords else None
            checks = MATCHERS.get((target[0], matcher), []) if target else []
            if not checks:
                self.problems.append(_problem(ERROR, TESTS, node.lineno,
                                              f"Assertion '{ast.unparse(node)}' doesn't match any kind "
                                              "of expected result, so it can't be checked against the plan. "
                                              "Remove it.",
                                              self.case_id))
                return
            check, read = next(((c, r) for c in checks for r in [_read_args(c, node.args)] if r is not None),
                               (checks[0], None))
            if read is None:
                example = assertion_code(check, "<po>", "<element>", "<value>", "<attribute>")
                self.problems.append(_problem(ERROR, TESTS, node.lineno,
                                              f"Assertion '{ast.unparse(node)}' must be written like "
                                              f"{example}, with the approved value as a plain string.",
                                              self.case_id))
                return
            timeout, other = _read_wait(node.keywords, "timeout")
            if other:
                self.problems.append(_problem(ERROR, TESTS, node.lineno,
                                              f"'{other}=' changes what the assertion accepts. Only timeout= "
                                              "is allowed, with the approved wait.", self.case_id))
            value, attribute = read
            element_id = target[1] if target[0] == "element" else None
            self.assertions.append(((check, element_id, value, attribute, timeout), node.lineno))

    def _assert(self, node):
        # assert "text" in x.wait_for_alert()   /   assert x.wait_for_alert() == "text"
        test = node.test
        if isinstance(test, ast.Compare) and len(test.ops) == 1:
            left, op, right = test.left, test.ops[0], test.comparators[0]
            alert = lambda n: (isinstance(n, ast.Call) and self._var_member(n.func) == "wait_for_alert")
            value, call = None, None
            if isinstance(op, ast.In) and alert(right):
                value, call = _string(left), right
            elif isinstance(op, ast.Eq) and (alert(left) or alert(right)):
                value, call = (_string(right), left) if alert(left) else (_string(left), right)
            if value is not None:
                keywords = list(call.keywords)
                if len(call.args) == 1:  # wait_for_alert(15000)
                    keywords.append(ast.keyword(arg="timeout_ms", value=call.args[0]))
                timeout, other = _read_wait(keywords, "timeout_ms")
                if other or len(call.args) > 1:
                    self.problems.append(_problem(ERROR, TESTS, node.lineno,
                                                  "wait_for_alert() only takes timeout_ms, with the approved "
                                                  "wait.", self.case_id))
                self.assertions.append((("alert_text", None, value, None, timeout), node.lineno))
                return
        self.problems.append(_problem(ERROR, TESTS, node.lineno,
                                      f"'assert {ast.unparse(test)}' doesn't match any kind of expected "
                                      "result, so it can't be checked against the plan. Remove it.", self.case_id))


# An exact check asserts at least what its "contains" form asserts, with the same value.
STRONGER = {"element_text": "element_text_is", "url_contains": "url_is", "title_contains": "title_is"}


def _stronger(written, approved):
    return STRONGER.get(approved[0]) == written[0] and written[1:] == approved[1:]


def _read_args(check, args):
    """(value, attribute) when the arguments are written as codegen.ASSERTIONS says for this
    check, else None. Values must be plain strings: a pattern or a variable could match more."""
    spec = ASSERTIONS[check][2]
    if len(args) != len(spec):
        return None
    value = attribute = None
    for node, kind in zip(args, spec):
        if kind == "value":
            value = _string(node)
            if value is None:
                return None
        elif kind == "contains":
            value = _escaped(node)
            if value is None:
                return None
        elif kind == "attribute":
            attribute = _string(node)
            if attribute is None:
                return None
        elif _string(node) != kind:
            return None
    return value, attribute


def _read_wait(keywords, name):
    """(wait in seconds or None, the first other keyword or None). A wait equal to the
    runner's default counts as none, like an expected result without timeout_s."""
    timeout, other = None, None
    for k in keywords:
        ms = k.value.value if isinstance(k.value, ast.Constant) else None
        if k.arg == name and isinstance(ms, int) and not isinstance(ms, bool) and ms > 0:
            timeout = ms // 1000 if ms % 1000 == 0 else ms / 1000
        else:
            other = other or (k.arg or "**")
    return (None if timeout == DEFAULT_TIMEOUT_S else timeout), other


def _check_test_rules(tree, po, problems):
    """Tests use only the page object: no page.*, no locators, no try/except or skipping."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id == "page":
                problems.append(_problem(ERROR, TESTS, node.lineno,
                                         f"Tests may only use the page object, not page.{node.attr}."))
            elif node.attr in LOCATOR_METHODS or node.attr == "goto":
                problems.append(_problem(ERROR, TESTS, node.lineno,
                                         f"'.{node.attr}' builds a locator or navigates; that belongs in "
                                         "the page object."))
            elif node.attr in SKIPPING and isinstance(node.value, (ast.Name, ast.Attribute)) \
                    and "pytest" in ast.unparse(node.value):
                problems.append(_problem(ERROR, TESTS, node.lineno,
                                         f"pytest.{node.attr} isn't allowed: it hides real failures."))
        elif isinstance(node, (ast.Try, ast.With)) or type(node).__name__ == "TryStar":
            problems.append(_problem(ERROR, TESTS, node.lineno,
                                     "try/except and with-blocks aren't allowed in tests: they can hide failures."))
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            # A fixture or hook in the test file could replace the runner's own (the
            # network limit, the timeouts), so tests are plain functions.
            if node.decorator_list:
                problems.append(_problem(ERROR, TESTS, node.lineno,
                                         "Decorators aren't allowed in tests: they could change "
                                         "fixtures the runner relies on."))
            if node.name.startswith("pytest_") or isinstance(node, ast.ClassDef):
                problems.append(_problem(ERROR, TESTS, node.lineno,
                                         f"'{node.name}' isn't allowed in tests: write plain test functions."))

    # Members used on page object variables must exist; `x.page` only inside expect(...).
    variables = {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign)
                 and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)
                 and n.value.func.id == po["class"] for t in n.targets if isinstance(t, ast.Name)}
    allowed_page = {id(c.args[0]) for c in ast.walk(tree) if isinstance(c, ast.Call)
                    and isinstance(c.func, ast.Name) and c.func.id == "expect" and c.args}
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id in variables):
            if node.attr not in po["members"]:
                problems.append(_problem(ERROR, TESTS, node.lineno,
                                         f"{po['class']} has no member '{node.attr}'."))
            elif node.attr.startswith("_") or node.attr == "alerts":
                problems.append(_problem(ERROR, TESTS, node.lineno,
                                         f"'{node.attr}' is internal to the page object."))
            elif node.attr == "page" and id(node) not in allowed_page:
                problems.append(_problem(ERROR, TESTS, node.lineno,
                                         "Tests may use the page object's page only inside expect(...) "
                                         "for url and title checks."))


def check_intent(tree, po, plan, problems):
    """One test per approved case, its steps in order with the approved values, every expected
    result asserted with its approved value. Returns {case id: test function name}."""
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    by_case, matched = {}, set()
    for case in plan["cases"]:
        prefix = test_prefix(case["id"])
        found = [f for f in functions if f.name == prefix or f.name.startswith(prefix + "_")]
        matched.update(f.name for f in found)
        cid = case["id"]
        if not found:
            problems.append(_problem(ERROR, TESTS, None,
                                     f"No test for {cid} ({case['title']}). Add one named {prefix}_...", cid))
            continue
        if len(found) > 1:
            problems.append(_problem(ERROR, TESTS, found[1].lineno,
                                     f"{cid} has {len(found)} tests; there must be exactly one.", cid))
        func = found[0]
        by_case[cid] = func.name
        if func.args.args and [a.arg for a in func.args.args] != ["page"]:
            problems.append(_problem(ERROR, TESTS, func.lineno,
                                     f"{func.name} must take exactly one argument: page.", cid))

        reader = _TestReader(func, po, problems, cid)
        if not reader.variables:
            problems.append(_problem(ERROR, TESTS, func.lineno,
                                     f"{func.name} doesn't create the page object.", cid))
            continue
        first_step = reader.steps[0][4] if reader.steps else None
        if reader.opened_at is None or (first_step and reader.opened_at > first_step):
            problems.append(_problem(ERROR, TESTS, func.lineno,
                                     f"{func.name} must call open() before its first step.", cid))

        var = sorted(reader.variables)[0]

        # Steps: the same actions on the same elements with the same values, in order.
        approved = [(s["action"], s["element_id"], s["value"] if ACTIONS.get(s["action"]) else None)
                    for s in case["steps"]]
        actual = [(a, e, v if ACTIONS.get(a) else None) for _, a, e, v, _ in reader.steps]
        for i in range(max(len(approved), len(actual))):
            want = approved[i] if i < len(approved) else None
            got = actual[i] if i < len(actual) else None
            line = reader.steps[i][4] if i < len(reader.steps) else func.lineno
            if want == got:
                continue
            if got is None:
                problems.append(_problem(ERROR, TESTS, line,
                                         f"Step {i + 1} ({_step(want)}) is missing.", cid,
                                         _step_hint(po, var, want)))
            elif want is None:
                problems.append(_problem(ERROR, TESTS, line,
                                         f"Extra step {i + 1} ({_step(got)}) isn't in the approved case.", cid))
            else:
                problems.append(_problem(ERROR, TESTS, line,
                                         f"Step {i + 1} should be {_step(want)}, but the test does {_step(got)}.",
                                         cid, _step_hint(po, var, want)))

        # Expected results: each approved one asserted with its approved value (and wait).
        remaining = list(reader.assertions)
        last_step = reader.steps[-1][4] if reader.steps else 0
        for n, e in enumerate(case["expected"], start=1):
            key = expected_key(e)
            hit = next((a for a in remaining if a[0] == key), None) or next(
                (a for a in remaining if _stronger(a[0], key)), None)
            if hit is None:
                problems.append(_problem(ERROR, TESTS, func.lineno,
                                         f"Expected result {n} ({describe_expected(key)}) is not asserted "
                                         "with its approved value.", cid, _assert_hint(po, var, key)))
                continue
            remaining.remove(hit)
            if hit[1] < last_step:
                problems.append(_problem(WARNING, TESTS, hit[1],
                                         f"Expected result {n} is checked before the last step.", cid))
        for key, line in remaining:
            problems.append(_problem(ERROR, TESTS, line,
                                     f"Assertion {describe_expected(key)} isn't in the approved case.", cid))

    for f in functions:
        if f.name not in matched:
            problems.append(_problem(WARNING, TESTS, f.lineno,
                                     f"{f.name} doesn't belong to any approved case."))
    return by_case


def _step(step):
    action, element_id, value = step
    target = f"element #{element_id}" if element_id is not None else "an unverified locator"
    return f"{action} {target}" + (f" with {value!r}" if value is not None else "")


# ---------- entry point ----------

def summarize(problems):
    return {
        "errors": sum(p["level"] == ERROR for p in problems),
        "warnings": sum(p["level"] == WARNING for p in problems),
    }


def check_code(page_object, tests, plan, inspection):
    """Run every check. Returns {"problems", "summary", "locators", "tests_by_case", "ready"}."""
    problems = []
    po_tree = _parse(page_object, PAGE_OBJECT, problems)
    po = None
    if po_tree is not None:
        _check_safety(po_tree, PAGE_OBJECT, PAGE_OBJECT_IMPORTS, problems,
                      allowed_attributes={"set_input_files"})
        _check_uploads(po_tree, problems)
        po = read_page_object(po_tree, inspection, problems)
        if po is not None:
            for case in plan["cases"]:
                used = {s["element_id"] for s in case["steps"]} | {
                    e["element_id"] for e in case["expected"] if CHECKS.get(e["check"], (False,))[0]}
                for element_id in sorted(used - set(po["elements"].values())):
                    problems.append(_problem(ERROR, PAGE_OBJECT, None,
                                             f"Element #{element_id}, used by {case['id']}, has no locator "
                                             "property in the page object.", case["id"]))

    tests_tree = _parse(tests, TESTS, problems)
    by_case = {}
    if tests_tree is not None:
        module = module_name(po["class"]) if po else None
        _check_safety(tests_tree, TESTS, TEST_IMPORTS, problems, extra_module=module)
        if po is None:
            problems.append(_problem(ERROR, TESTS, None,
                                     "The tests can't be checked until the page object is fixed."))
        else:
            imported = any(isinstance(n, ast.ImportFrom) and n.module == module
                           and po["class"] in {a.name for a in n.names} for n in tests_tree.body)
            if not imported:
                problems.append(_problem(ERROR, TESTS, 1,
                                         f"The tests must import {po['class']} with "
                                         f"'from {module} import {po['class']}'."))
            _check_test_rules(tests_tree, po, problems)
            by_case = check_intent(tests_tree, po, plan, problems)

    problems.sort(key=lambda p: (p["file"] != PAGE_OBJECT, p["level"] != ERROR, p["line"] or 0))
    summary = summarize(problems)
    return {
        "problems": problems,
        "summary": summary,
        "locators": po["locators"] if po else [],
        "tests_by_case": by_case,
        "ready": summary["errors"] == 0,
    }
