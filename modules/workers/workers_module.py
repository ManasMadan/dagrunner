"""Builds the workers module's objects.

The segment runner needs a checkpointer that `apps/segment/main.py` opens for the life of the
child, so that app builds it. The worker loop and the dead-worker job join here as they are
written, each as one line.
"""
