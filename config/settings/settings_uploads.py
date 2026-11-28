#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Request-body memory limits, shared by every environment.

FILE_UPLOAD_MAX_MEMORY_SIZE: an uploaded file larger than this is written to a
temporary file on disk while it streams in, instead of being held in RAM. The
overall upload size limit is nginx's ``client_max_body_size`` and the per-user
storage quota (``config/settings/quotas.py``), not this value.

DATA_UPLOAD_MAX_MEMORY_SIZE: the largest NON-file body Django reads into memory
(``request.body`` and form fields; file parts are excluded). It used to be
100 MB for base64 images in AI chat, but the chat endpoints cap their own body
at 128 KiB (``llm_app/views/chat.py``), so nothing needs that much. The largest
legitimate JSON body left is a browser screenshot posted as base64 (console
on-site capture); 20 MiB covers it with room to spare. The other one is a PDF
compile source bundle posted to ``/api/v1/writer/compiles`` as base64: the
public limit is 20 MB of sources (API contract §12.4), about 27 MiB encoded, so
the cap is 28 MiB. A larger body is refused before it is buffered (400, or a
413 problem on /api/v1).
"""

FILE_UPLOAD_MAX_MEMORY_SIZE = 2_621_440  # 2.5 MiB (Django's default, explicit)
DATA_UPLOAD_MAX_MEMORY_SIZE = 28 * 1024 * 1024  # 28 MiB  # stx-allow: STX-NL001
