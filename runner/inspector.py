"""Opens a page in a visible browser and extracts its interactive elements.

Usage (quick test):
    uv run python runner/inspector.py https://example.com
    uv run python runner/inspector.py https://example.com "#login-form"
    uv run python runner/inspector.py https://example.com --headless   # no window (CI / servers)

The report is saved as JSON in the `inspection_results/` folder at the project root.

The result is plain JSON-serialisable data. Everything in it was OBSERVED on the
page (or verified against the live page, for locators). Nothing is guessed.
"""

import argparse
import base64
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from urllib.parse import urlparse

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

MAX_ELEMENTS = 300  # cap per scan so huge pages stay fast and fit in a model prompt
NETWORK_IDLE_MS = 5000  # best-effort wait so script-rendered pages (SPAs) can finish
TEXT_LIMIT = 80  # text/labels are cut here; locators on cut text are skipped
MAX_SCREENSHOT_HEIGHT = 6000  # px; very long pages are cut so the image stays small
RESULTS_DIR = (
    Path(__file__).resolve().parent.parent / "inspection_results"
)  # reports go here

# Printed at the very top of every report so a reader knows how to read "locators".
LOCATORS_EXPLANATION = {
    "what_locators_are": (
        "Each element has a 'locators' list: the candidate Playwright locators found for "
        "that element, best first. Every candidate was run against the live page, so "
        "'match_count' is what was actually observed, not a guess. Candidates that matched "
        "nothing were dropped. An empty list means no usable locator was found."
    ),
    "fields": {
        "strategy": (
            "How the locator finds the element: test_id (data-testid), role (ARIA role + "
            "accessible name), label (form label text), placeholder, text (visible text, "
            "only for elements with no ARIA role), css_id (id attribute), css_data_test / "
            "css_data_cy / css_data_qa (other test attributes), css_name (name attribute), "
            "css_data_id (data-*id attribute, e.g. data-product-id), css_scoped (attributes "
            "and meaningful classes inside ancestor classes, for repeated items such as "
            "product cards), css_href (link target), css_path (position in the page, last "
            "resort)."
        ),
        "code": "The Playwright (Python) call that builds the locator, e.g. page.<code>.",
        "match_count": "How many elements on the WHOLE page this locator matched when scanned.",
        "unique": (
            "true when match_count is exactly 1. Only a unique locator is safe for an "
            "action (click, fill) because it can only hit this one element. false means it "
            "also matches other elements and would be ambiguous."
        ),
        "stable": (
            "true when the locator relies on meaningful page content (test id, role/name, "
            "label, id, ...) and should survive layout changes. false (only css_path) means "
            "it relies on the element's position in the page, so adding, removing or moving "
            "elements can break it or make it point at the wrong element."
        ),
    },
    "found_by": (
        "Set on elements that are clickable without being a button, link or form field "
        "(e.g. an <a> without href whose click is handled by a script): 'onclick' "
        "(onclick attribute), 'tabindex', or 'pointer_cursor' (the mouse pointer turns into "
        "a hand). A sign, not proof: check that the element really does something."
    ),
    "clipped": (
        "true when the element has a size but lies outside an area that cuts off what "
        "doesn't fit (overflow: hidden), so it can't be seen yet, e.g. an overlay or menu that "
        "opens on hover. Playwright still counts it as visible."
    ),
    "how_to_choose": (
        "Prefer the first locator with unique=true and stable=true. If only a stable=false "
        "locator is unique, treat it as fragile and ask the tester to confirm."
    ),
}

