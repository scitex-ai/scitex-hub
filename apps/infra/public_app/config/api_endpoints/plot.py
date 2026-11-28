#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Figure rendering endpoint definitions (API contract v1, served from figrecipe)."""

PLOT_CATEGORY = {
    "name": "Plot API",
    "description": (
        "Render a declarative figrecipe spec with inline data to PNG, SVG or "
        "PDF. Nothing is stored; the image comes back base64-encoded. Anonymous "
        "calls are allowed under strict rate limits; send "
        "'Authorization: Bearer <key>' for higher limits."
    ),
    "base_path": "/api/v1/figrecipe",
    "auth_required": False,
    "endpoints": [
        {
            "method": "POST",
            "path": "/figures/render",
            "name": "Render Figure",
            "description": (
                "Validate and render a spec. Returns format, media_type, "
                "content_base64, bytes, width_mm, height_mm and spec_digest."
            ),
            "params": [
                {
                    "name": "spec",
                    "type": "object",
                    "required": True,
                    "desc": (
                        "figure{width_mm,height_mm,nrows,ncols,style}, "
                        "plots[] or axes[]{row,col,plots[]}, labels; data inline"
                    ),
                },
                {
                    "name": "format",
                    "type": "string",
                    "required": False,
                    "desc": "png (default), svg, pdf",
                },
                {
                    "name": "dpi",
                    "type": "integer",
                    "required": False,
                    "desc": "Raster resolution, 50..600 (default 300)",
                },
            ],
        },
    ],
}

# EOF
