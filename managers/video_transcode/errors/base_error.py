"""The base of the errors the video_transcode manager defines."""

from core.errors import BaseError


class VideoError(BaseError):
    """The base of every error the video_transcode manager defines."""

    type = "video_error"