# JavaScript that runs INSIDE the page. It only reads the page and returns plain data.
COLLECT_JS = r"""
([maxElements, textLimit]) => {
  const root = document;

  const selector = [
    'a[href]', 'button', 'input', 'select', 'textarea', 'summary',
    '[contenteditable=""]', '[contenteditable="true"]',
    '[role=button]', '[role=link]', '[role=checkbox]', '[role=radio]',
    '[role=switch]', '[role=tab]', '[role=menuitem]', '[role=combobox]',
    '[role=textbox]', '[role=searchbox]', '[role=option]',
  ].join(',');

  const wanted = ['id', 'name', 'type', 'placeholder', 'aria-label', 'aria-labelledby',
                  'href', 'data-testid', 'data-test', 'data-cy', 'data-qa', 'role',
                  'title', 'alt', 'required', 'readonly', 'pattern', 'minlength',
                  'maxlength', 'min', 'max', 'target', 'aria-disabled',
                  'aria-checked', 'aria-expanded'];

  // Icon fonts put private-use characters into the text (e.g. "\ue8f8 Products"): not words.
  const ICON_CHARS = /[\ue000-\uf8ff]/g;
  const norm = (s, n = textLimit) =>
    (s || '').replace(ICON_CHARS, '').replace(/\s+/g, ' ').trim().slice(0, n);
  const hasIcons = (s) => /[\ue000-\uf8ff]/.test(s || '');

  // Elements that work as buttons without saying so: <a> with no href, or a <div>/<li> with a
  // click handler added by script. The DOM doesn't show script handlers, so these signs are
  // used instead: an onclick attribute, a tabindex, or the pointer cursor (only on the
  // outermost element that has it, because children inherit the cursor). Elements that hold a
  // real control are skipped: the control itself is collected.
  const NOT_CLICKABLE = new Set(['HTML', 'BODY', 'LABEL', 'OPTION', 'OPTGROUP', 'SCRIPT',
                                 'STYLE', 'HEAD', 'TITLE', 'META', 'LINK', 'NOSCRIPT']);
  const clickableHint = (el) => {
    if (NOT_CLICKABLE.has(el.tagName)) return null;
    let hint = null;
    if (el.hasAttribute('onclick')) hint = 'onclick';
    else if (el.hasAttribute('tabindex') && Number(el.getAttribute('tabindex')) >= 0) hint = 'tabindex';
    else if (getComputedStyle(el).cursor === 'pointer') {
      const parent = el.parentElement;
      if (!parent || getComputedStyle(parent).cursor !== 'pointer') hint = 'pointer_cursor';
    }
    if (hint && el.querySelector(selector)) return null;
    return hint;
  };

  // Collect matching elements in page order. Also looks inside open shadow roots
  // (querySelectorAll cannot). `inside`: an ancestor was already collected, so a hint on
  // this element is just the ancestor's clickable area.
  const found = [];
  const hints = new Map();
  const visit = (node, inside) => {
    let taken = inside;
    if (node.nodeType === 1) {
      if (node.matches(selector)) {
        found.push(node);
        taken = true;
      } else if (!inside) {
        const hint = clickableHint(node);
        if (hint) {
          found.push(node);
          hints.set(node, hint);
          taken = true;
        }
      }
    }
    if (node.shadowRoot) for (const c of node.shadowRoot.children) visit(c, taken);
    for (const c of node.children) visit(c, taken);
  };
  visit(root, false);

  // Classes that say what something IS (add-to-cart, productinfo), not how it looks or what
  // state it is in (btn, col-sm-4, active), and not generated names (css-1x2y3z).
  const LOOK_OR_STATE = /^(btn(-[a-z]+)*|col(-[a-z0-9]+)*|row|container(-fluid)?|clearfix|pull-(left|right)|float-[a-z]+|text-[a-z]+|bg-[a-z]+|d-[a-z-]+|[mp][trblxy]?-\d+|padding-[a-z]+|active|show|open|in|fade|collapse|collapsed|hover|focus|selected|disabled|hidden|visible|ng-[a-z-]+|is-[a-z-]+|has-[a-z-]+)$/i;
  const meaningfulClasses = (el) => [...el.classList].filter(c =>
    /^[a-z][a-z0-9_-]{1,40}$/i.test(c) && !LOOK_OR_STATE.test(c) && !/\d{3,}|^css-|^sc-/.test(c));
  const cssEscape = (c) => (window.CSS && CSS.escape) ? CSS.escape(c) : c;

  // A short CSS selector made of attributes and meaningful classes that matches only this
  // element, or null. Tries the element's own data-*id attributes and classes, then scopes
  // them with one or two ancestor classes (e.g. ".features_items .productinfo
  // [data-product-id="1"]"). Used for repeated items such as product cards.
  const scopedCss = (el, dataIds) => {
    if (el.getRootNode() !== document) return null;
    const tag = el.tagName.toLowerCase();
    const bases = Object.entries(dataIds).map(([n, v]) => `${tag}[${n}=${quoteAttr(v)}]`)
      .concat(meaningfulClasses(el).slice(0, 3).map(c => `${tag}.${cssEscape(c)}`));
    if (!bases.length) return null;
    const scopes = [];
    for (let a = el.parentElement; a && a !== document.body && scopes.length < 8; a = a.parentElement) {
      for (const c of meaningfulClasses(a).slice(0, 2)) scopes.push('.' + cssEscape(c));
    }
    const only = (css) => {
      try {
        const m = document.querySelectorAll(css);
        return m.length === 1 && m[0] === el;
      } catch (e) {
        return false;
      }
    };
    for (const base of bases) {
      if (only(base)) return base;
      for (const s of scopes) if (only(`${s} ${base}`)) return `${s} ${base}`;
      for (let far = 1; far < scopes.length; far++) {
        for (let near = 0; near < far; near++) {
          const css = `${scopes[far]} ${scopes[near]} ${base}`;
          if (only(css)) return css;
        }
      }
    }
    return null;
  };

  // Hidden on screen although it has a box: it lies wholly outside an ancestor that cuts off
  // its content (overflow other than visible), e.g. a hover overlay pushed out of its card.
  // Playwright still counts it as visible.
  const clipped = (el) => {
    const e = el.getBoundingClientRect();
    for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (cs.overflowX === 'visible' && cs.overflowY === 'visible') continue;
      const r = a.getBoundingClientRect();
      const overlaps = e.right > r.left && e.left < r.right && e.bottom > r.top && e.top < r.bottom;
      if (!overlaps) return true;
    }
    return false;
  };

  // Text of a <label> without the text of the controls inside it
  // (a label wrapping a <select> would otherwise include every option).
  const labelText = (label) => {
    const copy = label.cloneNode(true);
    copy.querySelectorAll('input, select, textarea, button').forEach(n => n.remove());
    return copy.textContent;
  };

  // Visible name of a field: aria-label, aria-labelledby, then <label> (for= or wrapping).
  const labelOf = (el) => {
    if (el.getAttribute('aria-label')) return norm(el.getAttribute('aria-label'));
    const by = el.getAttribute('aria-labelledby');
    if (by) {
      const scopeRoot = el.getRootNode();
      const t = by.split(/\s+/).map(id => {
        const n = scopeRoot.getElementById ? scopeRoot.getElementById(id) : null;
        return n ? n.textContent : '';
      }).join(' ');
      if (norm(t)) return norm(t);
    }
    if (el.labels && el.labels.length) {
      return norm([...el.labels].map(labelText).join(' '));
    }
    return '';
  };

  const textOf = (el) => {
    if (el.tagName === 'INPUT') {
      return ['submit', 'button', 'reset'].includes(el.type) ? norm(el.value) : '';
    }
    if (el.tagName === 'SELECT' || el.tagName === 'TEXTAREA') return '';
    return norm(el.innerText || el.textContent);
  };

  const quoteAttr = (v) => '"' + v.replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '"';

  // Position-based path from the nearest ancestor with a unique id (or the root).
  // Fragile, so Python only uses it as a last-resort locator.
  const cssPath = (el) => {
    const parts = [];
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
      const tree = n.getRootNode();
      if (n.id && tree.querySelectorAll('[id=' + quoteAttr(n.id) + ']').length === 1) {
        parts.unshift('[id=' + quoteAttr(n.id) + ']');
        break;
      }
      const tag = n.tagName.toLowerCase();
      const same = [...(n.parentElement ? n.parentElement.children : [n])]
                     .filter(s => s.tagName === n.tagName);
      parts.unshift(same.length > 1 ? `${tag}:nth-of-type(${same.indexOf(n) + 1})` : tag);
    }
    return parts.join(' > ');
  };

  const buttonLike = ['submit', 'button', 'reset', 'image'];
  const elements = found
    .filter(el => el.type !== 'hidden')
    .slice(0, maxElements)
    .map(el => {
      const box = el.getBoundingClientRect();
      const attrs = {};
      wanted.forEach(n => {
        if (el.hasAttribute(n)) attrs[n] = el.getAttribute(n).slice(0, 300);
      });
      // value identifies buttons/radios/checkboxes; never record typed text or passwords
      if (el.tagName === 'INPUT' && [...buttonLike, 'radio', 'checkbox'].includes(el.type)
          && el.hasAttribute('value')) {
        attrs.value = el.getAttribute('value').slice(0, 300);
      }
      // data-*id attributes (data-product-id="1") identify repeated items
      const dataIds = {};
      for (const a of el.attributes) {
        if (/^data-[a-z0-9_-]*id$/i.test(a.name) && a.name !== 'data-testid' && a.value
            && Object.keys(dataIds).length < 3) {
          dataIds[a.name] = a.value.slice(0, 100);
        }
      }
      Object.assign(attrs, dataIds);
      const form = el.closest('form');
      const out = {
        tag: el.tagName.toLowerCase(),
        text: textOf(el),
        label: labelOf(el),
        attributes: attrs,
        visible: box.width > 0 && box.height > 0 &&
                 getComputedStyle(el).visibility !== 'hidden',
        // :disabled also covers inputs inside <fieldset disabled>
        enabled: !el.matches(':disabled') && el.getAttribute('aria-disabled') !== 'true',
        form: form ? (form.id || form.getAttribute('name') || 'form') : null,
        css_path: cssPath(el),
        scoped_css: scopedCss(el, dataIds),
        // position on the page (not the viewport), used to draw boxes on the screenshot
        box: box.width > 0 && box.height > 0 ? {
          x: Math.round(box.left + window.scrollX), y: Math.round(box.top + window.scrollY),
          w: Math.round(box.width), h: Math.round(box.height),
        } : null,
      };
      if (el.tagName === 'INPUT' && ['checkbox', 'radio'].includes(el.type)) {
        out.checked = el.checked;
      }
      if (el.tagName === 'SELECT') {
        out.options = [...el.options].slice(0, 50).map(o => norm(o.text, 60));
      }
      if (el.getRootNode() instanceof ShadowRoot) out.in_shadow_dom = true;
      if (hints.has(el)) out.found_by = hints.get(el);
      if (out.visible && clipped(el)) out.clipped = true;
      // text with its icon characters, for an exact locator when the cleaned text isn't unique
      if (!['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName) && !out.label
          && hasIcons(el.innerText || el.textContent)) {
        out.raw_text = (el.innerText || el.textContent).replace(/\s+/g, ' ').trim().slice(0, textLimit);
      }
      return out;
    });

  return {elements, total: found.filter(el => el.type !== 'hidden').length};
}
"""

