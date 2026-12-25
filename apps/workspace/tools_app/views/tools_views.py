#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Research Tools view functions.

Individual tool detail page views. Each renders a specific tool template.
"""

from __future__ import annotations

from functools import partial

from django.http import Http404
from django.shortcuts import render
from django.utils.translation import gettext as _

from apps.infra.project_app.services.project_utils import get_current_project

from .tools_data import get_category, get_category_domains, get_tool_domains
from .tools_icons import with_icons

_EMBED_BASE = "tools_app/tools/tool_embed_base.html"
_GLOBAL_BASE = "global_base.html"


def _tool_context(request):
    """Common context for individual tool views (embed mode support)."""
    embed = request.GET.get("embed") == "1"
    return {
        "embed": embed,
        "base_template": _EMBED_BASE if embed else _GLOBAL_BASE,
    }


def build_tools_context(request, current_project=None, category=None):
    """Build tools-specific context for both full page and partial views."""
    if category:
        domains = with_icons(get_category_domains(category))
        label = get_category(category)["label"]
    else:
        domains = with_icons(get_tool_domains())
        label = "Tools"
    return {
        "domains": domains,
        "total_tools": sum(len(d["tools"]) for d in domains),
        "current_project": current_project,
        "tools_category": category or "",
        "tools_title": label,
        "panes_app": f"tools-{category}" if category else "tools",
    }


# Manifest context_builder targets, one per launcher tile.
build_image_tools_context = partial(build_tools_context, category="image")
build_pdf_tools_context = partial(build_tools_context, category="pdf")
build_text_tools_context = partial(build_tools_context, category="text")
build_developer_tools_context = partial(build_tools_context, category="developer")
build_media_tools_context = partial(build_tools_context, category="media")


def tools_category(request, category):
    """One launcher tile's tools (e.g. /apps/tools/pdf/)."""
    if not get_category(category):
        raise Http404("Unknown tools category")
    current_project = None
    if request.user.is_authenticated:
        current_project = get_current_project(request, user=request.user)
    context = build_tools_context(request, current_project, category=category)
    return render(request, "tools_app/tools.html", context)


def tools(request):
    """Research tools page - bookmarklets and utilities for researchers."""
    # Get current project for file tree sidebar.
    # This used to read a "current_project_id" session key that NOTHING in the
    # codebase writes, so the branch was dead and the sidebar always fell
    # through to "most recently updated project" — ignoring whatever the user
    # had actually selected in the header. Use the shared resolver instead.
    current_project = None
    if request.user.is_authenticated:
        current_project = get_current_project(request, user=request.user)

    context = build_tools_context(request, current_project=current_project)
    return render(request, "tools_app/tools.html", context)


# Text tools
def tool_render_md(request):
    """Markdown Renderer tool detail page."""
    return render(request, "tools_app/tools/render-md.html", _tool_context(request))


def tool_diff_texts(request):
    """Text Diff Checker tool detail page."""
    return render(request, "tools_app/tools/diff-texts.html", _tool_context(request))


def tool_format_json(request):
    """JSON Formatter tool detail page."""
    return render(request, "tools_app/tools/format-json.html", _tool_context(request))


# Image tools
def tool_view_image(request):
    """Image Viewer - Display image with dimension, DPI, and unit conversion info."""
    return render(request, "tools_app/tools/view-image.html", _tool_context(request))


def tool_resize_image(request):
    """Image Resizer tool detail page."""
    return render(request, "tools_app/tools/resize-image.html", _tool_context(request))


def tool_crop_images(request):
    """Image Cropper tool detail page."""
    return render(request, "tools_app/tools/crop-images.html", _tool_context(request))


def tool_convert_image_format(request):
    """Image Converter tool detail page."""
    return render(
        request, "tools_app/tools/convert-image-format.html", _tool_context(request)
    )


def tool_concat_images(request):
    """Image Concatenator tool detail page."""
    return render(request, "tools_app/tools/concat-images.html", _tool_context(request))


def tool_render_mmd(request):
    """Mermaid Diagram Renderer - Create diagrams from text syntax."""
    return render(request, "tools_app/tools/render-mmd.html", _tool_context(request))


def tool_convert_images_to_gif(request):
    """Images to GIF tool detail page."""
    return render(
        request, "tools_app/tools/convert-images-to-gif.html", _tool_context(request)
    )


