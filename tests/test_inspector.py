"""The inspector on a local page: elements that are clickable without being buttons or links
(automationexercise.com's "Add to cart"), hover overlays, icon characters in names and
locators for repeated items. Needs Playwright's Chromium; skipped without it."""
import http.server
import threading

import pytest
from chromium_check import chromium_launches

from runner import inspector

# Each part is a case seen on automationexercise.com, made small.
PAGE = """<!doctype html><title>Shop</title>
<style>
  .btn { cursor: pointer; }
  .card { width: 200px; overflow: hidden; position: relative; }
  .overlay { position: absolute; top: 100%; height: 0; }  /* pushed out of the card: hover shows it */
  .card:hover .overlay { top: 0; height: auto; }
  .tile { cursor: pointer; padding: 4px; }
  .fa-cart::before { content: "\\f07a"; }   /* an icon font drawn with CSS */
</style>
<nav>
  <a href="/products"> Products</a>
  <a href="/cart"><i class="fa-cart"></i> Cart</a>
  <a href="/cart">View Cart</a>
  <a href="javascript:void();">Js one</a>
  <a href="javascript:void();">Js two</a>
</nav>
<section class="features_items">
  <div class="card"><div class="productinfo"><p>Blue Top</p>
    <a data-product-id="1" class="btn btn-default add-to-cart">Add to cart</a></div>
    <div class="overlay"><div class="overlay-content">
      <a data-product-id="1" class="btn btn-default add-to-cart">Add to cart</a></div></div></div>
  <div class="card"><div class="productinfo"><p>Men Tshirt</p>
    <a data-product-id="2" class="btn btn-default add-to-cart">Add to cart</a></div></div>
</section>
<section class="recommended_items"><div class="item"><div class="productinfo">
  <a data-product-id="1" class="btn btn-default add-to-cart">Add to cart</a></div></div></section>
<div class="tile" id="t1"><span>Whole tile</span> <b>is clickable</b></div>
<div class="tile"><button>Real button</button> tile with a button</div>
<span onclick="go()">Onclick span</span>
<li tabindex="0">Focusable item</li>
<label style="cursor:pointer">Remember <input type="checkbox"></label>
<a name="top">Just an anchor</a>
<script>
  // handlers added by script: invisible in the DOM, like jQuery's
  document.querySelectorAll('.add-to-cart').forEach(a => a.addEventListener('click', () => {}));
</script>
"""


@pytest.fixture(scope="module")
def scan():
    if not chromium_launches():
        pytest.skip("Playwright's Chromium isn't installed (uv run playwright install chromium)")

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield inspector.inspect_page(f"http://127.0.0.1:{server.server_port}/", headless=True)
    finally:
        server.shutdown()


def by_text(result, text):
    return [e for e in result["elements"] if e["text"] == text]


def codes(element, unique=True):
    return [l["code"] for l in element["locators"] if l["unique"] == unique and l["stable"]]


def test_clickable_elements_without_a_role_are_collected(scan):
    carts = by_text(scan, "Add to cart")
    assert len(carts) == 4
    assert all(e["found_by"] == "pointer_cursor" and e["tag"] == "a" for e in carts)
    assert by_text(scan, "Onclick span")[0]["found_by"] == "onclick"
    assert by_text(scan, "Focusable item")[0]["found_by"] == "tabindex"


def test_a_clickable_area_is_one_element_and_holds_no_control(scan):
    tiles = [e for e in scan["elements"] if e.get("found_by") and "tile" in e["text"].lower()]
    assert [e["text"] for e in tiles] == ["Whole tile is clickable"]  # not its <span> and <b>
    assert by_text(scan, "Real button")  # the button itself, not the tile around it


def test_labels_and_plain_anchors_are_not_clickables(scan):
    assert not [e for e in scan["elements"] if e["tag"] == "label"]
    assert not by_text(scan, "Just an anchor")
    assert all("found_by" not in e for e in scan["elements"] if e["tag"] in ("input", "button"))


def test_repeated_items_get_a_unique_stable_locator(scan):
    features, overlay, second, recommended = by_text(scan, "Add to cart")
    # nearest ancestor classes first, then pairs: the shortest selector that is unique
    assert codes(features)[0] == 'locator(".card .productinfo a[data-product-id=\\"1\\"]")'
    assert codes(overlay)[0] == 'locator(".overlay-content a[data-product-id=\\"1\\"]")'
    assert codes(second)[0] == 'locator("a[data-product-id=\\"2\\"]")'
    assert codes(recommended)[0] == 'locator(".item a[data-product-id=\\"1\\"]")'
    assert features["attributes"]["data-product-id"] == "1"
    # an <a> without href has no link role, so there is no role locator for it
    assert not [l for l in features["locators"] if l["strategy"] == "role"]


def test_an_element_pushed_out_of_its_box_is_clipped(scan):
    features, overlay, _, _ = by_text(scan, "Add to cart")
    assert overlay["visible"] is True and overlay["clipped"] is True  # Playwright: visible
    assert "clipped" not in features


def test_icon_characters_are_removed_from_text_and_names_still_match(scan):
    products = by_text(scan, "Products")[0]
    assert codes(products)[0] == 'get_by_role("link", name="Products")'  # substring: icon removed
    cart = by_text(scan, "Cart")[0]
    # "Cart" alone would also match "View Cart"; the accessible name has the CSS icon too
    assert 'get_by_role("link", name=re.compile("^\\\\W*Cart$"))' in codes(cart)
    assert "raw_text" not in products and "scoped_css" not in products


def test_javascript_hrefs_are_not_locators(scan):
    js = by_text(scan, "Js one")[0]
    assert not [l for l in js["locators"] if "javascript:" in l["code"]]
    assert js["attributes"]["href"] == "javascript:void();"  # still recorded as observed


def test_guess_role_of_a_link_without_href():
    assert inspector.guess_role({"tag": "a", "attributes": {}}) is None
    assert inspector.guess_role({"tag": "a", "attributes": {"href": "/"}}) == "link"
    assert inspector.guess_role({"tag": "a", "attributes": {"role": "button"}}) == "button"
