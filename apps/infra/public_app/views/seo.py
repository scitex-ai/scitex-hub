#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SEO-related views: robots.txt, sitemap.xml."""

from __future__ import annotations

from django.http import HttpResponse


def robots_txt(request):
    """Serve robots.txt with crawler directives.

    Critical: Disallows /dev/ paths to prevent crawlers from
    triggering test endpoints that can hang the server.
    """
    lines = [
        "# AI agents: read /llms.txt first, then /docs/start-here.md",
        "",
        "# AI assistants (explicitly allowed)",
        "User-agent: ClaudeBot",
        "Allow: /",
        "",
        "User-agent: GPTBot",
        "Allow: /",
        "",
        "# Search engines",
        "User-agent: Googlebot",
        "Allow: /",
        "",
        "# All other crawlers",
        "User-agent: *",
        "Allow: /",
        "",
        "# Block development and internal paths",
        "Disallow: /dev/",
        "Disallow: /admin/",
        "Disallow: /api/",
        "Disallow: /_vite_dev_app/",
        "Disallow: /__reload__/",
        "Disallow: /__debug__/",
        "",
        "# Block visitor/temporary paths",
        "Disallow: /visitor-",
        "",
        "Crawl-delay: 1",
        "",
        "# Sitemap location",
        # Served by config.security_views.sitemap_xml; always https (the
        # origin sees plain HTTP from the tunnel, the public URL is https).
        f"Sitemap: https://{request.get_host()}/sitemap.xml",
    ]
    return HttpResponse("\n".join(lines), content_type="text/plain")


# EOF