def tool_convert_images_to_pdf(request):
    """Images to PDF tool detail page."""
    return render(
        request, "tools_app/tools/convert-images-to-pdf.html", _tool_context(request)
    )


def tool_convert_pdf_to_images(request):
    """PDF to Images tool detail page."""
    return render(
        request, "tools_app/tools/convert-pdf-to-images.html", _tool_context(request)
    )


# PDF tools
def tool_merge_pdf(request):
    """PDF Merger tool detail page."""
    return render(request, "tools_app/tools/merge-pdf.html", _tool_context(request))


def tool_compress_pdf(request):
    """PDF Compressor tool detail page."""
    return render(request, "tools_app/tools/compress-pdf.html", _tool_context(request))


def tool_split_pdf(request):
    """PDF Splitter tool detail page."""
    return render(request, "tools_app/tools/split-pdf.html", _tool_context(request))


def tool_extract_pdf(request):
    """PDF text + figure extraction tool detail page."""
    return render(request, "tools_app/tools/extract-pdf.html", _tool_context(request))


# Audio tools
def tool_transcribe_audio(request):
    """Audio Transcription tool detail page."""
    return render(
        request, "tools_app/tools/transcribe-audio.html", _tool_context(request)
    )


# Video tools
def tool_edit_video(request):
    """Video Editor tool detail page."""
    return render(request, "tools_app/tools/edit-video.html", _tool_context(request))


# Rendering tools
def tool_view_plot(request):
    """Quick CSV Plot Viewer - renders simple CSV plots using Canvas."""
    return render(request, "tools_app/tools/view-plot.html", _tool_context(request))


def tool_test_scitex_plot(request):
    """Backend Plot Renderer Test - test matplotlib/scitex.plt backend."""
    return render(
        request, "tools_app/tools/test-scitex-plot.html", _tool_context(request)
    )


def tool_pick_color(request):
    """Color Picker tool detail page."""
    return render(request, "tools_app/tools/pick-color.html", _tool_context(request))


# Developer tools
def tool_inspect_html_element(request):
    """Element Inspector tool detail page."""
    return render(
        request, "tools_app/tools/inspect-html-element.html", _tool_context(request)
    )


def tool_concat_repo(request):
    """Repository Concatenator tool detail page."""
    return render(request, "tools_app/tools/concat-repo.html", _tool_context(request))


def tool_generate_qr(request):
    """QR Code Generator tool detail page."""
    return render(request, "tools_app/tools/generate-qr.html", _tool_context(request))


def tool_generate_password(request):
    """Password generator page: this page generates in the browser.

    The view sends the rule set (alphabets, limits) and never a password;
    nothing the page generates comes back to the server. The page also shows
    the one-line curl for scripts, which uses the server-side API instead.
    """
    from apps.workspace.tools_app.password import GENERATE_PATH
    from apps.workspace.tools_app.password import rules as password_rules

    rules = password_rules()
    labels = {"lower": "a–z", "upper": "A–Z", "digits": "0–9"}
    classes = [
        {**c, "label": labels.get(c["name"]) or _("Symbols")} for c in rules["classes"]
    ]
    symbols = next((c["alphabet"] for c in rules["classes"] if c["editable"]), "")
    return render(
        request,
        "tools_app/tools/generate-password.html",
        {
            **_tool_context(request),
            "rules": rules,
            "classes": classes,
            "symbols_default": symbols,
            "generate_url": request.build_absolute_uri(GENERATE_PATH),
        },
    )


# Research tools
def tool_scrape_citations(request):
    """Asta AI Citation Scraper tool detail page."""
    return render(
        request, "tools_app/tools/scrape-citations.html", _tool_context(request)
    )


def tool_run_stats(request):
    """Old Statistics Calculator URL; the Stats app replaced it."""
    from django.shortcuts import redirect

    return redirect("/apps/stats/", permanent=False)


# Document tools
def tool_convert_docx_to_latex(request):
    """DOCX to LaTeX Converter - Convert Word documents to LaTeX."""
    from scitex.msword import list_profiles

    profiles = list_profiles()
    return render(
        request,
        "tools_app/tools/convert-docx-to-latex.html",
        {**_tool_context(request), "profiles": profiles},
    )


# EOF
