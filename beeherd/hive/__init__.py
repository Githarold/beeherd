"""The hive: one class, Hive, put together from one mixin per concern (the file names say which). The methods are
those of the single-file Hive, unchanged; they call each other through self, so which mixin holds one does not matter."""
from .store import Store
from .members import Members
from .seats import Seats
from .channels import Channels
from .posting import Posting
from .wake import Wake
from .reading import Reading
from .memory import Memory
from .owner import OwnerView
from ..rules import Rules


class Hive(Store, Members, Seats, Channels, Posting, Wake, Reading, Memory, OwnerView, Rules):
    """A hive in the folder `home`: state.json, channels/*.md, reads.json, files/. clock is injectable for tests."""
