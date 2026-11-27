"""The error verify raises when a chunk does not hash to what transcode stored."""

from managers.video_transcode.errors.base_error import VideoError
from modules.retry import PermanentError


class ChunkMismatch(VideoError, PermanentError):
    """A re-hashed chunk differs from its stored digest, so the encoded video cannot be trusted.

    Encoding is deterministic, so a retry would give the same answer; the run fails at once.
    """

    type = "chunk_mismatch"
    permanent = True

    def __init__(self, chunk: int) -> None:
        """Name the chunk that did not match."""
        super().__init__(f"chunk {chunk} does not hash to the digest transcode stored")
