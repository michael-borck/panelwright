"""The web page and the CBZ file."""

import io
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest
from PIL import Image
from test_pictures import comic, limn, png  # noqa: F401  (fixtures)
from test_serve import app, ok  # noqa: F401  (fixtures)
from typer.testing import CliRunner

from panelwright.cli import app as commands

EXAMPLE = Path(__file__).parent.parent / "example"


@pytest.fixture
def example(tmp_path):
    """The example's script, without its pictures, and with a title that could break a page."""
    root = tmp_path / "kettle"
    (root / "issues/kettle").mkdir(parents=True)
    shutil.copyfile(EXAMPLE / "style.yml", root / "style.yml")
    text = (EXAMPLE / "issues/kettle/script.yml").read_text(encoding="utf-8")
    text = text.replace("title: The Kettle", "title: 'Tea & <script>{{PAGES}}</script> \"now\"'")
    (root / "issues/kettle/script.yml").write_text(text, encoding="utf-8")
    return root


def run(*words):
    result = CliRunner().invoke(commands, [str(w) for w in words])
    return result


def test_a_web_page(example):
    assert run("web", "--project", example).exit_code == 0
    web = example / "issues/kettle/web"
    page = (web / "index.html").read_text(encoding="utf-8")
    links = re.findall(r'<img src="(pages/[a-z0-9-]+\.jpg)\?v=\w+"', page)
    assert links == [
        f"pages/{n}.jpg" for n in ("cover", *(f"page-0{i}" for i in (1, 2, 3, 4)), "back")
    ]
    assert Image.open(web / links[0]).height == 2000
    assert "<title>Tea &amp; &lt;script&gt;{{PAGES}}&lt;/script&gt; &quot;now&quot;</title>" in page
    assert page.count("<script>") == 1
    assert 'alt="Page 2. Keeper: Ten minutes. Then the lamp, then the log. It kept' in page
    assert "How" not in page and "http" not in page  # nothing in it comes from anywhere else


def test_a_shorter_comic_leaves_no_old_pages_and_other_pages_are_left_alone(example):
    web, script = example / "issues/kettle/web", example / "issues/kettle/script.yml"
    run("web", "--project", example)
    (web / "pages/mine.jpg").write_bytes(b"mine")
    script.write_text("title: Short\npages: [{layout: splash, panels: [{scene: a sea}]}]\n")
    assert run("web", "--project", example).exit_code == 0
    assert sorted(p.name for p in (web / "pages").glob("[!.]*")) == ["mine.jpg", "page-01.jpg"]
    (web / "index.html").write_text("<h1>My own page</h1>")
    (web / "pages/page-01.jpg").write_bytes(b"mine too")
    refused = run("web", "--project", example)
    assert refused.exit_code == 1 and "not made by Panelwright" in refused.output
    assert (web / "index.html").read_text() == "<h1>My own page</h1>"
    assert (web / "pages/page-01.jpg").read_bytes() == b"mine too"


def test_a_cbz(example):
    made = example / "issues/kettle/book/kettle.cbz"
    assert run("cbz", "--project", example).exit_code == 0
    first = made.read_bytes()
    with zipfile.ZipFile(made) as book:
        names = book.namelist()
        pictures = [n for n in names if n.endswith(".jpg")]
        assert pictures == sorted(pictures) and len(pictures) == 6
        assert pictures[0] == "001-cover.jpg" and pictures[-1] == "006-back.jpg"
        assert Image.open(io.BytesIO(book.read(pictures[1]))).height == 2000
        about = {e.tag: e.text for e in ET.fromstring(book.read("ComicInfo.xml"))}
    assert about["Title"].startswith("Tea & <script>") and about["PageCount"] == "6"
    assert "AI image model" in about["Notes"]
    run("cbz", "--project", example)
    assert made.read_bytes() == first


def test_sharing_from_the_app(app):  # noqa: F811
    (app.root / "map.png").write_bytes(png())
    web = ok(app.post("/api/web", json={"issue": "one"}))
    page = app.get(web["url"])
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert "sandbox allow-scripts" in page.headers["content-security-policy"]
    assert (
        web["folder"].endswith("web")
        and "sandbox" not in app.get("/").headers["content-security-policy"]
    )
    picture = app.get("/file/issues/one/web/pages/page-01.jpg")
    assert picture.headers["content-type"] == "image/jpeg"
    (app.root / "issues/one/web/other.html").write_text("x")
    (app.root / "index.html").write_text("x")
    for other in ("issues/one/web/other.html", "index.html", "issues/one/web/.hid/index.html"):
        assert app.get(f"/file/{other}").status_code == 400
    cbz = ok(app.post("/api/cbz", json={"issue": "one"}))
    reply = app.get(cbz["url"])
    assert reply.content.startswith(b"PK") and "one.cbz" in reply.headers["content-disposition"]
