import csv
import re
import unicodedata
from dataclasses import dataclass
from importlib.resources import files


def normalize_label(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[^0-9a-z가-힣γ]+", "", value)


@dataclass(frozen=True)
class ItemDefinition:
    item_code: str
    display_name: str
    value_type: str
    canonical_unit: str | None


class ScreeningDictionary:
    def __init__(self, items: dict[str, ItemDefinition], aliases: dict[str, str]):
        self.items = items
        self.aliases = aliases
        self._ordered_aliases = sorted(aliases, key=len, reverse=True)

    @classmethod
    def load_default(cls) -> "ScreeningDictionary":
        items: dict[str, ItemDefinition] = {}
        aliases: dict[str, str] = {}
        data_file = files("health_ocr.data").joinpath("screening_items.csv")
        with data_file.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                definition = ItemDefinition(
                    item_code=row["item_code"].strip(),
                    display_name=row["display_name"].strip(),
                    value_type=row["value_type"].strip(),
                    canonical_unit=row["canonical_unit"].strip() or None,
                )
                items[definition.item_code] = definition
                labels = [definition.display_name, *row["aliases"].split("|")]
                for label in labels:
                    if label.strip():
                        aliases[normalize_label(label)] = definition.item_code
        return cls(items=items, aliases=aliases)

    def match(self, text: str) -> ItemDefinition | None:
        normalized = normalize_label(text)
        for alias in self._ordered_aliases:
            if alias and alias in normalized:
                return self.items[self.aliases[alias]]
        return None
