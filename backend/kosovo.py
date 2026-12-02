"""Kosovo storefront address validation."""
import re
from typing import Annotated
from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

MUNICIPALITIES = frozenset(('De\xe7an', 'Dragash', 'Ferizaj', 'Fush\xeb Kosov\xeb', 'Gjakov\xeb', 'Gjilan', 'Gllogoc', 'Gra\xe7anic\xeb', 'Hani i Elezit', 'Istog', 'Junik', 'Ka\xe7anik', 'Kamenic\xeb', 'Klin\xeb', 'Kllokot', 'Leposaviq', 'Lipjan', 'Malishev\xeb', 'Mamush\xeb', 'Mitrovic\xeb', 'Mitrovic\xeb Veriore', 'Novob\xebrd\xeb', 'Obiliq', 'Partesh', 'Pej\xeb', 'Podujev\xeb', 'Prishtin\xeb', 'Prizren', 'Rahovec', 'Ranillugu', 'Sk\xebnderaj', 'Shtime', 'Sht\xebrpc\xeb', 'Suharek\xeb', 'Viti', 'Vushtrri', 'Zubin Potok', 'Zve\xe7an'))

def municipality(value):
    if value not in MUNICIPALITIES:
        raise ValueError('Select one of the 38 municipalities of Kosovo.')
    return value

def phone(value):
    normalized = re.sub(r'[ .()-]', '', value)
    if not re.fullmatch(r'\+383[0-9]{8}', normalized):
        raise ValueError('Enter +383 followed by eight digits.')
    return normalized

Municipality = Annotated[str, AfterValidator(municipality)]
KosovoPhone = Annotated[str, StringConstraints(max_length=30), AfterValidator(phone)]
PostalCode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r'^[1-7][0-9]{4}$')]

AddressPart = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
HouseNumber = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class KosovoAddressDetails(BaseModel):
    model_config = ConfigDict(extra='forbid')
    municipality: Municipality
    neighborhood: AddressPart = ''
    house_number: HouseNumber
    entrance: AddressPart = ''
    floor: AddressPart = ''
    apartment: AddressPart = ''
    instructions: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ''
