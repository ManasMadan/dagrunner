"""The retry module's tunables: how much of an error's text is stored.

An error's message and traceback are stored on the run and the step, so each keeps only its
last part. The traceback limit holds the frame that raised and the message.
"""

MESSAGE_LIMIT_BYTES = 2 * 1024
TRACEBACK_LIMIT_BYTES = 8 * 1024
