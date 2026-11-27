"""The error split raises for a video with nothing to encode."""

from managers.video_transcode.errors.base_error import VideoError
from modules.retry import PermanentError


class InvalidVideo(VideoError, PermanentError):
    """The video has no chunks or no work per chunk, which no retry can change.

    It is a `PermanentError` too, so the run fails at once instead of retrying the node.
    """

    type = "invalid_video"
    permanent = True

    def __init__(self, chunks: int, work_per_chunk: int) -> None:
        """Name the numbers that make no sense."""
        super().__init__(
            "a video needs at least one chunk and at least one round of work per chunk, "
            f"not chunks={chunks} and work_per_chunk={work_per_chunk}"
        )
