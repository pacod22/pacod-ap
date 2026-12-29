"""The layout-aware PDF parser's use of marker-pdf, and the versions its image installs.

marker-pdf is only in the ingestion image, so a stand-in takes its place here.
"""

from __future__ import annotations

import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from ingestion import parser
from ingestion.parser import MARKER_CONFIG, LayoutParser

ROOT = Path(__file__).resolve().parents[2]


real_sleep = time.sleep  # the parser's own waits are switched off below


@pytest.fixture
def marker(monkeypatch):
    """marker.models and marker.converters.pdf; the converter's calls are in ``calls``."""
    calls: list[tuple[dict, dict, str]] = []
    running: list[int] = []  # how many conversions run at the start of each

    def headings(document):  # as marker 2.2.1's SectionHeaderProcessor: fails on None
        return [block for page in document.pages for block in page.children]

    class PdfConverter:
        now = 0

        def __init__(self, artifact_dict, config):
            self.args = (artifact_dict, config)
            self.processor_list = [headings]

        def __call__(self, path):
            PdfConverter.now += 1
            running.append(PdfConverter.now)
            real_sleep(0.01)
            document = SimpleNamespace(pages=[SimpleNamespace(children=None)])
            for processor in self.processor_list:
                processor(document)
            PdfConverter.now -= 1
            calls.append((*self.args, path))
            return SimpleNamespace(markdown="# Чл. 1")

    models = ModuleType("marker.models")
    models.create_model_dict = lambda: {"layout_model": "stand-in"}
    pdf = ModuleType("marker.converters.pdf")
    pdf.PdfConverter = PdfConverter
    for name, module in {
        "marker": ModuleType("marker"),
        "marker.models": models,
        "marker.converters": ModuleType("marker.converters"),
        "marker.converters.pdf": pdf,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(LayoutParser, "_models", None)
    monkeypatch.setattr(parser.time, "sleep", lambda _: None)
    return SimpleNamespace(calls=calls, pdf=pdf, running=running)


def test_converts_in_this_process_and_keeps_headers_and_footers(marker, tmp_path):
    path = tmp_path / "law.pdf"
    path.write_bytes(b"%PDF-")
    assert LayoutParser().parse(path) == "# Чл. 1"
    assert marker.calls == [({"layout_model": "stand-in"}, MARKER_CONFIG, str(path))]
    assert MARKER_CONFIG["mode"] == "fast"
    assert MARKER_CONFIG["keep_pageheader_in_output"] is True
    assert MARKER_CONFIG["keep_pagefooter_in_output"] is True


def test_a_blank_page_does_not_cost_the_document_its_layout(marker, monkeypatch, tmp_path):
    path = tmp_path / "blank.pdf"
    path.write_bytes(b"%PDF-")
    monkeypatch.setattr(LayoutParser, "_pypdf_fallback", staticmethod(lambda _: "plain"))
    assert LayoutParser(max_retries=1).parse(path) == "# Чл. 1"


def test_converts_one_document_at_a_time(marker, tmp_path):
    path = tmp_path / "law.pdf"
    path.write_bytes(b"%PDF-")
    with ThreadPoolExecutor(4) as pool:
        assert set(pool.map(lambda _: LayoutParser().parse(path), range(8))) == {"# Чл. 1"}
    assert marker.running == [1] * 8


def test_falls_back_to_plain_text_when_marker_fails(marker, monkeypatch, tmp_path):
    def broken(**_):
        raise RuntimeError("no model")

    path = tmp_path / "law.pdf"
    path.write_bytes(b"%PDF-")
    monkeypatch.setattr(marker.pdf, "PdfConverter", broken)
    monkeypatch.setattr(LayoutParser, "_pypdf_fallback", staticmethod(lambda _: "plain"))
    assert LayoutParser(max_retries=2).parse(path) == "plain"


@pytest.mark.skipif(
    not (ROOT / "requirements-ingestion.txt").is_file(), reason="the file is not in the images"
)
def test_shared_packages_have_the_versions_of_requirements_base():
    def pins(name: str) -> dict[str, str]:
        text = (ROOT / name).read_text()
        found = re.findall(r"^([\w.-]+)(?:\[[\w,]+\])?==([\w.]+)", text, re.MULTILINE)
        return {package.lower(): version for package, version in found}

    base, ingestion = pins("requirements-base.txt"), pins("requirements-ingestion.txt")
    assert ingestion.keys() - base.keys() == {"marker-pdf"}
    assert {p: v for p, v in ingestion.items() if p in base and base[p] != v} == {}