# input types that have a different ARIA role than "textbox"
INPUT_ROLES = {
    "checkbox": "checkbox",
    "radio": "radio",
    "search": "searchbox",
    "number": "spinbutton",
    "range": "slider",
    "submit": "button",
    "button": "button",
    "reset": "button",
    "image": "button",
}
# input types with no ARIA role that get_by_role can find
INPUT_NO_ROLE = {"file", "color", "date", "datetime-local", "month", "time", "week"}


def guess_role(el):
    """Map an element to its ARIA role, used for get_by_role locators."""
    tag, attrs = el["tag"], el["attributes"]
    explicit = attrs.get("role", "").split(" ")[0].lower()
    if explicit:  # an explicit role="..." overrides the tag (e.g. <a role="button">)
        return explicit
    if tag == "a":  # an <a> without href has no role (Playwright and browsers agree)
        return "link" if "href" in attrs else None
    if tag == "button":
        return "button"
    if tag == "select":
        return "combobox"
    if tag == "textarea":
        return "textbox"
    if tag == "input":
        input_type = attrs.get("type", "text").lower()
        if input_type in INPUT_NO_ROLE:
            return None
        return INPUT_ROLES.get(input_type, "textbox")
    return None


def css_quote(value):
    """Quote a value for a CSS attribute selector, e.g. [id="a\\"b"]."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def build_locators(page, el):
    """Build candidate locators, best first, and count how many elements each matches.

    unique=True means the locator matches exactly one element (safe to act on).
    stable=False marks position-based locators that break when the layout changes.
    """
    attrs, q = el["attributes"], json.dumps  # json.dumps quotes strings safely
    options = []  # (strategy, code, playwright locator)

    if attrs.get("data-testid"):
        v = attrs["data-testid"]
        options.append(("test_id", f"get_by_test_id({q(v)})", page.get_by_test_id(v)))

    # Skip role locators for long names: the text was cut at TEXT_LIMIT characters,
    # so it would not match the element's real accessible name.
    # Text with icon-font characters was cleaned ("\ue8f8 Products" → "Products"), so it can't
    # match exactly: match it as a substring first (readable), then exactly with the icon
    # character (precise, e.g. "Cart" when "View Cart" exists too). The counts below say
    # which of them is unique.
    raw = el.get("raw_text")
    exact = not raw
    exact_code = ", exact=True" if exact else ""
    role, name = guess_role(el), (el["label"] or el["text"])
    if role and name and len(name) < TEXT_LIMIT:
        options.append(
            (
                "role",
                f"get_by_role({q(role)}, name={q(name)}{exact_code})",
                page.get_by_role(role, name=name, exact=exact),
            )
        )
        if raw and len(raw) < TEXT_LIMIT:
            options.append(
                (
                    "role",
                    f"get_by_role({q(role)}, name={q(raw)}, exact=True)",
                    page.get_by_role(role, name=raw, exact=True),
                )
            )
        elif exact and safe_count(page.get_by_role(role, name=name, exact=True)) == 0:
            # The accessible name has more than the text shows, e.g. an icon drawn with CSS
            # (::before) adds a private-use character: "\uf07a Cart". Allow anything that
            # isn't a letter or digit before the text.
            pattern = r"^\W*" + re.sub(r"([\\.^$|?*+()\[\]{}])", r"\\\1", name) + "$"
            options.append(
                (
                    "role",
                    f"get_by_role({q(role)}, name=re.compile({q(pattern)}))",
                    page.get_by_role(role, name=re.compile(pattern)),
                )
            )

    if el["label"] and el["tag"] in ("input", "select", "textarea"):
        options.append(
            (
                "label",
                f"get_by_label({q(el['label'])}, exact=True)",
                page.get_by_label(el["label"], exact=True),
            )
        )

    if attrs.get("placeholder"):
        v = attrs["placeholder"]
        options.append(
            (
                "placeholder",
                f"get_by_placeholder({q(v)}, exact=True)",
                page.get_by_placeholder(v, exact=True),
            )
        )

    # Elements with no ARIA role (e.g. <summary>) can still be found by their text.
    if not role and el["text"] and len(el["text"]) < TEXT_LIMIT:
        options.append(
            (
                "text",
                f"get_by_text({q(el['text'])}{exact_code})",
                page.get_by_text(el["text"], exact=exact),
            )
        )

    if attrs.get("id"):
        css = f"[id={css_quote(attrs['id'])}]"
        options.append(("css_id", f"locator({q(css)})", page.locator(css)))

    # Sites that use another test attribute than data-testid (data-test, data-cy, ...)
    for attr in ("data-test", "data-cy", "data-qa"):
        if attrs.get(attr):
            css = f"[{attr}={css_quote(attrs[attr])}]"
            options.append(
                (
                    f"css_{attr.replace('-', '_')}",
                    f"locator({q(css)})",
                    page.locator(css),
                )
            )

    if attrs.get("name"):
        css = f"{el['tag']}[name={css_quote(attrs['name'])}]"
        options.append(("css_name", f"locator({q(css)})", page.locator(css)))

    # data-product-id="1" and the like
    for attr in sorted(a for a in attrs if re.fullmatch(r"data-[a-z0-9_-]*id", a, re.I)
                       and a != "data-testid"):
        css = f"{el['tag']}[{attr}={css_quote(attrs[attr])}]"
        options.append(("css_data_id", f"locator({q(css)})", page.locator(css)))

    # Attributes and meaningful classes scoped by ancestor classes, for repeated items
    # (".features_items .productinfo a[data-product-id=\"1\"]"). Unique when found in the page.
    if el.get("scoped_css") and all(el["scoped_css"] != f"{el['tag']}[{a}={css_quote(v)}]"
                                    for a, v in attrs.items()):
        css = el["scoped_css"]
        options.append(("css_scoped", f"locator({q(css)})", page.locator(css)))

    # javascript: links ("javascript:void();") all share one href, so it says nothing
    if el["tag"] == "a" and attrs.get("href") and not attrs["href"].lower().startswith("javascript:"):
        css = f"a[href={css_quote(attrs['href'])}]"
        options.append(("css_href", f"locator({q(css)})", page.locator(css)))

    results = []
    for strategy, code, locator in options:
        count = safe_count(locator)
        if count > 0:  # a locator that matches nothing is not a usable candidate
            results.append(
                {
                    "strategy": strategy,
                    "code": code,
                    "match_count": count,
                    "unique": count == 1,
                    "stable": True,
                }
            )

    # Last resort: if nothing above is unique, offer a position-based locator so the
    # element can still be targeted. It is marked stable=False for the tester.
    if not any(r["unique"] for r in results) and el.get("css_path"):
        css = el["css_path"]
        count = safe_count(page.locator(css))
        if count > 0:
            results.append(
                {
                    "strategy": "css_path",
                    "code": f"locator({q(css)})",
                    "match_count": count,
                    "unique": count == 1,
                    "stable": False,
                }
            )
    return results


def safe_count(locator):
    """Count matches; an unusable locator counts as 0 instead of aborting the scan."""
    try:
        return locator.count()
    except PlaywrightError:
        return 0


def inspect_page(url, headless=False):
    """Open `url` in a (visible) browser and return the structured findings."""
    if not url.startswith(("http://", "https://")):
        raise ValueError("URL must start with http:// or https://")

    started = perf_counter()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        try:
            page = browser.new_page()
            response = page.goto(url, wait_until="load")
            try:  # best effort: pages that never go idle are scanned as they are
                page.wait_for_load_state("networkidle", timeout=NETWORK_IDLE_MS)
            except PlaywrightTimeoutError:
                pass

            collected = page.evaluate(COLLECT_JS, [MAX_ELEMENTS, TEXT_LIMIT])

            elements = []
            # Numbered 1..n in page order for THIS scan only. A later rescan
            # numbers its own elements again from 1.
            for i, el in enumerate(collected["elements"], start=1):
                el["id"] = i
                el["locators"] = build_locators(page, el)
                del el["css_path"]  # internal helpers, already turned into locators
                el.pop("scoped_css", None)
                el.pop("raw_text", None)
                elements.append(el)

            screenshot, cut = take_screenshot(page)
            status = response.status if response else None
            result = {
                "about_locators": LOCATORS_EXPLANATION,  # keep first: top of every report
                "url": page.url,  # final URL, after any redirects
                "requested_url": url,
                "title": page.title(),
                "scanned_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "http_status": status,
                "browser": f"chromium {browser.version}",
                "scan_seconds": round(perf_counter() - started, 2),
                "element_count": len(elements),
                "truncated": collected["total"] > len(elements),
                "warnings": scan_warnings(
                    page, status, collected["total"], elements
                ),
                "elements": elements,
                "screenshot_png": screenshot,  # base64; the backend saves it as a file
            }
            if cut:
                result["warnings"].append(
                    f"The screenshot shows only the top {MAX_SCREENSHOT_HEIGHT}px of the page."
                )
            return result
        finally:
            browser.close()


def take_screenshot(page):
    """Full-page PNG as base64, cut at MAX_SCREENSHOT_HEIGHT. Returns (png, was_cut)."""
    page.evaluate("window.scrollTo(0, 0)")
    width, height = page.evaluate(
        "[document.documentElement.scrollWidth, document.documentElement.scrollHeight]"
    )
    clip = {"x": 0, "y": 0, "width": width, "height": min(height, MAX_SCREENSHOT_HEIGHT)}
    png = page.screenshot(full_page=True, clip=clip)
    return base64.b64encode(png).decode("ascii"), height > MAX_SCREENSHOT_HEIGHT


def scan_warnings(page, status, total, elements):
    """Things the tester should know about because they limit what was observed."""
    warnings = []
    if status is not None and status >= 400:
        warnings.append(
            f"The page answered with HTTP {status}; it may be an error page."
        )
    iframes = len(page.frames) - 1
    if iframes > 0:
        warnings.append(f"{iframes} iframe(s) on the page were NOT inspected.")
    if total > len(elements):
        warnings.append(
            f"Only the first {len(elements)} of {total} elements are listed."
        )
    if not elements:
        warnings.append("No interactive elements found.")
    return warnings


def save_report(result, folder=RESULTS_DIR):
    """Write the report to `folder` (created if needed) and return the file path."""
    folder.mkdir(parents=True, exist_ok=True)
    host = re.sub(r"[^A-Za-z0-9.-]+", "_", urlparse(result["url"]).netloc) or "page"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    path = folder / f"{host}_{stamp}.json"
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url")
    parser.add_argument(
        "--headless", action="store_true", help="do not show the browser"
    )
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # so emojis print on Windows
    report = inspect_page(args.url, args.headless)
    report.pop("screenshot_png", None)  # keep the CLI report small
    saved = save_report(report)
    print(f"{report['element_count']} elements from {report['url']}")
    for warning in report["warnings"]:
        print(f"warning: {warning}")
    print(f"Report saved to: {saved}")
