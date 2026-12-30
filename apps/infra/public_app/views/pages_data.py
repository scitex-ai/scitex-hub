#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Static data for information pages.

Contains data definitions for video catalog.
Re-exports keyboard shortcuts from pages_shortcuts module.
"""

from .pages_shortcuts import KEYBOARD_SHORTCUTS_DATA, translated_shortcuts_data

# Re-export for backward compatibility
__all__ = [
    "VIDEO_CATALOG",
    "KEYBOARD_SHORTCUTS_DATA",
    "translated_shortcuts_data",
    "OG_BASE_URL",
]


# Base URL for OG images (used for absolute URLs in meta tags)
OG_BASE_URL = "https://scitex.ai"

# Video catalog for demo pages
VIDEO_CATALOG = {
    # Captioned how-to guides, rendered by scripts/demo_videos/record.py, which
    # burns the captions into the picture and writes the same text as a .vtt file
    "guide-create-first-project": {
        "title": "Create your first project",
        "url": "/media/videos/demos/projects-2026-09-14.en.mp4",
        "ja_url": "/media/videos/demos/projects-2026-09-14.ja.mp4",
        "mobile_url": "/media/videos/demos/projects-2026-09-14-mobile.en.mp4",
        "ja_mobile_url": "/media/videos/demos/projects-2026-09-14-mobile.ja.mp4",
        "thumbnail": "/media/videos/demos/projects-2026-09-14-thumbnail.png",
        "captions": "/media/videos/demos/projects-2026-09-14.en.vtt",
        "ja_captions": "/media/videos/demos/projects-2026-09-14.ja.vtt",
        "captions_burned_in": True,
        "narrated": True,
        "playback_rate": 1,
        "date": "2026-09-14",
        "description": (
            "Create a project in SciTeX Hub, open a file from the tree and see "
            "the repository view. Narrated in English and Japanese, each recorded "
            "with the site in that language."
        ),
    },
    "guide-draft-in-writer": {
        "title": "Draft in Writer",
        "url": "/media/videos/demos/writer-2026-09-14.en.mp4",
        "ja_url": "/media/videos/demos/writer-2026-09-14.ja.mp4",
        "thumbnail": "/media/videos/demos/writer-2026-09-14-thumbnail.png",
        "captions": "/media/videos/demos/writer-2026-09-14.en.vtt",
        "ja_captions": "/media/videos/demos/writer-2026-09-14.ja.vtt",
        "captions_burned_in": True,
        "narrated": True,
        "playback_rate": 1,
        "date": "2026-09-14",
        "description": (
            "Write an abstract in Writer and compile a PDF preview. "
            "Narrated in English and Japanese, each recorded with the site in "
            "that language."
        ),
    },
    # Local MCP demos
    "figrecipe": {
        "title": "Graphing by AI Agent (figrecipe v0.14.0)",
        "url": "/media/videos/figrecipe-v0.14.0-demo.mp4",
        "thumbnail": "/media/videos/figrecipe-v0.14.0-demo-thumbnail.png",
        "date": "2026-01-22",
        "description": (
            "scitex MCP enables AI agents to create publication-ready scientific "
            "figures. Reproducible recipes for automated plot generation."
        ),
    },
    "crossref-local": {
        "title": "Literature Search by AI Agent (crossref-local v0.3.1)",
        "url": "/media/videos/crossref-local-v0.3.1-demo.mp4",
        "thumbnail": "/media/videos/crossref-local-v0.3.1-demo-thumbnail.png",
        "date": "2026-01-22",
        "description": (
            "scitex MCP enables AI agents to search 167M+ academic works via local "
            "database. No hallucinated citations — real literature data for reliable "
            "research."
        ),
    },
    "scitex-writer": {
        "title": "Manuscript Writing by AI Agent (scitex-writer v2.2.0)",
        "url": "/media/videos/scitex-writer-v2.2.0-demo.mp4",
        "thumbnail": "/media/videos/scitex-writer-v2.2.0-demo-thumbnail.png",
        "date": "2026-01-22",
        "description": (
            "scitex MCP enables AI agents to write scientific manuscripts. Automated "
            "literature integration, LaTeX compilation, and revision tracking."
        ),
    },
    "scitex-automated-research": {
        "title": "Automated Research by AI Agent (scitex v2.10)",
        "url": "/media/videos/scitex-automated-research-demo.mp4",
        "thumbnail": "/media/videos/scitex-automated-research-demo-thumbnail.png",
        "date": "2026-01-22",
        "description": (
            "scitex MCP enables AI agents to conduct full research workflows: "
            "literature search, experiment, analysis, figure generation, manuscript "
            "writing, and revision."
        ),
    },
    # Local Python demos (use default OG image - no specific thumbnails)
    "scholar-module": {
        "title": "scitex.scholar Demo",
        "url": "/static/public_app/videos/landing/scholar-demo.mp4",
        "thumbnail": None,  # Uses default OG image
        "date": "2025-11-06",
        "description": (
            "Literature discovery & enrichment. Search 167M+ academic works via local "
            "database. Automatic PDF download with institutional credentials."
        ),
    },
    "writer-module": {
        "title": "scitex.writer Demo",
        "url": "/static/public_app/videos/landing/writer-demo.mp4",
        "thumbnail": None,  # Uses default OG image
        "date": "2025-11-06",
        "description": (
            "LaTeX manuscript writing with automated compilation. Integrates with "
            "BibTeX for citation management."
        ),
    },
    "console-module": {
        "title": "scitex.{session,plt,io} Demo",
        "url": "/static/public_app/videos/landing/console-demo.mp4",
        "thumbnail": None,  # Uses default OG image
        "date": "2025-11-06",
        "description": (
            "Reproducible experiment tracking with @stx.session decorator. "
            "Publication-ready figures and universal file I/O."
        ),
    },
    "visualizer-module": {
        "title": "scitex.plt Demo",
        "url": "/static/public_app/videos/landing/visualizer-demo.mp4",
        "thumbnail": None,  # Uses default OG image
        "date": "2025-11-06",
        "description": (
            "Publication-ready scientific figures with reproducible recipes. "
            "Auto-exports data CSV alongside plots."
        ),
    },
    # Clew concept clip (narrated, EN)
    "clew-concept-clip": {
        "title": "Clew -- a thread of evidence (concept clip)",
        "url": "/static/public_app/clew/short-clip-v2.mp4",
        "thumbnail": "/static/public_app/clew/short-clip-poster.jpg",
        "date": "2026-09-25",
        "description": (
            "A clew of Ariadne -- a thread of evidence that leads the way "
            "back out of the labyrinth. Follow the thread: SciTeX Clew keeps "
            "every claim linked to its source. Narrated in English."
        ),
    },
    # Cloud demos
    "scitex-hub-v0.11.5": {
        "title": "SciTeX Hub v0.11.5 Demo",
        "url": "/media/videos/scitex-cloud-v0.11.5-demo.mp4",
        "thumbnail": "/media/videos/scitex-cloud-v0.11.5-demo-thumbnail.png",
        "date": "2026-03-02",
        "description": (
            "SciTeX Hub v0.11.5 — AI panel redesign with 2-mode layout "
            "(Chat/Console), multi-terminal tabs, flat tab styling, and "
            "hub project about section."
        ),
    },
    "scitex-hub": {
        "title": "SciTeX Hub v0.9.3 Demo",
        "url": "/media/videos/scitex-cloud-v0.9.3-demo.mp4",
        "thumbnail": "/media/videos/scitex-cloud-v0.9.3-demo-thumbnail.png",
        "date": "2026-02-16",
        "description": (
            "SciTeX Hub — self-hosted research platform. Scholar, Writer, "
            "Console, and Visualizer modules in a unified web interface."
        ),
    },
}


# EOF
