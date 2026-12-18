#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tools App Views Package

Exports all view functions for URL routing.
"""

from .pdf_extract_api import api_pdf_extract, api_pdf_extract_capabilities
from .tools import (
    tool_compress_pdf,
    tool_concat_images,
    tool_concat_repo,
    tool_convert_docx_to_latex,
    tool_convert_image_format,
    tool_convert_images_to_gif,
    tool_convert_images_to_pdf,
    tool_convert_pdf_to_images,
    tool_crop_images,
    tool_diff_texts,
    tool_edit_video,
    tool_extract_pdf,
    tool_format_json,
    tool_generate_password,
    tool_generate_qr,
    tool_inspect_html_element,
    tool_merge_pdf,
    tool_pick_color,
    tool_render_md,
    tool_render_mmd,
    tool_resize_image,
    tool_run_stats,
    tool_scrape_citations,
    tool_split_pdf,
    tool_test_scitex_plot,
    tool_transcribe_audio,
    tool_view_image,
    tool_view_plot,
    tools,
)

__all__ = [
    "tools",
    "api_pdf_extract",
    "api_pdf_extract_capabilities",
    "tool_compress_pdf",
    "tool_concat_images",
    "tool_concat_repo",
    "tool_convert_docx_to_latex",
    "tool_convert_image_format",
    "tool_convert_images_to_gif",
    "tool_convert_images_to_pdf",
    "tool_convert_pdf_to_images",
    "tool_crop_images",
    "tool_diff_texts",
    "tool_edit_video",
    "tool_extract_pdf",
    "tool_format_json",
    "tool_generate_password",
    "tool_generate_qr",
    "tool_inspect_html_element",
    "tool_merge_pdf",
    "tool_pick_color",
    "tool_render_md",
    "tool_render_mmd",
    "tool_resize_image",
    "tool_run_stats",
    "tool_scrape_citations",
    "tool_split_pdf",
    "tool_test_scitex_plot",
    "tool_transcribe_audio",
    "tool_view_image",
    "tool_view_plot",
]

# EOF
