"""The limits of one chat request, in one place.

The chat endpoints enforce them (``views/chat.py``, ``views/sse_utils.py``) and
the pane reads them from its page (``{% chat_limits %}`` in
``chat/partials/assistant_status.html``), so that it never sends more.
"""

#: The largest body of one chat request (text, page context, history, images).
MAX_CHAT_HTTP_BODY_BYTES = 131_072
#: Images sent with one message.
MAX_CHAT_IMAGES = 4
#: The largest image file a user may attach, in MB. Only the pane checks it: it
#: shrinks the image, so that the request stays inside MAX_CHAT_HTTP_BODY_BYTES.
MAX_CHAT_IMAGE_FILE_MB = 20


# EOF
