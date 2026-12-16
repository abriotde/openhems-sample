from abc import ABC, abstractmethod

from .models import (
    EventDB,
    PriceDB,
    SampleDB,
    ForecastDB,
    NetworkSnapshot,
    OptimizationRun,
)


class Repository(ABC):

    @abstractmethod
    def save_snapshot(self, snapshot: NetworkSnapshot) -> None:
        ...

    @abstractmethod
    def save_event(self, event: EventDB) -> None:
        ...

    @abstractmethod
    def commit(self) -> None:
        ...

    def save_record(self, record):
        ...

    def get_records(self, record_type, device, subtype=None):
        ...

    def save_sample(self, sample: SampleDB) -> None:
        ...

    def save_price(self, price: PriceDB) -> None:
        ...

    def get_samples(self, node=None, start=None, end=None):
        ...

    def get_prices(self, start=None, end=None):
        ...

    def get_events(self, device=None, start=None, end=None):
        ...

    def purge(self, before) -> None:
        """
        Delete samples, prices and events older than 'before' (datetime).
        """
        ...

    def size(self) -> int:
        """
        Size in bytes of the stored datas.
        """
        ...

    def purge_to_size(self, max_bytes, fraction=0.1) -> int:
        """
        Delete oldest history until the size is under max_bytes.
        """
        ...

    def close(self) -> None:
        ...
