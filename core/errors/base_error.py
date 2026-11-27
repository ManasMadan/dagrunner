"""BaseError, the base of every error in the repo and the form an error is stored in."""

from typing import Self


class BaseError(Exception):
    """An error that can be raised, stored on a run or a step, and shown, all the same way.

    `type` is a short code; each subclass sets its own (`invalid_transition`,
    `permanent_error`), and the classifier sets a foreign exception's class name when it wraps
    one. `permanent` says whether a retry could ever help. `node` is the node that raised it,
    when one is known, and `traceback` the formatted traceback, once the classifier has taken
    it.

    Two errors are equal when these five fields are, and only these: a run or a step holding an
    error then still compares by value, and a subclass's extra attributes (a machine, a state)
    describe the error rather than identify it. Defining equality also makes an error
    unhashable, which is right for a value that compares by its contents.
    """

    type: str = "error"
    permanent: bool = False
    message: str
    node: str | None
    traceback: str | None

    def __init__(
        self,
        message: str,
        *,
        type: str | None = None,
        permanent: bool | None = None,
        node: str | None = None,
        traceback: str | None = None,
    ) -> None:
        """Keep the details; `type` and `permanent` fall back to the class's own."""
        super().__init__(message)
        self.message = message
        if type is not None:
            self.type = type
        if permanent is not None:
            self.permanent = permanent
        self.node = node
        self.traceback = traceback

    def __eq__(self, other: object) -> bool:
        """Compare by type, message, permanence, node and traceback."""
        if not isinstance(other, BaseError):
            return NotImplemented
        # Defining __eq__ also sets __hash__ to None, which is what an equal-by-value error wants.
        return self._fields() == other._fields()

    def __reduce__(self) -> tuple[object, ...]:
        """Rebuild from the class, `args` and the attributes, without calling `__init__` again.

        Exception's own `__reduce__` calls the class with `args`, which breaks for a subclass
        whose constructor takes its own arguments (a door and a count, say). Pickle, `copy` and
        `deepcopy` all go through this.
        """
        return (_rebuild, (type(self), self.args, self.__dict__))

    def with_node(self, node: str | None) -> Self:
        """Return a copy that names `node`."""
        return self.replace(message=self.message, node=node, traceback=self.traceback)

    def replace(self, *, message: str, node: str | None, traceback: str | None) -> Self:
        """Return a copy, of the same class and with the same extra attributes, with these set.

        I copy the instance's attributes rather than calling the constructor again, because a
        subclass's constructor takes its own arguments. `args` becomes the new message, so
        `str()` and a pickled copy agree with it.
        """
        copied = type(self).__new__(type(self), message)
        copied.__dict__.update(self.__dict__, message=message, node=node, traceback=traceback)
        return copied

    def _fields(self) -> tuple[str, str, bool, str | None, str | None]:
        """The five values an error is compared by."""
        return (self.type, self.message, self.permanent, self.node, self.traceback)


def _rebuild[E: BaseError](cls: type[E], args: tuple[object, ...], state: dict[str, object]) -> E:
    """Make an error of `cls` with these `args` and attributes, as `__reduce__` asks."""
    error = cls.__new__(cls, *args)
    error.__dict__.update(state)
    return error
